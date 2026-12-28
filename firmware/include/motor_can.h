/*
 * motor_can.h — CAN1 wheel-speed command frames (four wheels FL/FR/RL/RR).
 *
 * NOTE: the real motor-controller CAN protocol is not documented anywhere in
 * the repository.  The frame layout below is a PROJECT-INTERNAL definition
 * ("PigBear motor bus v1") and has NOT been validated against real motor
 * drivers or a real CAN bus.  It is isolated here so it can be replaced
 * without touching control logic.
 *
 * Standard (11-bit) data frame, DLC = 8, 500 kbit/s on CAN1 (PB9 TX / PB8 RX):
 *   ID     = 0x200 + wheel index  (0 FL, 1 FR, 2 RL, 3 RR)
 *   byte 0..1  int16 little-endian target wheel speed in rpm (sign = direction)
 *   byte 2     u8 enable (1 = drive enabled, 0 = stop/coast)
 *   byte 3     u8 reserved (0)
 *   byte 4..5  u16 little-endian phase current limit in mA (default 3000)
 *   byte 6..7  u16 reserved (0)
 */
#ifndef PIGBEAR_MOTOR_CAN_H
#define PIGBEAR_MOTOR_CAN_H

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define MOTOR_CAN_WHEEL_COUNT     4u
#define MOTOR_CAN_ID_BASE         0x200u
#define MOTOR_CAN_FRAME_LEN       8u
#define MOTOR_CAN_CURRENT_LIMIT_MA 3000u

typedef struct {
    uint16_t std_id;
    uint8_t dlc;
    uint8_t data[MOTOR_CAN_FRAME_LEN];
} motor_can_frame_t;

void motor_can_init(void);
/* Pure frame builder (host-testable). wheel index 0..3 = FL/FR/RL/RR. */
void motor_can_build_wheel_frame(uint8_t wheel_idx, int16_t rpm, bool enable,
                                 motor_can_frame_t *out);
void motor_can_build_stop_frame(uint8_t wheel_idx, motor_can_frame_t *out);
/* Hardware send through CAN1 (TX mailbox 0). Returns false on timeout/busy. */
bool motor_can_send_frame(const motor_can_frame_t *frame);
/* Send four wheel frames; enable=false sends rpm=0 + enable=0 to all wheels. */
bool motor_can_send_wheels(const int16_t rpm[4], bool enable);

#ifdef __cplusplus
}
#endif

#endif /* PIGBEAR_MOTOR_CAN_H */
