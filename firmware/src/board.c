/*
 * board.c — fixed pin-out table for the PIG-BEAR blue board (STM32F103VET6).
 * The table is exported so host tests can verify the header/pin map against
 * the required allocation; drivers.c implements board_init().
 */
#include "board.h"

/* Helper macro keeps the table compact and readable. */
#define PIN(name, port_, pin_, note_) { (name), (port_), (pin_), (note_) }

const board_pin_entry_t g_board_pinout[] = {
    PIN("SWD_SWDIO",    'A', 13, "SWD data (reset default, untouched)"),
    PIN("SWD_SWCLK",    'A', 14, "SWD clock (reset default, untouched)"),
    PIN("USB_DM",       'A', 11, "USB FS D- (reserved, no USB stack)"),
    PIN("USB_DP",       'A', 12, "USB FS D+ (reserved, no USB stack)"),
    PIN("ESTOP_N",      'E', BOARD_PIN_STOP_N,  "Rev G stop contact"),
    PIN("READY_N",      'E', BOARD_PIN_READY_N, "Rev G drive ready"),
    PIN("CAN1_TX",      'B', 9,  "CAN1 remap TX -> SN65HVD230 (3.3 V)"),
    PIN("CAN1_RX",      'B', 8,  "CAN1 remap RX <- SN65HVD230 (3.3 V)"),
    PIN("I2C1_SCL",     'B', 6,  "MPU6050 clock"),
    PIN("I2C1_SDA",     'B', 7,  "MPU6050 data"),
    PIN("I2C2_SCL",     'B', 10, "SHT30 / ADS1015 clock"),
    PIN("I2C2_SDA",     'B', 11, "SHT30 / ADS1015 data"),
    PIN("USART1_TX",    'A', 9,  "UART1 TX / ESP32 GPIO21, 115200 8N1"),
    PIN("USART1_RX",    'A', 10, "UART1 RX, 115200 8N1"),
    PIN("USART2_TX",    'A', 2,  "GPS TX, 9600 8N1 (init only)"),
    PIN("USART2_RX",    'A', 3,  "GPS RX, 9600 8N1 (init only)"),
    PIN("LCD_SCK",      'A', 5,  "SPI1 SCK"),
    PIN("LCD_MOSI",     'A', 7,  "SPI1 MOSI"),
    PIN("LCD_CS",       'A', 4,  "LCD chip select (GPIO)"),
    PIN("LCD_DC",       'B', 0,  "LCD data/command (GPIO)"),
    PIN("LCD_RST",      'B', 1,  "LCD reset (GPIO)"),
    PIN("LCD_BL",       'B', 5,  "LCD backlight (GPIO)"),
    PIN("MQ2_ADC",      'A', 0,  "ADC1_IN0 gas sensor analog"),
    PIN("VBAT_ADC",     'A', 1,  "ADC1_IN1 battery divider"),
    PIN("SUSP_FL_PWM",  'C', 6,  "TIM3_CH1 full remap, front-left suspension"),
    PIN("SUSP_FR_PWM",  'C', 7,  "TIM3_CH2 full remap, front-right suspension"),
    PIN("SUSP_RL_PWM",  'C', 8,  "TIM3_CH3 full remap, rear-left suspension"),
    PIN("SUSP_RR_PWM",  'C', 9,  "TIM3_CH4 full remap, rear-right suspension"),
    PIN("KEY1",         'B', 12, "user key 1, active low, pull-up"),
    PIN("KEY2",         'B', 13, "user key 2, active low, pull-up"),
    PIN("LED_STAT",     'C', 13, "status LED, active low"),
};

const uint32_t g_board_pinout_count = (uint32_t)(sizeof(g_board_pinout) / sizeof(g_board_pinout[0]));

board_pwm_config_t board_pwm_config(uint32_t tim3_clk_hz)
{
    board_pwm_config_t cfg;
    if (tim3_clk_hz >= 24000000u) {
        /* Nominal 72 MHz: /3 prescaler, 1200 counts -> 20 kHz, 50 % = 600. */
        cfg.arr = BOARD_SUSP_PWM_ARR;
        cfg.neutral = BOARD_SUSP_PWM_NEUTRAL;
        cfg.span = BOARD_SUSP_PWM_SPAN;
        uint32_t psc = tim3_clk_hz / ((cfg.arr + 1u) * BOARD_SUSP_PWM_HZ);
        cfg.psc = (psc > 0u) ? (psc - 1u) : 0u;
    } else if (tim3_clk_hz == 8000000u) {
        /* HSE/PLL fallback: 8 MHz / 400 counts = 20 kHz, 50 % = 200. */
        cfg.arr = 399u;
        cfg.neutral = 200u;
        cfg.span = 160u;
        cfg.psc = 0u;
    } else {
        /* Generic integer clock: keep 20 kHz semantics with 10 %..90 % span. */
        uint32_t divisor = tim3_clk_hz / BOARD_SUSP_PWM_HZ;
        if (divisor < 4u) {
            divisor = 4u;
        }
        cfg.arr = divisor - 1u;
        cfg.neutral = divisor / 2u;
        cfg.span = (divisor * 40u) / 100u;
        cfg.psc = 0u;
    }
    return cfg;
}
