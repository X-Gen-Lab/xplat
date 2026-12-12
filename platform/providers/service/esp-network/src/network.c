#include "esp_crt_bundle.h"
#include "esp_event.h"
#include "esp_netif.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "lwip/sockets.h"
#include "mqtt_client.h"
#include "soc/soc_caps.h"
#include "xp_connection.h"
#include "xp_idf_network.h"
#include <string.h>
#include <unistd.h>

#if SOC_WIFI_SUPPORTED && CONFIG_ESP_WIFI_ENABLED
#include "esp_wifi.h"
#include "esp_wifi_default.h"
#define XP_STATION 1
#endif

enum { PAYLOAD_LIMIT = 512 };
static struct {
    esp_mqtt_client_handle_t client;
    bool running, launched;
    xp_idf_network_status status;
#ifdef XP_STATION
    esp_netif_t* sta;
    bool attached, initialized, started;
    esp_event_handler_instance_t wifi_cb, ip_cb;
    xp_connection radio;
#endif
} service;

/* Only these fields cross SDK event-task boundaries. No handle or blocking
 * operation is touched while the critical section is held. */
static portMUX_TYPE guard = portMUX_INITIALIZER_UNLOCKED;
static struct observations {
    bool entered, up, ip;
    int error, radio_error;
    uint32_t successes, failures;
} events;

static void mqtt_event(void* unused, esp_event_base_t base, int32_t event,
                       void* data) {
    const esp_mqtt_event_t* detail = data;
    taskENTER_CRITICAL(&guard);
    if (event == MQTT_EVENT_BEFORE_CONNECT) {
        events.entered = true;
    } else if (event == MQTT_EVENT_CONNECTED) {
        events.up = true;
        ++events.successes;
        events.error = 0;
    } else if (event == MQTT_EVENT_DISCONNECTED || event == MQTT_EVENT_ERROR) {
        if (event == MQTT_EVENT_ERROR || events.up) {
            ++events.failures;
            events.error = event == MQTT_EVENT_ERROR && detail &&
                                   detail->error_handle &&
                                   detail->error_handle->error_type
                               ? (int)detail->error_handle->error_type
                               : ESP_FAIL;
        }
        events.up = false;
    }
    taskEXIT_CRITICAL(&guard);
}

#ifdef XP_STATION
static void radio_event(void* arg, esp_event_base_t base, int32_t event,
                        void* data) {
    taskENTER_CRITICAL(&guard);
    if (base == WIFI_EVENT && event == WIFI_EVENT_STA_DISCONNECTED) {
        events.ip = false;
        events.up = false;
        events.radio_error =
            data ? ((wifi_event_sta_disconnected_t*)data)->reason : ESP_FAIL;
        if (!events.radio_error)
            events.radio_error = ESP_FAIL;
    } else if (base == IP_EVENT && event == IP_EVENT_STA_GOT_IP && data &&
               ((ip_event_got_ip_t*)data)->esp_netif == arg) {
        events.ip = ((ip_event_got_ip_t*)data)->ip_info.ip.addr != 0;
    } else if (base == IP_EVENT && event == IP_EVENT_STA_LOST_IP) {
        events.ip = false;
        events.up = false;
        events.radio_error = ESP_ERR_TIMEOUT;
    }
    taskEXIT_CRITICAL(&guard);
}

static esp_err_t station_start(void) {
    esp_netif_config_t cfg = ESP_NETIF_DEFAULT_WIFI_STA();
    wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
    esp_err_t error;
    service.sta = esp_netif_new(&cfg);
    if (!service.sta)
        return ESP_ERR_NO_MEM;
    error = esp_netif_attach_wifi_station(service.sta);
    if (error != ESP_OK)
        return error;
    service.attached = true;
    error = esp_wifi_set_default_wifi_sta_handlers();
    if (error != ESP_OK)
        return error;
    error = esp_wifi_init(&init);
    if (error != ESP_OK)
        return error;
    service.initialized = true;
    error = esp_event_handler_instance_register(
        WIFI_EVENT, WIFI_EVENT_STA_DISCONNECTED, radio_event, service.sta,
        &service.wifi_cb);
    if (error != ESP_OK)
        return error;
    error = esp_event_handler_instance_register(
        IP_EVENT, ESP_EVENT_ANY_ID, radio_event, service.sta, &service.ip_cb);
    if (error != ESP_OK)
        return error;
    error = esp_wifi_set_mode(WIFI_MODE_STA);
    if (error != ESP_OK)
        return error;
    error = esp_wifi_start();
    if (error != ESP_OK)
        return error;
    service.started = true;
    xp_connection_init(&service.radio, 15000, 250, 30000);
    return ESP_OK;
}

