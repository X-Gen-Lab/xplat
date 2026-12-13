#include "xp_can.h"
#include "xplat_cube.h"

static CAN_HandleTypeDef bus;
static unsigned opened, pins;

static void release(void) {
    __HAL_RCC_CAN1_FORCE_RESET();
    __HAL_RCC_CAN1_RELEASE_RESET();
    __HAL_RCC_CAN1_CLK_DISABLE();
    if (pins)
        HAL_GPIO_DeInit(GPIOB, GPIO_PIN_8 | GPIO_PIN_9);
    opened = pins = 0;
}

int xp_can_open(xp_can_mode mode) {
    if (opened || (mode != XP_CAN_NORMAL && mode != XP_CAN_LOOPBACK) ||
        !xp_cube_poll_ready() || HAL_RCC_GetPCLK1Freq() != XPLAT_APB1_HZ ||
        __HAL_RCC_CAN1_IS_CLK_ENABLED() || __HAL_RCC_CAN2_IS_CLK_ENABLED())
        return -1;
    __HAL_RCC_CAN1_CLK_ENABLE();
    bus = (CAN_HandleTypeDef){0};
    bus.Instance = CAN1;
    bus.Init.Prescaler = 2;
    bus.Init.Mode =
        mode == XP_CAN_LOOPBACK ? CAN_MODE_LOOPBACK : CAN_MODE_NORMAL;
    bus.Init.SyncJumpWidth = CAN_SJW_1TQ;
    bus.Init.TimeSeg1 = CAN_BS1_13TQ;
    bus.Init.TimeSeg2 = CAN_BS2_2TQ;
    bus.Init.AutoRetransmission = DISABLE;
    bus.Init.ReceiveFifoLocked = ENABLE;
    CAN_FilterTypeDef filter = {0};
    filter.FilterMode = CAN_FILTERMODE_IDMASK;
    filter.FilterScale = CAN_FILTERSCALE_32BIT;
    filter.FilterFIFOAssignment = CAN_FILTER_FIFO0;
    filter.FilterActivation = ENABLE;
    /* Accept data frames regardless of ID width, reject RTR. */
    filter.FilterMaskIdLow = CAN_RTR_REMOTE;
    filter.SlaveStartFilterBank = 14;
    if (HAL_CAN_Init(&bus) != HAL_OK ||
        HAL_CAN_ConfigFilter(&bus, &filter) != HAL_OK) {
        release();
        return -1;
    }
    if (mode == XP_CAN_NORMAL) {
        __HAL_RCC_GPIOB_CLK_ENABLE();
        GPIO_InitTypeDef pad = {0};
        pad.Pin = GPIO_PIN_8 | GPIO_PIN_9;
        pad.Mode = GPIO_MODE_AF_PP;
        pad.Alternate = GPIO_AF9_CAN1;
        pad.Speed = GPIO_SPEED_FREQ_HIGH;
        HAL_GPIO_Init(GPIOB, &pad);
        pins = 1;
    }
    if (HAL_CAN_Start(&bus) != HAL_OK) {
        release();
        return -1;
    }
    opened = 1;
    return 0;
}

int xp_can_send(const xp_can_frame* frame) {
    if (!opened || __get_IPSR() || xp_can_dlc(frame) < 0 ||
        (frame->flags & XP_CAN_FD) || __HAL_CAN_GET_FLAG(&bus, CAN_FLAG_BOF))
        return -1;
    if (!HAL_CAN_GetTxMailboxesFreeLevel(&bus))
        return 0;
    CAN_TxHeaderTypeDef hdr = {0};
    if (frame->flags & XP_CAN_EXTENDED) {
        hdr.IDE = CAN_ID_EXT;
        hdr.ExtId = frame->id;
    } else {
        hdr.IDE = CAN_ID_STD;
        hdr.StdId = frame->id;
    }
    hdr.RTR = CAN_RTR_DATA;
    hdr.DLC = frame->length;
    /* HAL always fetches the complete eight-byte mailbox. */
    uint8_t data[8] = {0};
    for (unsigned i = 0; i < frame->length; ++i)
        data[i] = frame->data[i];
    uint32_t mailbox;
    return HAL_CAN_AddTxMessage(&bus, &hdr, data, &mailbox) == HAL_OK ? 1 : -1;
}

int xp_can_take(xp_can_frame* out) {
    if (!opened || !out || __get_IPSR() ||
        __HAL_CAN_GET_FLAG(&bus, CAN_FLAG_BOF))
        return -1;
    if (__HAL_CAN_GET_FLAG(&bus, CAN_FLAG_FOV0)) {
        __HAL_CAN_CLEAR_FLAG(&bus, CAN_FLAG_FOV0);
        return -2;
    }
    if (!HAL_CAN_GetRxFifoFillLevel(&bus, CAN_RX_FIFO0))
        return 0;
    CAN_RxHeaderTypeDef hdr;
    xp_can_frame next = {0};
    if (HAL_CAN_GetRxMessage(&bus, CAN_RX_FIFO0, &hdr, next.data) != HAL_OK ||
        hdr.RTR != CAN_RTR_DATA || hdr.DLC > 8)
        return -1;
    next.length = (uint8_t)hdr.DLC;
    if (hdr.IDE == CAN_ID_EXT) {
        next.flags = XP_CAN_EXTENDED;
        next.id = hdr.ExtId;
    } else {
        next.id = hdr.StdId;
    }
    *out = next;
    return 1;
}

int xp_can_close(void) {
    if (!opened || !xp_cube_poll_ready())
        return -1;
    HAL_StatusTypeDef status = HAL_CAN_Stop(&bus);
    release();
    return status == HAL_OK ? 0 : -1;
}
