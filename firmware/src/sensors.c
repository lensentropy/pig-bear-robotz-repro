/*
 * sensors.c — MPU6050 / SHT30 / MQ-2 / VBAT drivers and conversions.
 * Register-level I2C/ADC access through drivers.c; conversions are pure.
 */
#include "sensors.h"

#include <string.h>

#include "drivers.h"

static bool s_mpu_present = false;
static bool s_sht30_started = false;

/* ---- pure conversions ----------------------------------------------------- */
float sensors_mpu_accel_to_g(int16_t raw)
{
    return (float)raw / MPU6050_ACCEL_LSB_PER_G;
}

float sensors_mpu_gyro_to_dps(int16_t raw)
{
    return (float)raw / MPU6050_GYRO_LSB_PER_DPS;
}

uint8_t sensors_sht30_crc8(const uint8_t *data, uint32_t len)
{
    uint8_t crc = 0xFFu;
    if (data == NULL) {
        return crc;
    }
    for (uint32_t i = 0; i < len; ++i) {
        crc ^= data[i];
        for (int bit = 0; bit < 8; ++bit) {
            if (crc & 0x80u) {
                crc = (uint8_t)((uint8_t)(crc << 1) ^ 0x31u);
            } else {
                crc = (uint8_t)(crc << 1);
            }
        }
    }
    return crc;
}

float sensors_sht30_temperature_c(uint16_t raw)
{
    return -45.0f + 175.0f * ((float)raw / 65535.0f);
}

float sensors_sht30_humidity_pct(uint16_t raw)
{
    float rh = 100.0f * ((float)raw / 65535.0f);
    if (rh > 100.0f) {
        rh = 100.0f;
    }
    return rh;
}

uint16_t sensors_adc_raw_to_mv(uint16_t raw, uint16_t vref_mv)
{
    if (raw > 4095u) {
        raw = 4095u;
    }
    const uint32_t num = (uint32_t)raw * (uint32_t)vref_mv + 2047u;
    return (uint16_t)(num / 4095u);
}

uint16_t sensors_battery_mv_from_adc(uint16_t raw, uint16_t vref_mv, float divider_ratio)
{
    if (raw > 4095u) {
        raw = 4095u;
    }
    const float adc_mv = (float)raw * (float)vref_mv / 4095.0f;
    const float mv = adc_mv * divider_ratio + 0.5f;
    if (!(mv > 0.0f)) {
        return 0u;
    }
    if (mv > 65535.0f) {
        return 65535u;
    }
    return (uint16_t)mv;
}

float sensors_mq2_module_mv(uint16_t raw, uint16_t vref_mv, float divider_ratio)
{
    if (raw > 4095u) {
        raw = 4095u;
    }
    return ((float)raw * (float)vref_mv / 4095.0f) * divider_ratio;
}

float sensors_mq2_rs_ohm(float module_mv, float vcc_mv, float rl_ohm)
{
    if (!(module_mv > 0.0f)) {
        return 1.0e9f;
    }
    if (module_mv >= vcc_mv) {
        return 0.0f;
    }
    return rl_ohm * (vcc_mv - module_mv) / module_mv;
}

float sensors_mq2_ppm_from_rs(float rs_ohm, float r0_ohm)
{
    if (!(r0_ohm > 0.0f)) {
        return 0.0f;
    }
    if (!(rs_ohm > 0.0f)) {
        return 1000000.0f;
    }
    const float ratio = r0_ohm / rs_ohm;
    const float ppm = SENSORS_MQ2_CAL_PPM * ratio * ratio;
    if (ppm > 1000000.0f) {
        return 1000000.0f;
    }
    return ppm;
}

/* ---- hardware access ------------------------------------------------------ */
static bool mpu_write_reg(uint8_t reg, uint8_t val)
{
    const uint8_t buf[2] = {reg, val};
    return hw_i2c_write(0u, MPU6050_I2C_ADDR7, buf, 2u);
}

void sensors_init(void)
{
    uint8_t who = 0;
    const uint8_t reg = MPU6050_REG_WHO_AM_I;
    s_mpu_present = false;
    s_sht30_started = false;
    if (!hw_i2c_write_read(0u, MPU6050_I2C_ADDR7, &reg, 1u, &who, 1u) || who != 0x68u) {
        return;
    }
    /* Wake up, clock = PLL with X gyro reference; DLPF ~44 Hz; 200 Hz output;
     * gyro +-500 dps; accel +-4 g. */
    if (!mpu_write_reg(MPU6050_REG_PWR_MGMT_1, 0x01u)) {
        return;
    }
    hw_delay_ms(5u);
    if (!mpu_write_reg(MPU6050_REG_CONFIG, 0x03u) ||
        !mpu_write_reg(MPU6050_REG_SMPLRT_DIV, 0x04u) ||
        !mpu_write_reg(MPU6050_REG_GYRO_CONFIG, 0x08u) ||
        !mpu_write_reg(MPU6050_REG_ACCEL_CONFIG, 0x08u)) {
        return;
    }
    s_mpu_present = true;
}

