#include "esp_event.h"
#include "esp_netif.h"
#include "esp_wifi.h"
#include "esp_wifi_default.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "nvs_flash.h"
#include "wifi_provisioning/manager.h"
#include "wifi_provisioning/scheme_ble.h"
#include <stdio.h>

enum { ENROLLED = 1, FINISHED = 2, FAILED = 4, WINDOW_MS = 180000 };
static EventGroupHandle_t result;
static char salt[16], verifier[384];

static esp_err_t station_input(void) {
    nvs_handle_t store;
    esp_err_t status = nvs_open("xplat-enroll", NVS_READONLY, &store);
    if (status != ESP_OK)
        return status;
    size_t s = sizeof salt, v = sizeof verifier;
    status = nvs_get_blob(store, "salt", salt, &s);
    if (status == ESP_OK)
        status = nvs_get_blob(store, "verifier", verifier, &v);
    nvs_close(store);
    if (status != ESP_OK)
        return status;
    return s == sizeof salt && v == sizeof verifier ? ESP_OK
                                                    : ESP_ERR_INVALID_SIZE;
}

static void event(void* unused, esp_event_base_t base, int32_t id, void* data) {
    if (id == WIFI_PROV_CRED_SUCCESS)
        xEventGroupSetBits(result, ENROLLED);
    else if (id == WIFI_PROV_CRED_FAIL)
        xEventGroupSetBits(result, FAILED);
    else if (id == WIFI_PROV_END)
        xEventGroupSetBits(result, FINISHED);
}

static esp_err_t enroll(void) {
    const wifi_prov_mgr_config_t config = {.scheme = wifi_prov_scheme_ble,
                                           .scheme_event_handler =
                                               WIFI_PROV_EVENT_HANDLER_NONE};
    const wifi_prov_security2_params_t proof = {.salt = salt,
                                                .salt_len = sizeof salt,
                                                .verifier = verifier,
                                                .verifier_len =
                                                    sizeof verifier};
    esp_err_t status = wifi_prov_mgr_init(config);
    if (status != ESP_OK)
        return status;
    bool provisioned = false;
    status = wifi_prov_mgr_is_provisioned(&provisioned);
    if (status == ESP_OK && !provisioned) {
        status = wifi_prov_mgr_start_provisioning(WIFI_PROV_SECURITY_2, &proof,
                                                  "XPlat-Robot", NULL);
        if (status == ESP_OK) {
            EventBits_t done =
                xEventGroupWaitBits(result, FINISHED | FAILED, pdFALSE, pdFALSE,
                                    pdMS_TO_TICKS(WINDOW_MS));
            if (done & FAILED)
                status = ESP_FAIL;
            else if ((done & (ENROLLED | FINISHED)) != (ENROLLED | FINISHED))
                status = ESP_ERR_TIMEOUT;
        }
    }
    wifi_prov_mgr_deinit();
    return status;
}

/* Only deallocate callback state once the event handler is detached. */
static esp_err_t with_events(void) {
    result = xEventGroupCreate();
    if (!result)
        return ESP_ERR_NO_MEM;
    esp_event_handler_instance_t instance;
    esp_err_t status = esp_event_handler_instance_register(
        WIFI_PROV_EVENT, ESP_EVENT_ANY_ID, event, NULL, &instance);
    if (status == ESP_OK) {
        status = enroll();
        esp_err_t release = esp_event_handler_instance_unregister(
            WIFI_PROV_EVENT, ESP_EVENT_ANY_ID, instance);
        if (release != ESP_OK)
            return release;
    }
    vEventGroupDelete(result);
    result = NULL;
    return status;
}

static esp_err_t with_station(bool* attached) {
    esp_netif_config_t cfg = ESP_NETIF_DEFAULT_WIFI_STA();
    esp_netif_t* station = esp_netif_new(&cfg);
    if (!station)
        return ESP_ERR_NO_MEM;
    esp_err_t status = esp_netif_attach_wifi_station(station);
    if (status != ESP_OK) {
        esp_netif_destroy(station);
        return status;
    }
    *attached = true;
    status = esp_wifi_set_default_wifi_sta_handlers();
    wifi_init_config_t wifi = WIFI_INIT_CONFIG_DEFAULT();
    if (status == ESP_OK)
        status = esp_wifi_init(&wifi);
    if (status == ESP_OK) {
        status = with_events();
        esp_err_t release = esp_wifi_stop();
        if (release != ESP_OK && release != ESP_ERR_WIFI_NOT_STARTED)
            return release;
        release = esp_wifi_deinit();
        if (release != ESP_OK)
            return release;
    }
    esp_err_t release =
        esp_wifi_clear_default_wifi_driver_and_handlers(station);
    if (release != ESP_OK)
        return release;
    esp_netif_destroy(station);
    *attached = false;
    return status;
}

void app_main(void) {
    esp_err_t status = nvs_flash_init();
    if (status != ESP_OK) {
        printf("Enrollment NVS unavailable error=%d\n", status);
        return;
    }
    status = station_input();
    if (status != ESP_OK) {
        if (status == ESP_ERR_NVS_NOT_FOUND)
            puts("Enrollment refused missing station record");
        else
            printf("Enrollment invalid record error=%d\n", status);
    } else {
        status = esp_netif_init();
        if (status == ESP_OK)
            status = esp_event_loop_create_default();
        if (status == ESP_OK) {
            bool attached = false;
            status = with_station(&attached);
            if (attached) {
                printf("Enrollment driver retained error=%d\n", status);
                return;
            }
            esp_err_t release = esp_event_loop_delete_default();
            if (release != ESP_OK) {
                printf("Enrollment event release failed error=%d\n", release);
                return;
            }
            if (result) {
                vEventGroupDelete(result);
                result = NULL;
            }
        }
        printf("Enrollment completed status=%d\n", status);
    }
    esp_err_t release = nvs_flash_deinit();
    if (release != ESP_OK)
        printf("Enrollment storage release failed error=%d\n", release);
}
