#include "xp_can.h"
#include "xplat_cube.h"

static FDCAN_HandleTypeDef bus;
static unsigned opened, pins;
static uint32_t original_clock;

static void release(void) {
    __HAL_RCC_FDCAN_FORCE_RESET();
    __HAL_RCC_FDCAN_RELEASE_RESET();
    __HAL_RCC_FDCAN_CLK_DISABLE();
    __HAL_RCC_FDCAN_CONFIG(original_clock);
    if (pins)
        HAL_GPIO_DeInit(GPIOB, GPIO_PIN_8 | GPIO_PIN_9);
    opened = pins = 0;
}

int xp_can_open(xp_can_mode mode) {
    if (opened || (mode != XP_CAN_NORMAL && mode != XP_CAN_LOOPBACK) ||
        !xp_cube_poll_ready() || HAL_RCC_GetPCLK1Freq() != XPLAT_APB1_HZ ||
        __HAL_RCC_FDCAN_IS_CLK_ENABLED())
        return -1;
    /* All G4 FDCAN instances share this gate, source and reset. */
    original_clock = __HAL_RCC_GET_FDCAN_SOURCE();
    __HAL_RCC_FDCAN_CONFIG(RCC_FDCANCLKSOURCE_PCLK1);
    __HAL_RCC_FDCAN_CLK_ENABLE();
    bus = (FDCAN_HandleTypeDef){0};
    bus.Instance = FDCAN1;
    bus.Init.ClockDivider = FDCAN_CLOCK_DIV1;
    bus.Init.FrameFormat = FDCAN_FRAME_FD_BRS;
    bus.Init.Mode = mode == XP_CAN_LOOPBACK ? FDCAN_MODE_INTERNAL_LOOPBACK
                                            : FDCAN_MODE_NORMAL;
    bus.Init.AutoRetransmission = DISABLE;
    bus.Init.ProtocolException = ENABLE;
    bus.Init.NominalPrescaler = 2;
    bus.Init.NominalSyncJumpWidth = 1;
    bus.Init.NominalTimeSeg1 = 13;
    bus.Init.NominalTimeSeg2 = 2;
    bus.Init.DataPrescaler = 1;
    bus.Init.DataSyncJumpWidth = 1;
    bus.Init.DataTimeSeg1 = 13;
    bus.Init.DataTimeSeg2 = 2;
    bus.Init.TxFifoQueueMode = FDCAN_TX_FIFO_OPERATION;
    if (HAL_FDCAN_Init(&bus) != HAL_OK ||
        HAL_FDCAN_ConfigGlobalFilter(
            &bus, FDCAN_ACCEPT_IN_RX_FIFO0, FDCAN_ACCEPT_IN_RX_FIFO0,
            FDCAN_REJECT_REMOTE, FDCAN_REJECT_REMOTE) != HAL_OK) {
        release();
        return -1;
    }
    if (mode == XP_CAN_NORMAL) {
        __HAL_RCC_GPIOB_CLK_ENABLE();
        GPIO_InitTypeDef pad = {0};
        pad.Pin = GPIO_PIN_8 | GPIO_PIN_9;
        pad.Mode = GPIO_MODE_AF_PP;
        pad.Alternate = GPIO_AF9_FDCAN1;
        pad.Speed = GPIO_SPEED_FREQ_HIGH;
        HAL_GPIO_Init(GPIOB, &pad);
        pins = 1;
    }
    if (HAL_FDCAN_Start(&bus) != HAL_OK) {
        release();
        return -1;
    }
    opened = 1;
    return 0;
}

int xp_can_send(const xp_can_frame* frame) {
    int dlc = xp_can_dlc(frame);
    if (!opened || __get_IPSR() || dlc < 0 || (FDCAN1->PSR & FDCAN_PSR_BO))
        return -1;
    if (!HAL_FDCAN_GetTxFifoFreeLevel(&bus))
        return 0;
    FDCAN_TxHeaderTypeDef hdr = {0};
    hdr.Identifier = frame->id;
    hdr.IdType =
        frame->flags & XP_CAN_EXTENDED ? FDCAN_EXTENDED_ID : FDCAN_STANDARD_ID;
    hdr.TxFrameType = FDCAN_DATA_FRAME;
    hdr.DataLength = (unsigned)dlc;
    hdr.ErrorStateIndicator = FDCAN_ESI_ACTIVE;
    hdr.BitRateSwitch =
        frame->flags & XP_CAN_BRS ? FDCAN_BRS_ON : FDCAN_BRS_OFF;
    hdr.FDFormat = frame->flags & XP_CAN_FD ? FDCAN_FD_CAN : FDCAN_CLASSIC_CAN;
    hdr.TxEventFifoControl = FDCAN_NO_TX_EVENTS;
    /* The HAL fetches full words, even for 1..3 byte payloads. */
    uint8_t data[64] = {0};
    for (unsigned i = 0; i < frame->length; ++i)
        data[i] = frame->data[i];
    return HAL_FDCAN_AddMessageToTxFifoQ(&bus, &hdr, data) == HAL_OK ? 1 : -1;
}

int xp_can_take(xp_can_frame* out) {
    if (!opened || !out || __get_IPSR() || (FDCAN1->PSR & FDCAN_PSR_BO))
        return -1;
    if (__HAL_FDCAN_GET_FLAG(&bus, FDCAN_FLAG_RX_FIFO0_MESSAGE_LOST)) {
        __HAL_FDCAN_CLEAR_FLAG(&bus, FDCAN_FLAG_RX_FIFO0_MESSAGE_LOST);
        return -2;
    }
    if (!HAL_FDCAN_GetRxFifoFillLevel(&bus, FDCAN_RX_FIFO0))
        return 0;
    FDCAN_RxHeaderTypeDef hdr;
    xp_can_frame next = {0};
    if (HAL_FDCAN_GetRxMessage(&bus, FDCAN_RX_FIFO0, &hdr, next.data) !=
            HAL_OK ||
        hdr.RxFrameType != FDCAN_DATA_FRAME)
        return -1;
    next.id = hdr.Identifier;
    next.length = (uint8_t)xp_can_length(hdr.DataLength);
    if (hdr.IdType == FDCAN_EXTENDED_ID)
        next.flags |= XP_CAN_EXTENDED;
    if (hdr.FDFormat == FDCAN_FD_CAN)
        next.flags |= XP_CAN_FD;
    if (hdr.BitRateSwitch == FDCAN_BRS_ON)
        next.flags |= XP_CAN_BRS;
    if (xp_can_dlc(&next) < 0)
        return -1;
    *out = next;
    return 1;
}

int xp_can_close(void) {
    if (!opened || !xp_cube_poll_ready())
        return -1;
    HAL_StatusTypeDef status = HAL_FDCAN_Stop(&bus);
    release();
    return status == HAL_OK ? 0 : -1;
}
