#include "esp_eth.h"
#include "esp_netif.h"
#include "xp_idf_emac.h"

static struct {
    esp_eth_mac_t* mac;
    esp_eth_phy_t* phy;
    esp_eth_handle_t driver;
    esp_eth_netif_glue_handle_t glue;
    esp_netif_t* netif;
    esp_err_t status;
    bool started;
} link_state;

esp_err_t xp_idf_emac_error(void) {
    return link_state.status;
}

esp_err_t xp_idf_emac_stop(void) {
    esp_err_t result;
    if (link_state.started) {
        result = esp_eth_stop(link_state.driver);
        /* IDF 5.5 also transitions to STOP when start failed before
         * arming its timer, in which case timer_stop returns INVALID_STATE. */
        if (result != ESP_OK && result != ESP_ERR_INVALID_STATE)
            return result;
        link_state.started = false;
    }
    if (link_state.glue) {
        result = esp_eth_del_netif_glue(link_state.glue);
        if (result != ESP_OK)
            return result;
        link_state.glue = NULL;
    }
    if (link_state.netif) {
        esp_netif_destroy(link_state.netif);
        link_state.netif = NULL;
    }
    if (link_state.driver) {
        result = esp_eth_driver_uninstall(link_state.driver);
        if (result != ESP_OK)
            return result;
        link_state.driver = NULL;
    }
    if (link_state.phy) {
        result = link_state.phy->del(link_state.phy);
        if (result != ESP_OK)
            return result;
        link_state.phy = NULL;
    }
    if (link_state.mac) {
        result = link_state.mac->del(link_state.mac);
        if (result != ESP_OK)
            return result;
        link_state.mac = NULL;
    }
    return ESP_OK;
}

static esp_err_t start(const xp_idf_emac* pins) {
    eth_mac_config_t mac = ETH_MAC_DEFAULT_CONFIG();
    eth_phy_config_t phy = ETH_PHY_DEFAULT_CONFIG();
    eth_esp32_emac_config_t hw = ETH_ESP32_EMAC_DEFAULT_CONFIG();
    hw.smi_gpio.mdc_num = pins->mdc;
    hw.smi_gpio.mdio_num = pins->mdio;
    hw.interface = EMAC_DATA_INTERFACE_RMII;
    hw.clock_config.rmii.clock_mode = EMAC_CLK_EXT_IN;
    hw.clock_config.rmii.clock_gpio = pins->clk;
    hw.emac_dataif_gpio.rmii =
        (eth_mac_rmii_gpio_config_t){.tx_en_num = pins->txen,
                                     .txd0_num = pins->txd0,
                                     .txd1_num = pins->txd1,
                                     .crs_dv_num = pins->rxdv,
                                     .rxd0_num = pins->rxd0,
                                     .rxd1_num = pins->rxd1};
    phy.reset_gpio_num = pins->reset;
    phy.phy_addr = ESP_ETH_PHY_ADDR_AUTO;
    link_state.mac = esp_eth_mac_new_esp32(&hw, &mac);
    if (!link_state.mac)
        return ESP_ERR_NO_MEM;
    link_state.phy = esp_eth_phy_new_ip101(&phy);
    if (!link_state.phy)
        return ESP_ERR_NO_MEM;
    esp_eth_config_t cfg = ETH_DEFAULT_CONFIG(link_state.mac, link_state.phy);
    esp_err_t result = esp_eth_driver_install(&cfg, &link_state.driver);
    if (result != ESP_OK)
        return result;
    esp_netif_config_t net = ESP_NETIF_DEFAULT_ETH();
    link_state.netif = esp_netif_new(&net);
    if (!link_state.netif)
        return ESP_ERR_NO_MEM;
    link_state.glue = esp_eth_new_netif_glue(link_state.driver);
    if (!link_state.glue)
        return ESP_FAIL;
    result = esp_netif_attach(link_state.netif, link_state.glue);
    if (result != ESP_OK)
        return result;
    link_state.started = true;
    return esp_eth_start(link_state.driver);
}

int xp_idf_emac_init(const xp_idf_emac* device) {
    if (!device || device->selector != 0) {
        link_state.status = ESP_ERR_INVALID_ARG;
        return 0;
    }
    if (link_state.mac) {
        link_state.status = ESP_ERR_INVALID_STATE;
        return 0;
    }
    link_state.status = start(device);
    if (link_state.status != ESP_OK) {
        esp_err_t released = xp_idf_emac_stop();
        if (released != ESP_OK)
            link_state.status = released;
        return 0;
    }
    return 1;
}