bool sensors_read_mpu6050(sensors_sample_t *s)
{
    if (s == NULL) {
        return false;
    }
    if (!s_mpu_present) {
        s->imu_ok = false;
        return false;
    }
    uint8_t reg = MPU6050_REG_ACCEL_XOUT_H;
    uint8_t raw[14];
    if (!hw_i2c_write_read(0u, MPU6050_I2C_ADDR7, &reg, 1u, raw, 14u)) {
        s->imu_ok = false;
        return false;
    }
    const int16_t ax = (int16_t)(((uint16_t)raw[0] << 8) | raw[1]);
    const int16_t ay = (int16_t)(((uint16_t)raw[2] << 8) | raw[3]);
    const int16_t az = (int16_t)(((uint16_t)raw[4] << 8) | raw[5]);
    /* raw[6..7] temperature (not used) */
    const int16_t gx = (int16_t)(((uint16_t)raw[8] << 8) | raw[9]);
    const int16_t gy = (int16_t)(((uint16_t)raw[10] << 8) | raw[11]);
    const int16_t gz = (int16_t)(((uint16_t)raw[12] << 8) | raw[13]);

    s->ax_g = sensors_mpu_accel_to_g(ax);
    s->ay_g = sensors_mpu_accel_to_g(ay);
    s->az_g = sensors_mpu_accel_to_g(az);
    s->gyro_raw_x_dps = sensors_mpu_gyro_to_dps(gx);
    s->gyro_raw_y_dps = sensors_mpu_gyro_to_dps(gy);
    s->gyro_raw_z_dps = sensors_mpu_gyro_to_dps(gz);

    /* Mounting convention (documented, must be verified on the real board):
     * chip X = forward, chip Y = left, chip Z = up.
     *   roll  (+ right side down) = +X rate
     *   pitch (+ nose up)        = -Y rate (right-hand +Y is nose-down)
     *   yaw   (+ CCW from above) = +Z rate */
    s->gyro_roll_dps = s->gyro_raw_x_dps;
    s->gyro_pitch_dps = -s->gyro_raw_y_dps;
    s->gyro_yaw_dps = s->gyro_raw_z_dps;
    s->imu_ok = true;
    return true;
}

bool sensors_sht30_start(void)
{
    const uint8_t cmd[2] = {(uint8_t)(SHT30_CMD_MEASURE_HIGH >> 8),
                            (uint8_t)(SHT30_CMD_MEASURE_HIGH & 0xFFu)};
    s_sht30_started = hw_i2c_write(1u, SHT30_I2C_ADDR7, cmd, 2u);
    return s_sht30_started;
}

bool sensors_sht30_fetch(sensors_sample_t *s)
{
    if (s == NULL) {
        return false;
    }
    if (!s_sht30_started) {
        s->env_ok = false;
        return false;
    }
    s_sht30_started = false;
    uint8_t raw[6];
    if (!hw_i2c_read(1u, SHT30_I2C_ADDR7, raw, 6u)) {
        s->env_ok = false;
        return false;
    }
    if (sensors_sht30_crc8(&raw[0], 2u) != raw[2] || sensors_sht30_crc8(&raw[3], 2u) != raw[5]) {
        s->env_ok = false;
        return false;
    }
    const uint16_t t_raw = (uint16_t)(((uint16_t)raw[0] << 8) | raw[1]);
    const uint16_t h_raw = (uint16_t)(((uint16_t)raw[3] << 8) | raw[4]);
    s->temperature_c = sensors_sht30_temperature_c(t_raw);
    s->humidity_pct = sensors_sht30_humidity_pct(h_raw);
    s->env_ok = true;
    return true;
}

bool sensors_read_gas_battery(sensors_sample_t *s)
{
    if (s == NULL) {
        return false;
    }
    uint16_t mq2_raw = 0, vbat_raw = 0;
    if (!hw_adc_read(0u, &mq2_raw) || !hw_adc_read(1u, &vbat_raw)) {
        s->battery_ok = false;
        return false;
    }
    const float module_mv = sensors_mq2_module_mv(mq2_raw, BOARD_ADC_VREF_MV, BOARD_MQ2_DIVIDER);
    const float rs = sensors_mq2_rs_ohm(module_mv, BOARD_MQ2_VCC_MV, BOARD_MQ2_RL_OHM);
    s->gas_ppm = sensors_mq2_ppm_from_rs(rs, BOARD_MQ2_R0_OHM);
    s->battery_mv = sensors_battery_mv_from_adc(vbat_raw, BOARD_ADC_VREF_MV, BOARD_VBAT_DIVIDER);
    s->battery_ok = true;
    return true;
}
