/*
 * sensors.h — MPU6050 (I2C1), SHT30 (I2C2), MQ-2 (ADC1_IN0), battery divider
 *             (ADC1_IN1): sampling interface plus pure conversion helpers.
 *
 * Pure conversion functions are host-testable. The hardware read functions
 * are register-level implementations that have NOT been exercised on a real
 * board (see docs/firmware.md).
 */
#ifndef PIGBEAR_SENSORS_H
#define PIGBEAR_SENSORS_H

#include <stdbool.h>
#include <stdint.h>

#include "board.h"

#ifdef __cplusplus
extern "C" {
#endif

/* MPU6050 */
#define MPU6050_I2C_ADDR7        0x68u
#define MPU6050_REG_SMPLRT_DIV   0x19u
#define MPU6050_REG_CONFIG       0x1Au
#define MPU6050_REG_GYRO_CONFIG  0x1Bu
#define MPU6050_REG_ACCEL_CONFIG 0x1Cu
#define MPU6050_REG_ACCEL_XOUT_H 0x3Bu
#define MPU6050_REG_PWR_MGMT_1   0x6Bu
#define MPU6050_REG_WHO_AM_I     0x75u
#define MPU6050_ACCEL_LSB_PER_G  8192.0f  /* AFS_SEL=2, +-4 g  */
#define MPU6050_GYRO_LSB_PER_DPS 65.5f    /* FS_SEL=1, +-500 deg/s */

/* SHT30 */
#define SHT30_I2C_ADDR7          0x44u
#define SHT30_CMD_MEASURE_HIGH   0x2400u  /* single shot, high repeatability, no clock stretching */
#define SHT30_CMD_SOFT_RESET     0x30A2u
#define SHT30_MEASURE_WAIT_MS    20u

/* ADS1015 on I2C2 (shared with SHT30): 0x48, AIN0..3 = FL FR RL RR */
#ifndef PIGBEAR_ADS1015_ENABLE
#define PIGBEAR_ADS1015_ENABLE   0
#endif
#ifndef PIGBEAR_ADS1015_1600SPS
#define PIGBEAR_ADS1015_1600SPS  0
#endif
#define SENSORS_ADS1015_I2C_ADDR7 0x48u
#define SENSORS_ADS1015_BUS       1u
#define SENSORS_ADS1015_REG_CONV  0x00u
#define SENSORS_ADS1015_REG_CFG   0x01u
#define SENSORS_ADS1015_VREF_MV   4096.0f
#define SENSORS_ADS1015_LSB_MV    2.0f
#define SENSORS_ADS1015_VMIN_MV   330.0f
#define SENSORS_ADS1015_VMAX_MV   2970.0f
#define SENSORS_ADS1015_HMIN_MM   20.0f
#define SENSORS_ADS1015_HMAX_MM   120.0f
#define SENSORS_ADS1015_CONV_WAIT_MS     1u
#define SENSORS_ADS1015_CONV_TIMEOUT_MS  20u
#define SENSORS_ADS1015_RETRY_DELAY_MS   10u
#define SENSORS_ADS1015_FRAME_MAX_AGE_MS 150u

/* MQ-2 nominal conversion (UNCALIBRATED placeholder curve):
 *   ppm = SENSORS_MQ2_CAL_PPM * (R0 / Rs)^2
 * Rs is derived from the module output voltage and load resistor RL. */
#define SENSORS_MQ2_CAL_PPM      300.0f

typedef struct {
    bool imu_ok;
    /* MPU6050 chip-frame scaled values; mounting convention X fwd, Y left, Z up */
    float ax_g, ay_g, az_g;
    float gyro_raw_x_dps, gyro_raw_y_dps, gyro_raw_z_dps;
    /* control-frame rates (roll + = right side down, pitch + = nose up) */
    float gyro_roll_dps, gyro_pitch_dps, gyro_yaw_dps;

    bool env_ok;                 /* SHT30 read succeeded + CRC valid */
    float temperature_c;
    float humidity_pct;
    float gas_ppm;
    uint16_t battery_mv;
    bool battery_ok;
} sensors_sample_t;

typedef struct {
    uint8_t state;
    uint8_t channel;
    bool valid;
    uint32_t conv_start_ms;
    uint32_t retry_at_ms;
    uint32_t frame_ms;
    float heights_mm[4];
    float next_mm[4];
} sensors_ads1015_t;

/* ---- hardware interface --------------------------------------------------- */
void sensors_init(void);
bool sensors_read_mpu6050(sensors_sample_t *s);
bool sensors_sht30_start(void);            /* trigger a single-shot measurement */
bool sensors_sht30_fetch(sensors_sample_t *s); /* read result >= 20 ms later */
bool sensors_read_gas_battery(sensors_sample_t *s);

void sensors_ads1015_init(sensors_ads1015_t *d);
bool sensors_ads1015_poll(sensors_ads1015_t *d, uint32_t now_ms);
bool sensors_ads1015_get(const sensors_ads1015_t *d, uint32_t now_ms, float heights_mm[4]);

/* ---- pure conversion helpers (no hardware access) ------------------------- */
float sensors_mpu_accel_to_g(int16_t raw);
float sensors_mpu_gyro_to_dps(int16_t raw);

float sensors_sht30_temperature_c(uint16_t raw);
float sensors_sht30_humidity_pct(uint16_t raw);
uint8_t sensors_sht30_crc8(const uint8_t *data, uint32_t len);

uint16_t sensors_adc_raw_to_mv(uint16_t raw, uint16_t vref_mv);
uint16_t sensors_battery_mv_from_adc(uint16_t raw, uint16_t vref_mv, float divider_ratio);
float sensors_mq2_module_mv(uint16_t raw, uint16_t vref_mv, float divider_ratio);
float sensors_mq2_rs_ohm(float module_mv, float vcc_mv, float rl_ohm);
float sensors_mq2_ppm_from_rs(float rs_ohm, float r0_ohm);

uint16_t sensors_ads1015_config_word(uint8_t channel, bool rate_1600sps);
bool sensors_ads1015_decode_height(uint16_t raw, float *height_mm);

#ifdef __cplusplus
}
#endif

#endif /* PIGBEAR_SENSORS_H */
