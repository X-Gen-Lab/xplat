#include "esp_event.h"
#include "esp_netif.h"
#include "esp_system.h"
#include "gateway.h"
#include "nvs_flash.h"
#include "soc/soc_caps.h"
#include "update.h"
#include "xp_connection.h"
#include "xp_devices.h"
#include "xp_idf_network.h"
#include "xp_idf_ota.h"
#include "xp_idf_runtime.h"
#include <inttypes.h>
#include <stdio.h>
#include <string.h>

enum {
    SERIAL_IDLE_MS = 100,
    IO_BUDGET = 64,
    DEFAULT_TIMEOUT = 3000,
    DEFAULT_TLS_PORT = 8883
};

typedef struct {
    robot_gateway gateway;
    xplat_link_rx rx;
    uint8_t payload[ROBOT_PAYLOAD], reply[ROBOT_MAX_WIRE];
    size_t sent, pending;
    uint32_t last_rx;
    bool armed, network, broker, nvs, loop;
    char host[254];
    char udp[16];
} gateway_task;

static esp_err_t optional_host(nvs_handle_t store, const char* key, char* field,
                               size_t capacity, bool ipv4) {
    size_t length = capacity;
    nvs_type_t type;
    esp_err_t result = nvs_find_key(store, key, &type);
    if (result == ESP_ERR_NVS_NOT_FOUND) {
        field[0] = 0;
        return ESP_OK;
    }
    if (result == ESP_OK)
        result = type == NVS_TYPE_STR ? nvs_get_str(store, key, field, &length)
                                      : ESP_ERR_NVS_TYPE_MISMATCH;
    if (result != ESP_OK)
        return result;
    return length == strlen(field) + 1 && xp_endpoint_valid(field, ipv4)
               ? ESP_OK
               : ESP_ERR_INVALID_ARG;
}

static esp_err_t load_config(gateway_task* task) {
    nvs_handle_t store;
    uint8_t record[ROBOT_CONFIG_SIZE];
    size_t length = sizeof record;
    robot_config config = {DEFAULT_TIMEOUT, DEFAULT_TLS_PORT};
    esp_err_t result = nvs_open("xplat-robot", NVS_READWRITE, &store);
    if (result != ESP_OK)
        return result;
    result =
        optional_host(store, "broker", task->host, sizeof task->host, false);
    if (result == ESP_OK)
        result = optional_host(store, "udp", task->udp, sizeof task->udp, true);
    if (result == ESP_OK && task->udp[0] && !task->host[0])
        result = ESP_ERR_INVALID_ARG;
    if (result != ESP_OK) {
        nvs_close(store);
        return result;
    }
    /* A typed blob lookup can return NOT_FOUND for an existing string.
     * Inspect the key itself before deciding whether initialization is safe. */
    nvs_type_t type;
    result = nvs_find_key(store, "config", &type);
    if (result == ESP_ERR_NVS_NOT_FOUND) {
        /* Initialize once, never replace a corrupt or unreadable record. */
        if (!robot_config_write(config, record))
            result = ESP_FAIL;
        else
            result = nvs_set_blob(store, "config", record, sizeof record);
        if (result == ESP_OK)
            result = nvs_commit(store);
    } else if (result == ESP_OK && type != NVS_TYPE_BLOB)
        result = ESP_ERR_NVS_TYPE_MISMATCH;
    if (result == ESP_OK)
        result = nvs_get_blob(store, "config", record, &length);
    if (result == ESP_OK && length != sizeof record)
        result = ESP_ERR_INVALID_SIZE;
    if (result == ESP_OK && record[0] == 'G' && record[1] != 1)
        result = ESP_ERR_INVALID_VERSION;
    if (result == ESP_OK && (!robot_config_read(&config, record, length) ||
                             !robot_gateway_init(&task->gateway, config)))
        result = ESP_ERR_INVALID_CRC;
    nvs_close(store);
    return result;
}

static void observe(gateway_task* task, uint32_t now) {
    unsigned expired = robot_expire(&task->gateway, now);
    if (expired)
        printf("Gateway timeout mask=%u\n", expired);
    if (task->network) {
        xp_idf_network_status status = xp_idf_network_step(now);
        if (task->broker != status.broker) {
            task->broker = status.broker;
            printf("Gateway MQTT=%d failures=%" PRIu32 " error=%d\n",
                   status.broker, status.failures, status.last_error);
        }
    }
}