static esp_err_t station_stop(void) {
    esp_err_t error;
    xp_connection_cancel(&service.radio);
    if (service.started) {
        error = esp_wifi_stop();
        if (error != ESP_OK)
            return error;
        service.started = false;
    }
    if (service.ip_cb) {
        error = esp_event_handler_instance_unregister(
            IP_EVENT, ESP_EVENT_ANY_ID, service.ip_cb);
        if (error != ESP_OK)
            return error;
        service.ip_cb = NULL;
    }
    if (service.wifi_cb) {
        error = esp_event_handler_instance_unregister(
            WIFI_EVENT, WIFI_EVENT_STA_DISCONNECTED, service.wifi_cb);
        if (error != ESP_OK)
            return error;
        service.wifi_cb = NULL;
    }
    if (service.initialized) {
        error = esp_wifi_deinit();
        if (error != ESP_OK)
            return error;
        service.initialized = false;
    }
    if (service.attached) {
        error = esp_wifi_clear_default_wifi_driver_and_handlers(service.sta);
        if (error != ESP_OK)
            return error;
        service.attached = false;
    }
    if (service.sta)
        esp_netif_destroy(service.sta);
    service.sta = NULL;
    return ESP_OK;
}
#endif

esp_err_t xp_idf_network_stop(void) {
    esp_err_t error;
    service.running = false;
    if (service.launched) {
        /* esp_mqtt_client_start returns after task creation. The task sets its
         * own running flag. Never destroy the handle between those events. */
        for (unsigned i = 0;; ++i) {
            taskENTER_CRITICAL(&guard);
            bool entered = events.entered;
            taskEXIT_CRITICAL(&guard);
            if (entered)
                break;
            if (i >= 100)
                return ESP_ERR_TIMEOUT;
            vTaskDelay(1);
        }
        error = esp_mqtt_client_stop(service.client);
        if (error != ESP_OK)
            return error;
        service.launched = false;
    }
    if (service.client) {
        error = esp_mqtt_client_destroy(service.client);
        if (error != ESP_OK)
            return error;
        service.client = NULL;
    }
#ifdef XP_STATION
    error = station_stop();
    if (error != ESP_OK)
        return error;
#endif
    service.status = (xp_idf_network_status){0};
    taskENTER_CRITICAL(&guard);
    events = (struct observations){0};
    taskEXIT_CRITICAL(&guard);
    return ESP_OK;
}

esp_err_t xp_idf_network_start(const char* host, uint16_t port, bool station) {
    if (!xp_endpoint_valid(host, false) || !port)
        return ESP_ERR_INVALID_ARG;
    if (service.client)
        return ESP_ERR_INVALID_STATE;
    esp_err_t error = ESP_OK;
#ifdef XP_STATION
    if (service.sta)
        return ESP_ERR_INVALID_STATE;
    if (station)
        error = station_start();
#else
    if (station)
        return ESP_ERR_NOT_SUPPORTED;
#endif
    const esp_mqtt_client_config_t mqtt = {
        .broker.address.hostname = host,
        .broker.address.port = port,
        .broker.address.transport = MQTT_TRANSPORT_OVER_SSL,
        .broker.verification.crt_bundle_attach = esp_crt_bundle_attach,
        .network.reconnect_timeout_ms = 5000,
        .network.timeout_ms = 5000,
        .outbox.limit = 8192};
    if (error == ESP_OK) {
        service.client = esp_mqtt_client_init(&mqtt);
        if (!service.client)
            error = ESP_ERR_NO_MEM;
    }
    if (error == ESP_OK)
        error = esp_mqtt_client_register_event(service.client, MQTT_EVENT_ANY,
                                               mqtt_event, NULL);
    if (error == ESP_OK)
        error = esp_mqtt_client_start(service.client);
    if (error != ESP_OK) {
        esp_err_t released = xp_idf_network_stop();
        return released == ESP_OK ? error : released;
    }
    service.status = (xp_idf_network_status){0};
    service.launched = service.running = true;
    return ESP_OK;
}

