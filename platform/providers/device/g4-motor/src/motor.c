#include "motor_loop.h"
#include "stm32g4xx_ll_adc.h"
#include "stm32g4xx_ll_dma.h"
#include "stm32g4xx_ll_tim.h"
#include "xplat_cube.h"

/* Only interrupt handlers in one preemption group update loop. Task-side
 * copies and command publication use short PRIMASK critical sections. */
static volatile motor_loop loop;
static unsigned opened;
static volatile uint16_t auxiliary __attribute__((section(".dma"), aligned(4)));

static int released(void) {
    return (GPIOB->IDR & GPIO_PIN_12) != 0;
}

static void disable_output(void) {
    LL_TIM_DisableAllOutputs(TIM1);
    LL_TIM_OC_SetCompareCH1(TIM1, 0);
}

static void inhibit(unsigned fault) {
    disable_output();
    motor_inhibit(&loop, fault);
}

void TIM1_BRK_TIM15_IRQHandler(void) {
    if (LL_TIM_IsActiveFlag_BRK(TIM1)) {
        /* Prevent a level-held BKIN from starving recovery diagnostics. */
        LL_TIM_DisableIT_BRK(TIM1);
        inhibit(XP_MOTOR_BREAK);
        LL_TIM_ClearFlag_BRK(TIM1);
    }
}

void TIM1_UP_TIM16_IRQHandler(void) {
    if (LL_TIM_IsActiveFlag_UPDATE(TIM1)) {
        LL_TIM_ClearFlag_UPDATE(TIM1);
        /* The previous sample's preload has just transferred. Never set
         * MOE automatically on a break release. */
        if (!released() || LL_TIM_IsActiveFlag_BRK(TIM1)) {
            inhibit(XP_MOTOR_BREAK);
            if (released())
                LL_TIM_ClearFlag_BRK(TIM1);
        }
        if (motor_update(&loop))
            LL_TIM_EnableAllOutputs(TIM1);
        else
            LL_TIM_DisableAllOutputs(TIM1);
    }
}

void ADC1_2_IRQHandler(void) {
    if (LL_ADC_IsActiveFlag_JQOVF(ADC1) || LL_ADC_IsActiveFlag_OVR(ADC1)) {
        inhibit(XP_MOTOR_ADC);
        LL_ADC_ClearFlag_JQOVF(ADC1);
        LL_ADC_ClearFlag_OVR(ADC1);
    }
    if (LL_ADC_IsActiveFlag_JEOS(ADC1)) {
        uint16_t current =
            LL_ADC_INJ_ReadConversionData12(ADC1, LL_ADC_INJ_RANK_1);
        LL_ADC_ClearFlag_JEOS(ADC1);
        motor_injected(&loop, current, (uint16_t)LL_TIM_GetCounter(TIM3),
                       released());
        /* Missing the compare preload window invalidates the control step. */
        if (LL_TIM_IsActiveFlag_UPDATE(TIM1) ||
            LL_TIM_GetCounter(TIM1) >= PWM_COUNTS - 64)
            inhibit(XP_MOTOR_TIMING);
        if (loop.sample.fault)
            disable_output();
        else
            LL_TIM_OC_SetCompareCH1(TIM1, loop.sample.duty);
    }
}

static void pins(void) {
    GPIO_InitTypeDef p = {0};
    p.Mode = GPIO_MODE_ANALOG;
    p.Pin = GPIO_PIN_0 | GPIO_PIN_1;
    HAL_GPIO_Init(GPIOA, &p);
    p.Mode = GPIO_MODE_AF_PP;
    p.Speed = GPIO_SPEED_FREQ_HIGH;
    p.Pull = GPIO_PULLDOWN;
    p.Alternate = GPIO_AF6_TIM1;
    p.Pin = GPIO_PIN_8;
    HAL_GPIO_Init(GPIOA, &p);
    p.Pin = GPIO_PIN_12 | GPIO_PIN_13;
    HAL_GPIO_Init(GPIOB, &p);
    p.Alternate = GPIO_AF2_TIM3;
    p.Pin = GPIO_PIN_4 | GPIO_PIN_5;
    HAL_GPIO_Init(GPIOB, &p);
}

