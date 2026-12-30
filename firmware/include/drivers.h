/*
 * drivers.h — internal register-level hardware interface of the STM32F103VET6
 * board support layer. Implemented in drivers.c (target); host tests only
 * compile it, they never call these functions.
 */
#ifndef PIGBEAR_DRIVERS_H
#define PIGBEAR_DRIVERS_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* board.c */
void board_init(void);

/* drivers.c — time base */
void hw_systick_init(void);
uint32_t hw_millis(void);
void hw_delay_ms(uint32_t ms);

/* USART1 (ESP32 / debug), 115200 8N1, interrupt-driven RX ring buffer */
uint32_t hw_uart1_init(void);
bool hw_uart1_write(const uint8_t *data, size_t len);
bool hw_uart1_rx_pop(uint8_t *out);
bool hw_uart1_tx_busy(void);

/* USART2 (GPS), pin/USART init only in v1 */
void hw_uart2_init(void);

/* I2C1 (bus=0, MPU6050) / I2C2 (bus=1, SHT30) */
bool hw_i2c_write(uint8_t bus, uint8_t addr7, const uint8_t *data, uint8_t len);
bool hw_i2c_read(uint8_t bus, uint8_t addr7, uint8_t *data, uint8_t len);
bool hw_i2c_write_read(uint8_t bus, uint8_t addr7, const uint8_t *tx, uint8_t tx_len,
                       uint8_t *rx, uint8_t rx_len);

/* ADC1 single conversions: channel 0 = MQ2 (PA0), channel 1 = VBAT (PA1) */
void hw_adc_init(void);
bool hw_adc_read(uint8_t channel, uint16_t *raw);

/* TIM3 full remap PC6..PC9: signed suspension PWM, neutral 50 % at 20 kHz */
void hw_pwm_init(void);
void hw_pwm_set_suspension(const int32_t pwm_pm[4]);

/* SPI1 + LCD control pins: pins and SPI1 bus initialised, no panel driver */
void hw_lcd_init_pins(void);

/* Keys (active-low) and status LED (active-low, PC13) */
void hw_gpio_misc_init(void);
bool hw_key_pressed(uint8_t key);
bool hw_contacts_closed(void);
void hw_led_set(bool on);

/* CAN1 remapped PB9/PB8, 500 kbit/s, standard-ID transmit through a software
 * queue over hardware mailboxes 0..2 */
void hw_can1_init(void);
bool hw_can1_send(uint16_t std_id, const uint8_t *data, uint8_t dlc);
void hw_can1_tx_service(void);
bool hw_can1_cancel_tx(void);

/* Independent watchdog (~1 s) */
void hw_watchdog_init(void);
void hw_watchdog_feed(void);

#ifdef __cplusplus
}
#endif

#endif /* PIGBEAR_DRIVERS_H */
