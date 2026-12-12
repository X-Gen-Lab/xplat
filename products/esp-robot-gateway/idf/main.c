#include "esp_event.h"
#include "esp_netif.h"
#include "esp_system.h"
#include "gateway.h"
#include "nvs_flash.h"
#include "soc/soc_caps.h"
#include "xp_devices.h"
#include "xp_idf_network.h"
#include "xp_idf_ota.h"
#include "xp_idf_runtime.h"
#include <inttypes.h>
#include <stdio.h>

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
    bool armed, network, broker;
    char host[254];
    char udp[16];
} gateway_task;

static esp_err_t load_config(gateway_task* task) {
    nvs_handle_t store;
    uint8_t record[ROBOT_CONFIG_SIZE];
    size_t length = sizeof record;
    robot_config config = {DEFAULT_TIMEOUT, DEFAULT_TLS_PORT};
    esp_err_t result = nvs_open("xplat-robot", NVS_READWRITE, &store);
    if (result != ESP_OK)
        return result;
    result = nvs_get_blob(store, "config", record, &length);
    if (result == ESP_ERR_NVS_NOT_FOUND) {
        /* Initialize once, never replace a corrupt or unreadable record. */
        if (!robot_config_write(config, record))
            result = ESP_FAIL;
        else
            result = nvs_set_blob(store, "config", record, sizeof record);
        if (result == ESP_OK)
            result = nvs_commit(store);
        if (result == ESP_OK) {
            length = sizeof record;
            result = nvs_get_blob(store, "config", record, &length);
        }
    }
    if (result == ESP_OK && (!robot_config_read(&config, record, length) ||
                             !robot_gateway_init(&task->gateway, config)))
        result = ESP_ERR_INVALID_CRC;
    if (result == ESP_OK) {
        length = sizeof task->host;
        result = nvs_get_str(store, "broker", task->host, &length);
        if (result == ESP_ERR_NVS_NOT_FOUND)
            result = ESP_OK;
    }
    if (result == ESP_OK) {
        length = sizeof task->udp;
        result = nvs_get_str(store, "udp", task->udp, &length);
        if (result == ESP_ERR_NVS_NOT_FOUND)
            result = ESP_OK;
    }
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
    if (result == ESP_OK)
        result = load_config(task);
    if (result != ESP_OK)
        return result;
    if (!xp_devices_init())
        return xp_idf_io_error();
    if (task->host[0]) {
        result = esp_netif_init();
        if (result == ESP_OK)
            result = esp_event_loop_create_default();
        if (result == ESP_OK) {
#if SOC_WIFI_SUPPORTED && CONFIG_ESP_WIFI_ENABLED
            const bool station = true;
#else
            const bool station = false;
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
    esp_err_t trial = xp_idf_ota_resolve_trial(startup == ESP_OK);
    if (startup == ESP_OK && trial == ESP_OK) {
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
    printf("Gateway stopped network=%d io=%d\n", network, io);
}