static void reset_controllers(void) {
    /* Exclusive claim on both ADC instances covers the common registers. */
    __HAL_RCC_TIM1_FORCE_RESET();
    __HAL_RCC_TIM3_FORCE_RESET();
    __HAL_RCC_ADC12_FORCE_RESET();
    __HAL_RCC_TIM1_RELEASE_RESET();
    __HAL_RCC_TIM3_RELEASE_RESET();
    __HAL_RCC_ADC12_RELEASE_RESET();
}

static void timers(void) {
    LL_TIM_SetAutoReload(TIM1, PWM_COUNTS - 1);
    LL_TIM_OC_SetMode(TIM1, LL_TIM_CHANNEL_CH1, LL_TIM_OCMODE_PWM1);
    LL_TIM_OC_EnablePreload(TIM1, LL_TIM_CHANNEL_CH1);
    TIM1->BDTR = TIM_BDTR_OSSI | TIM_BDTR_OSSR;
    LL_TIM_OC_SetDeadTime(TIM1, DEAD_TICKS);
    LL_TIM_ConfigBRK(TIM1, LL_TIM_BREAK_POLARITY_LOW, LL_TIM_BREAK_FILTER_FDIV1,
                     LL_TIM_BREAK_AFMODE_INPUT);
    LL_TIM_EnableBreakInputSource(TIM1, LL_TIM_BREAK_INPUT_BKIN,
                                  LL_TIM_BKIN_SOURCE_BKIN);
    LL_TIM_EnableBRK(TIM1);
    LL_TIM_CC_EnableChannel(TIM1, LL_TIM_CHANNEL_CH1 | LL_TIM_CHANNEL_CH1N);
    LL_TIM_GenerateEvent_UPDATE(TIM1);
    LL_TIM_ClearFlag_UPDATE(TIM1);
    LL_TIM_SetTriggerOutput(TIM1, LL_TIM_TRGO_UPDATE);
    LL_TIM_SetAutoReload(TIM3, 65535);
    LL_TIM_IC_SetActiveInput(TIM3, LL_TIM_CHANNEL_CH1,
                             LL_TIM_ACTIVEINPUT_DIRECTTI);
    LL_TIM_IC_SetActiveInput(TIM3, LL_TIM_CHANNEL_CH2,
                             LL_TIM_ACTIVEINPUT_DIRECTTI);
    LL_TIM_SetEncoderMode(TIM3, LL_TIM_ENCODERMODE_X4_TI12);
    LL_TIM_CC_EnableChannel(TIM3, LL_TIM_CHANNEL_CH1 | LL_TIM_CHANNEL_CH2);
}

static int sampling(void) {
    LL_ADC_SetCommonClock(ADC12_COMMON, LL_ADC_CLOCK_SYNC_PCLK_DIV2);
    LL_ADC_DisableDeepPowerDown(ADC1);
    LL_ADC_EnableInternalRegulator(ADC1);
    /* At 16 MHz each loop consumes at least one core cycle. */
    for (unsigned i = 0; i < 16 * LL_ADC_DELAY_INTERNAL_REGUL_STAB_US; ++i)
        __NOP();
    LL_ADC_StartCalibration(ADC1, LL_ADC_SINGLE_ENDED);
    for (unsigned n = 0; LL_ADC_IsCalibrationOnGoing(ADC1); ++n)
        if (n == 4096)
            return -1;
    for (unsigned i = 0; i < 2 * LL_ADC_DELAY_CALIB_ENABLE_ADC_CYCLES; ++i)
        __NOP();
    LL_ADC_SetChannelSamplingTime(ADC1, LL_ADC_CHANNEL_1,
                                  LL_ADC_SAMPLINGTIME_24CYCLES_5);
    LL_ADC_SetChannelSamplingTime(ADC1, LL_ADC_CHANNEL_2,
                                  LL_ADC_SAMPLINGTIME_24CYCLES_5);
    LL_ADC_REG_SetSequencerRanks(ADC1, LL_ADC_REG_RANK_1, LL_ADC_CHANNEL_2);
    LL_ADC_REG_SetDMATransfer(ADC1, LL_ADC_REG_DMA_TRANSFER_LIMITED);
    LL_ADC_INJ_SetQueueMode(ADC1, LL_ADC_INJ_QUEUE_DISABLE);
    LL_ADC_INJ_SetSequencerRanks(ADC1, LL_ADC_INJ_RANK_1, LL_ADC_CHANNEL_1);
    LL_ADC_INJ_SetTriggerSource(ADC1, LL_ADC_INJ_TRIG_EXT_TIM1_TRGO);
    LL_ADC_ClearFlag_ADRDY(ADC1);
    LL_ADC_Enable(ADC1);
    for (unsigned n = 0; !LL_ADC_IsActiveFlag_ADRDY(ADC1); ++n)
        if (n == 4096)
            return -1;
    return 0;
}

