/*
 * board.h — PIG-BEAR blue board (STM32F103VET6) board-level constants and pin map.
 *
 * MCU   : STM32F103VET6 (LQFP100, Cortex-M3 r1p1, 512 KiB Flash, 64 KiB SRAM, 72 MHz max)
 * Clock : 8 MHz HSE -> PLL x9 -> SYSCLK 72 MHz, APB1 36 MHz (TIM3 72 MHz), APB2 72 MHz
 *         LSE 32.768 kHz is NOT fitted on the Rev A blue board (no coin cell,
 *         RTC unused); this firmware never enables or depends on LSE.
 * Boot  : BOOT0 pulled down (boot from main Flash)
 *
 * The pin allocation below is FIXED by the project lead and is mirrored in
 * pig-bear-robotz-repro/docs/firmware.md and g_board_pinout[] in board.c.
 * Hardware schematic must follow this table.
 */
#ifndef PIGBEAR_BOARD_H
#define PIGBEAR_BOARD_H

#include <stdint.h>

#define BOARD_MCU_NAME          "STM32F103VET6"
#define BOARD_FLASH_BYTES       (512u * 1024u)
#define BOARD_SRAM_BYTES        (64u * 1024u)
#define BOARD_FLASH_ORIGIN      0x08000000u
#define BOARD_SRAM_ORIGIN       0x20000000u

#define BOARD_HSE_HZ            8000000u
/* LSE 32.768 kHz: NOT fitted on Rev A; kept only as a board reference value. */
#define BOARD_LSE_HZ            32768u
#define BOARD_SYSCLK_HZ         72000000u
#define BOARD_APB1_HZ           36000000u
#define BOARD_APB2_HZ           72000000u

/* ---- fixed pin allocation (port, pin number) ------------------------------ */
/* SWD (left at reset default, never reconfigured) */
#define BOARD_PIN_SWDIO         13u   /* PA13 */
#define BOARD_PIN_SWCLK         14u   /* PA14 */
/* USB FS (reserved; no USB stack in this firmware) */
#define BOARD_PIN_USB_DM        11u   /* PA11 */
#define BOARD_PIN_USB_DP        12u   /* PA12 */
/* CAN1 remapped: PB9 TX / PB8 RX, SN65HVD230 3.3 V transceiver */
#ifndef PIGBEAR_CONTACTS
#define PIGBEAR_CONTACTS 0
#endif
#define BOARD_PIN_STOP_N  0u
#define BOARD_PIN_READY_N 1u

#define BOARD_PIN_CAN1_TX       9u    /* PB9 */
#define BOARD_PIN_CAN1_RX       8u    /* PB8 */
/* I2C1: MPU6050 */
#define BOARD_PIN_I2C1_SCL      6u    /* PB6 */
#define BOARD_PIN_I2C1_SDA      7u    /* PB7 */
/* I2C2: SHT30 */
#define BOARD_PIN_I2C2_SCL      10u   /* PB10 */
#define BOARD_PIN_I2C2_SDA      11u   /* PB11 */
/* USART1: ESP32 transparent link / debug console, 115200 8N1 */
#define BOARD_PIN_USART1_TX     9u    /* PA9 */
#define BOARD_PIN_USART1_RX     10u   /* PA10 */
/* USART2: GPS, 9600 8N1 (pin mux + UART init only; no NMEA parser) */
#define BOARD_PIN_USART2_TX     2u    /* PA2 */
#define BOARD_PIN_USART2_RX     3u    /* PA3 */
/* SPI1 + LCD control: SCK PA5, MOSI PA7, CS PA4, DC PB0, RST PB1, BL PB5 */
#define BOARD_PIN_LCD_SCK       5u    /* PA5 */
#define BOARD_PIN_LCD_MOSI      7u    /* PA7 */
#define BOARD_PIN_LCD_CS        4u    /* PA4 */
#define BOARD_PIN_LCD_DC        0u    /* PB0 */
#define BOARD_PIN_LCD_RST       1u    /* PB1 */
#define BOARD_PIN_LCD_BL        5u    /* PB5 */
/* ADC1 inputs */
#define BOARD_PIN_MQ2_ADC       0u    /* PA0, ADC1_IN0 */
#define BOARD_PIN_VBAT_ADC      1u    /* PA1, ADC1_IN1, on-board divider */
/* TIM3 full remap (PC6..PC9): suspension actuator PWM, FL/FR/RL/RR */
#define BOARD_PIN_SUSP_FL       6u    /* PC6, TIM3_CH1 */
#define BOARD_PIN_SUSP_FR       7u    /* PC7, TIM3_CH2 */
#define BOARD_PIN_SUSP_RL       8u    /* PC8, TIM3_CH3 */
#define BOARD_PIN_SUSP_RR       9u    /* PC9, TIM3_CH4 */
/* Keys & status LED */
#define BOARD_PIN_KEY1          12u   /* PB12, active low, internal pull-up */
#define BOARD_PIN_KEY2          13u   /* PB13, active low, internal pull-up */
#define BOARD_PIN_LED_STAT      13u   /* PC13, active low (Blue-Pill style LED) */