xp_idf_network_status xp_idf_network_step(uint32_t now) {
    if (!service.running)
        return (xp_idf_network_status){.last_error = ESP_ERR_INVALID_STATE};
    taskENTER_CRITICAL(&guard);
    const struct observations sample = events;
    taskEXIT_CRITICAL(&guard);
    xp_idf_network_status* status = &service.status;
    status->ip = false;
    status->connections = sample.successes;
    status->failures = sample.failures;
    status->last_error = sample.error;
#ifdef XP_STATION
    if (service.started) {
        xp_connection* radio = &service.radio;
        xp_phase before = radio->phase;
        if (sample.radio_error &&
            (before == XP_CONNECTING || before == XP_CONNECTED))
            xp_connection_lost(radio, radio->token, now, sample.radio_error);
        else if (sample.ip && before == XP_CONNECTING)
            xp_connection_ready(radio, radio->token, now);
        uint32_t token = xp_connection_step(radio, now);
        if (token) {
            /* Ignore IP/loss notifications from a previous backoff window. */
            taskENTER_CRITICAL(&guard);
            events.ip = false;
            events.radio_error = 0;
            taskEXIT_CRITICAL(&guard);
            esp_err_t result = esp_wifi_connect();
            if (result != ESP_OK)
                xp_connection_lost(radio, token, now, result);
        } else if ((before == XP_CONNECTING || before == XP_CONNECTED) &&
                   radio->phase == XP_BACKOFF &&
                   (radio->error == XP_CONNECT_TIMEOUT ||
                    radio->error == ESP_ERR_TIMEOUT)) {
            esp_err_t result = esp_wifi_disconnect();
            if (result != ESP_OK)
                radio->error = result;
        }
        status->ip = radio->phase == XP_CONNECTED;
        status->failures += radio->failures;
        if (radio->error)
            status->last_error = radio->error;
    } else
#else
    (void)now;
#endif
    {
        /* The caller owns this netif through stop. MQTT and UDP have
         * independent availability when only the broker is down. */
        esp_netif_t* netif = esp_netif_get_default_netif();
        esp_netif_ip_info_t info;
        status->ip = netif && esp_netif_is_netif_up(netif) &&
                     esp_netif_get_ip_info(netif, &info) == ESP_OK &&
                     info.ip.addr;
    }
    status->broker = status->ip && sample.up;
    return *status;
}

esp_err_t xp_idf_network_publish(const uint8_t* data, size_t size) {
    if (!data || !size || size > PAYLOAD_LIMIT)
        return ESP_ERR_INVALID_ARG;
    if (!service.running)
        return ESP_ERR_INVALID_STATE;
    taskENTER_CRITICAL(&guard);
    bool up = events.up;
    taskEXIT_CRITICAL(&guard);
    if (!service.status.broker || !up) {
        ++service.status.dropped;
        return ESP_ERR_INVALID_STATE;
    }
    int result =
        esp_mqtt_client_enqueue(service.client, "robot/telemetry",
                                (const char*)data, (int)size, 1, 0, true);
    if (result < 0) {
        ++service.status.dropped;
        return result == -2 ? ESP_ERR_NO_MEM : ESP_FAIL;
    }
    return ESP_OK;
}

esp_err_t xp_idf_network_datagram(const char* address, uint16_t port,
                                  const uint8_t* data, size_t size) {
    struct sockaddr_in target = {.sin_family = AF_INET,
                                 .sin_port = htons(port)};
    if (!xp_endpoint_valid(address, true) || !port || !data || !size ||
        size > PAYLOAD_LIMIT ||
        inet_pton(AF_INET, address, &target.sin_addr) != 1)
        return ESP_ERR_INVALID_ARG;
    if (!service.running || !service.status.ip)
        return ESP_ERR_INVALID_STATE;
    int fd = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    if (fd < 0)
        return ESP_FAIL;
    ssize_t written = sendto(fd, data, size, MSG_DONTWAIT,
                             (struct sockaddr*)&target, sizeof target);
    int result = close(fd);
    return written == (ssize_t)size && !result ? ESP_OK : ESP_FAIL;
}
