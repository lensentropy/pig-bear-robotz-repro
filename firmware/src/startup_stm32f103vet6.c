/*
 * startup_stm32f103vet6.c — vector table and reset handler for STM32F103VET6
 * (Cortex-M3, high-density, 60 peripheral IRQs).  No C runtime needed: .data
 * is copied and .bss zeroed here, then main() runs.
 */
#include <stdint.h>

extern uint32_t _estack;
extern uint32_t _sidata;
extern uint32_t _sdata;
extern uint32_t _edata;
extern uint32_t _sbss;
extern uint32_t _ebss;
extern int main(void);

void Reset_Handler(void);
void Default_Handler(void);
void NMI_Handler(void);
void HardFault_Handler(void);
void MemManage_Handler(void);
void BusFault_Handler(void);
void UsageFault_Handler(void);
void SVC_Handler(void);
void DebugMon_Handler(void);
void PendSV_Handler(void);
void SysTick_Handler(void);

/* Peripheral interrupt names (STM32F103 high-density, RM0008 table 63). */
#define IRQ_LIST(X) \
    X(WWDG_IRQHandler) X(PVD_IRQHandler) X(TAMPER_IRQHandler) X(RTC_IRQHandler) \
    X(FLASH_IRQHandler) X(RCC_IRQHandler) X(EXTI0_IRQHandler) X(EXTI1_IRQHandler) \
    X(EXTI2_IRQHandler) X(EXTI3_IRQHandler) X(EXTI4_IRQHandler) \
    X(DMA1_Channel1_IRQHandler) X(DMA1_Channel2_IRQHandler) X(DMA1_Channel3_IRQHandler) \
    X(DMA1_Channel4_IRQHandler) X(DMA1_Channel5_IRQHandler) X(DMA1_Channel6_IRQHandler) \
    X(DMA1_Channel7_IRQHandler) X(ADC1_2_IRQHandler) X(USB_HP_CAN1_TX_IRQHandler) \
    X(USB_LP_CAN1_RX0_IRQHandler) X(CAN1_RX1_IRQHandler) X(CAN1_SCE_IRQHandler) \
    X(EXTI9_5_IRQHandler) X(TIM1_BRK_IRQHandler) X(TIM1_UP_IRQHandler) \
    X(TIM1_TRG_COM_IRQHandler) X(TIM1_CC_IRQHandler) X(TIM2_IRQHandler) \
    X(TIM3_IRQHandler) X(TIM4_IRQHandler) X(I2C1_EV_IRQHandler) X(I2C1_ER_IRQHandler) \
    X(I2C2_EV_IRQHandler) X(I2C2_ER_IRQHandler) X(SPI1_IRQHandler) X(SPI2_IRQHandler) \
    X(USART1_IRQHandler) X(USART2_IRQHandler) X(USART3_IRQHandler) \
    X(EXTI15_10_IRQHandler) X(RTC_Alarm_IRQHandler) X(USBWakeUp_IRQHandler) \
    X(TIM8_BRK_IRQHandler) X(TIM8_UP_IRQHandler) X(TIM8_TRG_COM_IRQHandler) \
    X(TIM8_CC_IRQHandler) X(ADC3_IRQHandler) X(FSMC_IRQHandler) X(SDIO_IRQHandler) \
    X(TIM5_IRQHandler) X(SPI3_IRQHandler) X(UART4_IRQHandler) X(UART5_IRQHandler) \
    X(TIM6_IRQHandler) X(TIM7_IRQHandler) X(DMA2_Channel1_IRQHandler) \
    X(DMA2_Channel2_IRQHandler) X(DMA2_Channel3_IRQHandler) X(DMA2_Channel4_5_IRQHandler)

#define DECLARE_IRQ(name) void name(void) __attribute__((weak, alias("Default_Handler")));
IRQ_LIST(DECLARE_IRQ)
#undef DECLARE_IRQ
#define VECTOR_IRQ(name) (uint32_t)name,
#define IRQ_VECTORS IRQ_LIST(VECTOR_IRQ)

/* Weak default handlers: strong definitions in drivers.c override them. */
void NMI_Handler(void) __attribute__((weak, alias("Default_Handler")));
void HardFault_Handler(void) __attribute__((weak, alias("Default_Handler")));
void MemManage_Handler(void) __attribute__((weak, alias("Default_Handler")));
void BusFault_Handler(void) __attribute__((weak, alias("Default_Handler")));
void UsageFault_Handler(void) __attribute__((weak, alias("Default_Handler")));
void SVC_Handler(void) __attribute__((weak, alias("Default_Handler")));
void DebugMon_Handler(void) __attribute__((weak, alias("Default_Handler")));
void PendSV_Handler(void) __attribute__((weak, alias("Default_Handler")));
void SysTick_Handler(void) __attribute__((weak, alias("Default_Handler")));

void Default_Handler(void)
{
    for (;;) {
        /* Unexpected exception / interrupt: stay here (watchdog resets). */
    }
}

__attribute__((section(".isr_vector"), used))
const uint32_t g_vectors[16 + 60] = {
    (uint32_t)&_estack,            /* 0  initial MSP */
    (uint32_t)Reset_Handler,       /* 1  reset */
    (uint32_t)NMI_Handler,         /* 2 */
    (uint32_t)HardFault_Handler,   /* 3 */
    (uint32_t)MemManage_Handler,   /* 4 */
    (uint32_t)BusFault_Handler,    /* 5 */
    (uint32_t)UsageFault_Handler,  /* 6 */
    0u, 0u, 0u, 0u,                /* 7..10 reserved */
    (uint32_t)SVC_Handler,         /* 11 */
    (uint32_t)DebugMon_Handler,    /* 12 */
    0u,                            /* 13 reserved */
    (uint32_t)PendSV_Handler,      /* 14 */
    (uint32_t)SysTick_Handler,     /* 15 */
    IRQ_VECTORS                    /* 16..75: 60 peripheral IRQs */
};

void Reset_Handler(void)
{
    /* Copy .data initialisers from FLASH (LMA) to RAM (VMA). */
    uint32_t *src = &_sidata;
    uint32_t *dst = &_sdata;
    while (dst < &_edata) {
        *dst++ = *src++;
    }
    /* Zero .bss. */
    for (dst = &_sbss; dst < &_ebss; ++dst) {
        *dst = 0u;
    }
    (void)main();
    for (;;) {
    }
}
