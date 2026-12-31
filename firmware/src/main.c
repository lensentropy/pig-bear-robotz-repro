/*
 * main.c — PIG-BEAR STM32F103VET6 firmware superloop.
 *
 *   200 Hz : sensor sampling, control_tick(), motor CAN TX, suspension PWM,
 *            software + hardware watchdog service, EVENT drain
 *   20 Hz  : TELEMETRY frame on USART1
 *   5 Hz   : HEARTBEAT frame on USART1
 *   RX     : byte-stream parser on USART1; COMMAND -> control_apply_command ->
 *            ACK; control events -> EVENT frames
 */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#include "board.h"
#include "control.h"
#include "drivers.h"
#include "motor_can.h"
#include "protocol.h"
#include "sensors.h"

static pb_parser_t g_parser;
static uint8_t g_tx_seq = 0u;
static ctrl_state_t g_ctrl;

static void send_frame(const uint8_t *buf, size_t len)
{
    if (buf == NULL || len == 0u) {
        return;
    }
    /* TX ring full: drop this frame. Periodic telemetry/heartbeat resynchronise
     * naturally; ACK loss is detected by the host's command timeout. */
    (void)hw_uart1_write(buf, len);
}

static void send_hello(void)
{
    const pb_hello_t h = {
        .protocol_version = PB_PROTOCOL_VERSION,
        .robot_class = PB_ROBOT_CLASS,
        .fw_major = PB_FW_MAJOR,
        .fw_minor = PB_FW_MINOR,
        .fw_patch = PB_FW_PATCH,
        .capabilities = PB_CAPABILITIES,
        .max_payload = PB_MAX_PAYLOAD,
    };
    uint8_t out[PB_MAX_FRAME_LEN];
    const size_t n = pb_encode_hello(g_tx_seq++, &h, out, sizeof(out));
    send_frame(out, n);
}

static void send_ack(uint8_t acked_seq, pb_ack_status_t status, uint8_t detail)
{
    const pb_ack_t a = {.acked_seq = acked_seq, .status = (uint8_t)status, .detail = detail};
    uint8_t out[PB_MAX_FRAME_LEN];
    const size_t n = pb_encode_ack(g_tx_seq++, &a, out, sizeof(out));
    send_frame(out, n);
}

static void send_event(const ctrl_event_t *ev)
{
    const pb_event_t e = {.level = ev->level, .code = ev->code, .value = ev->value};
    uint8_t out[PB_MAX_FRAME_LEN];
    const size_t n = pb_encode_event(g_tx_seq++, &e, out, sizeof(out));
    send_frame(out, n);
}

static void send_telemetry(uint32_t now_ms)
{
    pb_telemetry_t t;
    control_fill_telemetry(&g_ctrl, now_ms, &t);
    uint8_t out[PB_MAX_FRAME_LEN];
    const size_t n = pb_encode_telemetry(g_tx_seq++, &t, out, sizeof(out));
    send_frame(out, n);
}

static void send_heartbeat(uint32_t now_ms)
{
    const pb_heartbeat_t h = {.uptime_ms = now_ms};
    uint8_t out[PB_MAX_FRAME_LEN];
    const size_t n = pb_encode_heartbeat(g_tx_seq++, &h, out, sizeof(out));
    send_frame(out, n);
}