/* ---- hardware parameters assumed by the firmware ---------------------------
 * These are firmware assumptions for the board design; change here and rebuild
 * if the schematic differs.  They are NOT measured on real hardware yet.
 */
#define BOARD_ADC_VREF_MV       3300u
#define BOARD_VBAT_DIVIDER      6.0f   /* Rev C: 100k top / 20k bottom -> (100+20)/20 = 6.0 */
#define BOARD_MQ2_DIVIDER       2.5f   /* Rev C: 300k series + 200k to GND: AOUT->ADC = 0.4, ADC->AOUT = 2.5 */
#define BOARD_MQ2_VCC_MV        5000.0f
/* MQ-2 external load = 10k || (300k + 200k) = 9803.92 ohm.  The divider is
 * no longer negligible: using 10k here overstates Rs and ppm. */
#define BOARD_MQ2_RL_OHM        9803.9216f
#define BOARD_MQ2_R0_OHM        10000.0f /* nominal clean-air resistance, NOT calibrated */

/* TIM3 PWM: 72 MHz / (PSC+1) / (ARR+1) = 24 MHz / 1200 = 20 kHz.
 * Signed extension command -1000..+1000 permille maps to CCR 120..1080
 * (10 %..90 % duty, neutral 50 % at CCR 600).  See board.c/hw_pwm_set_suspension. */
#define BOARD_SUSP_PWM_HZ       20000u
#define BOARD_SUSP_PWM_ARR      1199u
#define BOARD_SUSP_PWM_PSC      2u
#define BOARD_SUSP_PWM_NEUTRAL  600
#define BOARD_SUSP_PWM_SPAN     480

/* I2C / UART / CAN configuration */
#define BOARD_I2C1_HZ           100000u
#if defined(PIGBEAR_ADS1015_ENABLE) && PIGBEAR_ADS1015_ENABLE
#define BOARD_I2C2_HZ           400000u
#else
#define BOARD_I2C2_HZ           100000u
#endif
#define BOARD_USART1_BAUD       115200u
#define BOARD_USART2_BAUD       9600u
#define BOARD_CAN1_BITRATE      500000u

typedef struct {
    const char *signal;
    char port;      /* 'A'..'C' */
    uint8_t pin;    /* 0..15 */
    const char *note;
} board_pin_entry_t;

extern const board_pin_entry_t g_board_pinout[];
extern const uint32_t g_board_pinout_count;

/* Pure TIM3 PWM timing parameters derived from the actual TIM3 kernel clock.
 * Host-testable so the nominal 72 MHz and HSE-fallback 8 MHz mappings cannot
 * silently drift apart from hw_pwm_init(). */
typedef struct {
    uint32_t arr;      /* TIM3 auto-reload value (period counts - 1) */
    uint32_t neutral;  /* compare value at 50 % / zero suspension command */
    uint32_t span;     /* compare delta for +/-1000 permille (10 %..90 %) */
    uint32_t psc;      /* TIM3 prescaler register value */
} board_pwm_config_t;

board_pwm_config_t board_pwm_config(uint32_t tim3_clk_hz);

#endif /* PIGBEAR_BOARD_H */