static void release_resources(void) {
    NVIC_DisableIRQ(TIM1_BRK_TIM15_IRQn);
    NVIC_DisableIRQ(TIM1_UP_TIM16_IRQn);
    NVIC_DisableIRQ(ADC1_2_IRQn);
    disable_output();
    LL_DMA_DisableChannel(DMA1, LL_DMA_CHANNEL_1);
    LL_DMA_ClearFlag_GI1(DMA1);
    reset_controllers();
    HAL_GPIO_DeInit(GPIOA, GPIO_PIN_0 | GPIO_PIN_1 | GPIO_PIN_8);
    HAL_GPIO_DeInit(GPIOB, GPIO_PIN_4 | GPIO_PIN_5 | GPIO_PIN_12 | GPIO_PIN_13);
    NVIC_ClearPendingIRQ(TIM1_BRK_TIM15_IRQn);
    NVIC_ClearPendingIRQ(TIM1_UP_TIM16_IRQn);
    NVIC_ClearPendingIRQ(ADC1_2_IRQn);
    opened = 0;
}

int xp_motor_open(void) {
    if (opened || __get_IPSR() || __get_PRIMASK() ||
        SystemCoreClock != XPLAT_CPU_HZ ||
        (RCC->CFGR & (RCC_CFGR_PPRE1 | RCC_CFGR_PPRE2)))
        return -1;
    __HAL_RCC_GPIOA_CLK_ENABLE();
    __HAL_RCC_GPIOB_CLK_ENABLE();
    __HAL_RCC_TIM1_CLK_ENABLE();
    __HAL_RCC_TIM3_CLK_ENABLE();
    __HAL_RCC_ADC12_CLK_ENABLE();
    __HAL_RCC_DMAMUX1_CLK_ENABLE();
    __HAL_RCC_DMA1_CLK_ENABLE();
    if (LL_DMA_IsEnabledChannel(DMA1, LL_DMA_CHANNEL_1))
        return -1;
    reset_controllers();
    pins();
    timers();
    if (sampling()) {
        release_resources();
        return -1;
    }
    loop = (motor_loop){0};
    NVIC_SetPriority(ADC1_2_IRQn, 2);
    NVIC_SetPriority(TIM1_UP_TIM16_IRQn, 2);
    NVIC_SetPriority(TIM1_BRK_TIM15_IRQn, 2);
    NVIC_ClearPendingIRQ(TIM1_BRK_TIM15_IRQn);
    NVIC_ClearPendingIRQ(TIM1_UP_TIM16_IRQn);
    NVIC_ClearPendingIRQ(ADC1_2_IRQn);
    NVIC_EnableIRQ(TIM1_BRK_TIM15_IRQn);
    NVIC_EnableIRQ(TIM1_UP_TIM16_IRQn);
    NVIC_EnableIRQ(ADC1_2_IRQn);
    LL_TIM_EnableIT_BRK(TIM1);
    LL_TIM_EnableIT_UPDATE(TIM1);
    LL_ADC_EnableIT_JEOS(ADC1);
    LL_ADC_EnableIT_JQOVF(ADC1);
    LL_ADC_EnableIT_OVR(ADC1);
    LL_ADC_INJ_StartConversion(ADC1);
    LL_TIM_EnableCounter(TIM3);
    LL_TIM_EnableCounter(TIM1);
    opened = 1;
    return 0;
}