int main(void)
{
    board_init();       /* clocks 72 MHz, GPIO, USART1/2, I2C1/2, ADC1, TIM3 PWM, SPI1, IWDG */
    motor_can_init();   /* CAN1 remap PB8/PB9, 500 kbit/s */
    sensors_init();     /* MPU6050 WHO_AM_I + configuration */
#if PIGBEAR_ADS1015_ENABLE
    sensors_ads1015_t ads1015;
    sensors_ads1015_init(&ads1015);
#endif

    sensors_sample_t s;
    memset(&s, 0, sizeof(s));
    s.temperature_c = 25.0f;
    s.humidity_pct = 50.0f;
    s.battery_mv = 0u;

    static const float no_suspension_feedback[4] = {0.0f, 0.0f, 0.0f, 0.0f};

    uint32_t now = hw_millis();
    control_init(&g_ctrl, now);
#if PIGBEAR_ADS1015_ENABLE
    g_ctrl.height_required = true;
#if PIGBEAR_LEVELING
    control_attitude_loop_set_enabled(&g_ctrl, true);
#endif
#endif
    control_contacts(&g_ctrl, hw_contacts_closed());
    pb_parser_init(&g_parser);
    send_hello();

    uint32_t next_ctrl = now;
    uint32_t next_telem = now + 50u;
    uint32_t next_hb = now;
    uint32_t ctrl_ticks = 0u;
    uint32_t last_led = now;
    bool led_on = false;
    bool host_greeted = false;

    for (;;) {
        hw_watchdog_feed(); /* hardware IWDG ~1 s */
        hw_can1_tx_service(); /* drain any queued CAN frames */
        now = hw_millis();

        /* ---- RX: drain USART1 ring through the streaming parser ---- */
        uint8_t byte;
        while (hw_uart1_rx_pop(&byte)) {
            pb_frame_t frame;
            if (pb_parser_feed_byte(&g_parser, byte, &frame)) {
                if (!host_greeted) {
                    /* First valid frame from the host: repeat HELLO so a host
                     * that attached after boot still learns the firmware id. */
                    host_greeted = true;
                    send_hello();
                }
                if (frame.type == PB_MSG_COMMAND) {
                    pb_command_t cmd;
                    if (pb_decode_command(&frame, &cmd)) {
                        uint8_t detail = PB_ACK_DETAIL_NONE;
                        control_contacts(&g_ctrl, hw_contacts_closed());
                        const pb_ack_status_t st =
                            control_apply_command(&g_ctrl, &cmd, frame.seq, hw_millis(), &detail);
                        send_ack(frame.seq, st, detail);
                    }
                }
                /* Host HEARTBEAT is a keepalive hint only; SPEC section 2 keys
                 * the 500 ms timeout strictly on valid COMMAND frames. */
            }
        }

        /* ---- 200 Hz control tick (bounded catch-up) ---- */
        uint32_t catchup = 0u;
        while ((int32_t)(now - next_ctrl) >= 0 && catchup < 4u) {
            next_ctrl += (uint32_t)CTRL_CONTROL_PERIOD_MS;
            const uint32_t tick_now = hw_millis();

            const bool imu_ok = sensors_read_mpu6050(&s);
            control_set_imu(&g_ctrl, s.ax_g, s.ay_g, s.az_g,
                            s.gyro_roll_dps, s.gyro_pitch_dps, s.gyro_yaw_dps, imu_ok);

            /* SHT30 non-blocking single-shot: start at phase 0, fetch 5 ticks
             * (25 ms) later. No blocking delay inside the 5 ms control slot. */
            const uint32_t phase = ctrl_ticks % 10u;
            if (phase == 0u) {
                (void)sensors_sht30_start();
            } else if (phase == 5u) {
                (void)sensors_sht30_fetch(&s);
            }

            const bool adc_ok = sensors_read_gas_battery(&s);
            control_set_environment(&g_ctrl, s.temperature_c, s.env_ok, s.humidity_pct,
                                    s.gas_ppm, adc_ok, s.battery_mv, adc_ok);
#if PIGBEAR_ADS1015_ENABLE
            float ads_heights[4];
            const bool fb_valid = sensors_ads1015_get(&ads1015, tick_now, ads_heights);
            control_set_suspension_feedback(&g_ctrl,
                                            fb_valid ? ads_heights : no_suspension_feedback,
                                            fb_valid);
#else
            control_set_suspension_feedback(&g_ctrl, no_suspension_feedback, false);
#endif

            control_contacts(&g_ctrl, hw_contacts_closed());
            control_tick(&g_ctrl, tick_now);
            control_watchdog_kick(&g_ctrl, tick_now); /* software watchdog kick */

            /* Outputs: safe state -> rpm 0 + enable 0, PWM neutral 50 %. */
            (void)motor_can_send_wheels(g_ctrl.wheel_rpm_out, g_ctrl.armed);
            hw_pwm_set_suspension(g_ctrl.susp_pwm);

            ctrl_event_t ev;
            while (control_pop_event(&g_ctrl, &ev)) {
                send_event(&ev);
            }
            ctrl_ticks++;
            catchup++;
        }
        now = hw_millis();
        if ((int32_t)(now - next_ctrl) > 100) {
            next_ctrl = now; /* after a long stall, resynchronise without burst */
        }
#if PIGBEAR_ADS1015_ENABLE
        (void)sensors_ads1015_poll(&ads1015, hw_millis());
#endif

        /* ---- 20 Hz TELEMETRY ---- */
        if ((int32_t)(now - next_telem) >= 0) {
            next_telem += 50u;
            if ((int32_t)(now - next_telem) > 100) {
                next_telem = now + 50u;
            }
            send_telemetry(now);
        }

        /* ---- 5 Hz HEARTBEAT ---- */
        if ((int32_t)(now - next_hb) >= 0) {
            next_hb += 200u;
            if ((int32_t)(now - next_hb) > 400) {
                next_hb = now + 200u;
            }
            send_heartbeat(now);
        }

        /* ---- Status LED: solid on any latched fault, else 1 Hz blink ---- */
        if (g_ctrl.fault_flags != 0u) {
            hw_led_set(true);
        } else if ((uint32_t)(now - last_led) >= 500u) {
            last_led = now;
            led_on = !led_on;
            hw_led_set(led_on);
        }
    }
}
