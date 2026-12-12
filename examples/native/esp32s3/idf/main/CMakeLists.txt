idf_component_register(SRCS "../../gateway/src/gateway.c"
                       PRIV_REQUIRES xplat_link esp_driver_uart freertos esp_common
                       REQUIRED_IDF_TARGETS esp32s3)