static rt_interest dispatch(void* context, rt_port* port) {
    gateway_task* task = context;
    uint32_t now = rt_now_ms(port);
    observe(task, now);
    if (task->armed && rt_elapsed(now, task->last_rx, SERIAL_IDLE_MS)) {
        xplat_link_init(&task->rx, task->payload, sizeof task->payload);
        task->armed = false;
    }
    for (unsigned i = 0; i < IO_BUDGET; ++i) {
        if (task->pending) {
            rt_io status = rt_write(port, task->reply[task->sent]);
            if (status == RT_WAIT)
                return RT_WORK_WAIT_TX;
            if (status != RT_OK)
                return RT_WORK_FAILED;
            ++task->sent;
            --task->pending;
            continue;
        }
        uint8_t octet;
        rt_io status = rt_read(port, &octet);
        if (status == RT_WAIT)
            return RT_WORK_WAIT_RX;
        if (status == RT_LOST) {
            xplat_link_init(&task->rx, task->payload, sizeof task->payload);
            ++task->gateway.invalid;
            continue;
        }
        if (status != RT_OK)
            return RT_WORK_FAILED;
        size_t length = 0;
        task->last_rx = now;
        task->armed = true;
        xplat_link_event event = xplat_link_feed(&task->rx, octet, &length);
        if (event == XPLAT_LINK_MORE)
            continue;
        if (event != XPLAT_LINK_FRAME) {
            ++task->gateway.invalid;
            continue;
        }
        robot_result accepted =
            robot_receive(&task->gateway, task->payload, length, now);
        if (accepted == ROBOT_REJECT)
            continue;
        task->sent = 0;
        task->pending = xplat_link_encode(task->payload, length, task->reply,
                                          sizeof task->reply);
        if (!task->pending)
            return RT_WORK_FAILED;
        if (accepted == ROBOT_ACCEPT) {
            printf("Gateway node=%u accepted=%" PRIu32 " update_errors=%" PRIu32
                   "\n",
                   task->payload[2], task->gateway.accepted,
                   task->gateway.failures);
            if (task->network) {
                esp_err_t error = xp_idf_network_publish(task->payload, length);
                if (error != ESP_OK)
                    printf("Gateway MQTT drop=%d\n", error);
                if (task->udp[0]) {
                    error = xp_idf_network_datagram(
                        task->udp, task->gateway.config.collector_port,
                        task->reply, task->pending);
                    if (error != ESP_OK)
                        printf("Gateway UDP drop=%d\n", error);
                }
            }
        }
    }
    return RT_WORK_READY;
}

static esp_err_t start(gateway_task* task) {
    if (!robot_self_check() ||
        !xplat_link_init(&task->rx, task->payload, sizeof task->payload))
        return ESP_FAIL;
    esp_err_t result = nvs_flash_init();
    if (result == ESP_OK) {
        task->nvs = true;
        result = load_config(task);
    }
    if (result != ESP_OK)
        return result;
    if (!xp_devices_init())
        return xp_idf_io_error();
    if (task->host[0]) {
        result = esp_netif_init();
        if (result == ESP_OK)
            result = esp_event_loop_create_default();
        if (result == ESP_OK) {
            task->loop = true;
#if SOC_WIFI_SUPPORTED && CONFIG_ESP_WIFI_ENABLED
            const bool station = true;
#else
            const bool station = false;
            /* Without an external owner no IP interface can ever appear. */
            if (!esp_netif_get_default_netif())
                return ESP_ERR_NOT_SUPPORTED;
#endif
            result = xp_idf_network_start(
                task->host, task->gateway.config.collector_port, station);
            task->network = result == ESP_OK;
        }
    }
    return result;
}

void app_main(void) {
    static gateway_task task;
    const xp_idf_stream bus = {&xp_port_robot_esp_bus, xp_idf_uart_read,
                               xp_idf_uart_write};
    esp_err_t startup = start(&task);
    const esp_partition_t* running = esp_ota_get_running_partition();
    esp_ota_img_states_t state;
    bool pending = running &&
                   esp_ota_get_state_partition(running, &state) == ESP_OK &&
                   state == ESP_OTA_IMG_PENDING_VERIFY;
    printf("OTA running=%s trial=%d healthy=%d\n",
           running ? running->label : "none", pending, startup == ESP_OK);
    fflush(stdout);
    esp_err_t trial = xp_idf_ota_resolve_trial(startup == ESP_OK);
    if (startup == ESP_OK && trial == ESP_OK) {
        if (pending)
            printf("OTA confirmed=%s\n", running->label);
        esp_err_t update = robot_update_staged();
        if (update != ESP_OK)
            printf("OTA rejected error=%d\n", update);
        printf("Gateway ready nodes=%u timeout=%u\n", ROBOT_NODES,
               task.gateway.config.timeout_ms);
        printf("Gateway heap=%" PRIu32 " minimum=%" PRIu32 " stack_free=%u\n",
               esp_get_free_heap_size(), esp_get_minimum_free_heap_size(),
               (unsigned)uxTaskGetStackHighWaterMark(NULL));
        if (xp_idf_execute(dispatch, &task, &bus, 10) != 0)
            printf("Gateway runtime failed\n");
    } else {
        printf("Gateway startup=%d trial=%d\n", startup, trial);
    }
    esp_err_t network = xp_idf_network_stop();
    esp_err_t io = xp_idf_io_release_all();
    esp_err_t loop = task.loop && network == ESP_OK
                         ? esp_event_loop_delete_default()
                         : ESP_OK;
    esp_err_t nvs = task.nvs && network == ESP_OK && loop == ESP_OK
                        ? nvs_flash_deinit()
                        : ESP_OK;
    printf("Gateway stopped network=%d io=%d loop=%d nvs=%d\n", network, io,
           loop, nvs);
}
