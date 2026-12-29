/*
 * motor_can.c — builds and transmits the four wheel-speed CAN frames.
 * Frame layout is project-internal and unverified against real motors.
 */
#include "motor_can.h"

#include <string.h>

#include "drivers.h"

static bool s_motor_tx_active = false;

void motor_can_init(void)
{
    hw_can1_init();
    s_motor_tx_active = false;
}

void motor_can_build_wheel_frame(uint8_t wheel_idx, int16_t rpm, bool enable,
                                 motor_can_frame_t *out)
{
    if (out == NULL) {
        return;
    }
    memset(out, 0, sizeof(*out));
    if (wheel_idx >= MOTOR_CAN_WHEEL_COUNT) {
        wheel_idx = 0u;
    }
    out->std_id = (uint16_t)(MOTOR_CAN_ID_BASE + wheel_idx);
    out->dlc = MOTOR_CAN_FRAME_LEN;
    out->data[0] = (uint8_t)((uint16_t)rpm & 0xFFu);
    out->data[1] = (uint8_t)(((uint16_t)rpm >> 8) & 0xFFu);
    out->data[2] = enable ? 1u : 0u;
    out->data[3] = 0u;
    out->data[4] = (uint8_t)(MOTOR_CAN_CURRENT_LIMIT_MA & 0xFFu);
    out->data[5] = (uint8_t)((MOTOR_CAN_CURRENT_LIMIT_MA >> 8) & 0xFFu);
    out->data[6] = 0u;
    out->data[7] = 0u;
}

void motor_can_build_stop_frame(uint8_t wheel_idx, motor_can_frame_t *out)
{
    motor_can_build_wheel_frame(wheel_idx, 0, false, out);
}

bool motor_can_send_frame(const motor_can_frame_t *frame)
{
    if (frame == NULL) {
        return false;
    }
    return hw_can1_send(frame->std_id, frame->data, frame->dlc);
}

bool motor_can_send_wheels(const int16_t rpm[4], bool enable)
{
    const bool active = enable && (rpm != NULL);
    if (!active && s_motor_tx_active) {
        /* Disarm / fault / timeout transition: discard stale motion frames and
         * abort queued mailbox transfers before placing stop frames. */
        (void)hw_can1_cancel_tx();
    }
    s_motor_tx_active = active;

    bool all_ok = true;
    for (uint8_t i = 0; i < MOTOR_CAN_WHEEL_COUNT; ++i) {
        motor_can_frame_t f;
        const int16_t r = active ? rpm[i] : 0;
        motor_can_build_wheel_frame(i, r, active, &f);
        if (!motor_can_send_frame(&f)) {
            all_ok = false;
        }
    }
    hw_can1_tx_service();
    return all_ok;
}