int xp_motor_aux(uint16_t* out) {
    if (!opened || !out || __get_IPSR() || __get_PRIMASK() ||
        LL_ADC_REG_IsConversionOngoing(ADC1) ||
        LL_DMA_IsEnabledChannel(DMA1, LL_DMA_CHANNEL_1))
        return -1;
    if (loop.sample.fault & (XP_MOTOR_DMA | XP_MOTOR_ADC))
        return -1;
    /* Normal mode, one half-word. The CPU owns auxiliary only after TC. */
    DMA1_Channel1->CCR = 0;
    LL_DMA_ClearFlag_GI1(DMA1);
    LL_DMA_SetPeriphRequest(DMA1, LL_DMA_CHANNEL_1, LL_DMAMUX_REQ_ADC1);
    LL_DMA_ConfigTransfer(DMA1, LL_DMA_CHANNEL_1,
                          LL_DMA_DIRECTION_PERIPH_TO_MEMORY |
                              LL_DMA_MODE_NORMAL | LL_DMA_PDATAALIGN_HALFWORD |
                              LL_DMA_MDATAALIGN_HALFWORD);
    LL_DMA_SetPeriphAddress(DMA1, LL_DMA_CHANNEL_1, (uint32_t)&ADC1->DR);
    LL_DMA_SetMemoryAddress(DMA1, LL_DMA_CHANNEL_1, (uint32_t)&auxiliary);
    LL_DMA_SetDataLength(DMA1, LL_DMA_CHANNEL_1, 1);
    __DMB();
    LL_DMA_EnableChannel(DMA1, LL_DMA_CHANNEL_1);
    LL_ADC_REG_StartConversion(ADC1);
    unsigned n = 4096;
    while (!LL_DMA_IsActiveFlag_TC1(DMA1) && !LL_DMA_IsActiveFlag_TE1(DMA1) &&
           n)
        --n;
    LL_DMA_DisableChannel(DMA1, LL_DMA_CHANNEL_1);
    __DMB();
    if (!n || LL_DMA_IsActiveFlag_TE1(DMA1) ||
        LL_DMA_GetDataLength(DMA1, LL_DMA_CHANNEL_1)) {
        __disable_irq();
        inhibit(XP_MOTOR_DMA);
        __enable_irq();
        return -1;
    }
    *out = auxiliary;
    return 0;
}

int xp_motor_drive(uint16_t demand, uint16_t trip, uint16_t lease) {
    if (!opened || __get_IPSR() || __get_PRIMASK())
        return -1;
    __disable_irq();
    if (!released() || LL_TIM_IsActiveFlag_BRK(TIM1))
        inhibit(XP_MOTOR_BREAK);
    int result = motor_request(&loop, demand, trip, lease);
    if (result)
        disable_output();
    __enable_irq();
    return result;
}

int xp_motor_stop(void) {
    if (!opened || __get_IPSR() || __get_PRIMASK())
        return -1;
    __disable_irq();
    inhibit(0);
    __enable_irq();
    return 0;
}

int xp_motor_read(xp_motor_sample* out) {
    if (!opened || !out || __get_IPSR() || __get_PRIMASK())
        return -1;
    __disable_irq();
    *out = loop.sample;
    __enable_irq();
    return 0;
}

int xp_motor_recover(void) {
    if (!opened || __get_IPSR() || __get_PRIMASK())
        return -1;
    __disable_irq();
    int result = -1;
    /* Do not acknowledge a fresh event between qualification and rearm. */
    if (released() && !LL_TIM_IsActiveFlag_BRK(TIM1) && !motor_clear(&loop)) {
        LL_TIM_EnableIT_BRK(TIM1);
        result = 0;
    }
    __enable_irq();
    return result;
}

int xp_motor_close(void) {
    if (!opened || __get_IPSR() || __get_PRIMASK())
        return -1;
    __disable_irq();
    disable_output();
    LL_TIM_DisableCounter(TIM1);
    NVIC_DisableIRQ(TIM1_BRK_TIM15_IRQn);
    NVIC_DisableIRQ(TIM1_UP_TIM16_IRQn);
    NVIC_DisableIRQ(ADC1_2_IRQn);
    __enable_irq();
    release_resources();
    return 0;
}
