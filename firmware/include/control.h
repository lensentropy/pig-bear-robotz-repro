/*
 * control.h — mode state machine, safety interlocks, differential kinematics,
 *             complementary attitude filter, per-wheel suspension PID and
 *             optional body-attitude outer-loop PID.
 *
 * Pure C (no hardware access, no heap, no libm) so the whole module is
 * host-testable; main.c feeds sensor samples and drains outputs.
 *
 * Coordinate convention (body frame): X forward, Y left, Z up.
 *   pitch > 0 : nose up      (ax > 0 at rest, gyro_pitch > 0)
 *   roll  > 0 : left side high / right side down (ay > 0 at rest, gyro_roll > 0)
 *   yaw_rate  : deg/s about +Z
 */
#ifndef PIGBEAR_CONTROL_H
#define PIGBEAR_CONTROL_H

#include <stdbool.h>
#include <stdint.h>

#include "protocol.h"

#ifdef __cplusplus
extern "C" {
#endif

#define CTRL_CONTROL_HZ             200u
#define CTRL_CONTROL_PERIOD_MS      5u
#define CTRL_COMMAND_TIMEOUT_MS     500u
#define CTRL_WATCHDOG_TIMEOUT_MS    1000u

#define CTRL_LINEAR_LIMIT_MPS       1.5f
#define CTRL_ANGULAR_LIMIT_RPS      2.0f
#define CTRL_SUSP_MIN_MM            20.0f
#define CTRL_SUSP_MAX_MM            120.0f
#define CTRL_PITCH_TARGET_LIMIT_DEG 30.0f
#define CTRL_ROLL_TARGET_LIMIT_DEG  30.0f
#define CTRL_SUSP_HOLD_DEFAULT_MM   70.0f   /* mid-stroke of 20..120 mm travel */
#define CTRL_SUSP_PWM_MAX           1000      /* signed permille, -1000..+1000 */
#define CTRL_SUSP_PWM_NEUTRAL       0

/* Safety thresholds (firmware-side defaults; NOT tuned on real hardware) */
#define CTRL_TILT_LIMIT_DEG         30.0f
#define CTRL_OVERTEMP_LIMIT_C       70.0f
#define CTRL_GAS_LIMIT_PPM          1000.0f
#define CTRL_VBAT_LOW_MV            10000u
#define CTRL_VBAT_LOW_CLEAR_MV      10500u

/* Robot geometry assumptions (configurable; NOT measured) */
#define CTRL_WHEEL_RADIUS_M         0.060f    /* 120 mm wheel diameter */
#define CTRL_TRACK_WIDTH_M          0.320f    /* left/right wheel track, m */
#define CTRL_WHEELBASE_M            0.360f    /* front/rear axle spacing, m */

/* Optional body-attitude outer loop (default OFF, disabled in control_init).
 * Outputs pitch/roll trim in degrees, clamped and converted to per-corner
 * suspension height offsets (mm) using wheelbase/track geometry.
 * Gains are software defaults, NOT tuned on real hardware. */
#define CTRL_ATTITUDE_LOOP_ENABLED_DEFAULT false
#define CTRL_ATTITUDE_KP            1.0f
#define CTRL_ATTITUDE_KI            0.2f
#define CTRL_ATTITUDE_KD            0.02f
#define CTRL_ATTITUDE_TRIM_LIMIT_DEG 15.0f

/* Complementary filter time constant */
#define CTRL_ATTITUDE_TAU_S         0.5f
#define CTRL_ACCEL_NORM_MIN_G       0.75f
#define CTRL_ACCEL_NORM_MAX_G       1.25f

/* Suspension PID default gains (output permille, error mm, time s) */
#define CTRL_SUSP_KP                20.0f
#define CTRL_SUSP_KI                10.0f
#define CTRL_SUSP_KD                0.50f

/* Fault bits — identical to TELEMETRY fault_flags (protocol.h PB_FAULT_*) */
#define CTRL_FAULT_IMU          PB_FAULT_IMU
#define CTRL_FAULT_MOTOR_OC     PB_FAULT_MOTOR_OC
#define CTRL_FAULT_OVER_TEMP    PB_FAULT_OVER_TEMP
#define CTRL_FAULT_GAS          PB_FAULT_GAS
#define CTRL_FAULT_LINK_TIMEOUT PB_FAULT_LINK_TIMEOUT
#define CTRL_FAULT_TILT         PB_FAULT_TILT
#define CTRL_FAULT_WATCHDOG     PB_FAULT_WATCHDOG
#define CTRL_FAULT_SUSPENSION   PB_FAULT_SUSPENSION

/* Faults that veto arming / trip a safe stop while moving.
 * Every bit here is latched until a COMMAND with clear_faults arrives (live
 * sensor conditions then re-latch immediately if still present).
 * SUSPENSION feedback fault only disables the suspension actuator (neutral
 * output); it does not block wheel motion. */
#define CTRL_FAULT_BLOCKING_MASK \
    (CTRL_FAULT_IMU | CTRL_FAULT_MOTOR_OC | CTRL_FAULT_OVER_TEMP | CTRL_FAULT_GAS | \
     CTRL_FAULT_LINK_TIMEOUT | CTRL_FAULT_TILT | CTRL_FAULT_WATCHDOG)

#define CTRL_SUSP_CHANNELS      4u
#define CTRL_EVENT_QUEUE_LEN    8u

typedef enum {
    CTRL_MODE_IDLE   = PB_MODE_IDLE,
    CTRL_MODE_MANUAL = PB_MODE_MANUAL,
    CTRL_MODE_AUTO   = PB_MODE_AUTO,
    CTRL_MODE_ESTOP  = PB_MODE_ESTOP
} ctrl_mode_t;

typedef struct {
    uint8_t level;
    uint16_t code;
    int32_t value;
} ctrl_event_t;

typedef struct {
    float kp;
    float ki;
    float kd;
    float out_min;
    float out_max;
    float integral;
    float prev_meas;
    bool  has_prev;
} ctrl_pid_t;

typedef struct {
    float ax_g;              /* body specific force, g */
    float ay_g;
    float az_g;
    float gyro_roll_dps;     /* body X rate, + = right side down */
    float gyro_pitch_dps;    /* nose-up rate, + = nose up */
    float gyro_yaw_dps;      /* + = CCW seen from above */
    float pitch_deg;
    float roll_deg;
    bool  initialized;
    bool  acc_usable;        /* last accelerometer sample passed norm check */
} ctrl_attitude_t;

typedef struct {
    ctrl_mode_t mode;
    bool armed;
    bool estop_latched;
    bool contact_open;
    bool contact_trip;
    bool has_command;
    bool link_timed_out;
    uint32_t last_cmd_ms;
    uint32_t last_watchdog_kick_ms;
    uint8_t fault_flags;

    /* accepted, limited command targets (engineering units) */
    float linear_cmd_mps;
    float angular_cmd_rps;
    float pitch_target_deg;
    float roll_target_deg;
    float susp_target_mm[CTRL_SUSP_CHANNELS];

    /* outputs */
    int16_t wheel_rpm_out[CTRL_SUSP_CHANNELS];   /* commanded wheel rpm FL/FR/RL/RR */
    int16_t wheel_rpm_meas[CTRL_SUSP_CHANNELS];  /* feedback if available, else copy of out */
    int32_t susp_pwm[CTRL_SUSP_CHANNELS];        /* signed permille -1000..+1000 */

    /* sensor inputs */
    bool imu_valid;
    float imu_ax_g, imu_ay_g, imu_az_g;
    float imu_gyro_roll_dps, imu_gyro_pitch_dps, imu_gyro_yaw_dps;
    ctrl_attitude_t att;

    bool temp_valid, gas_valid, battery_valid, susp_fb_valid;
    bool height_required;
    float temperature_c;
    float humidity_pct;
    float gas_ppm;
    uint16_t battery_mv;
    bool vbat_low_latched;
    float susp_height_mm[CTRL_SUSP_CHANNELS];

    ctrl_pid_t susp_pid[CTRL_SUSP_CHANNELS];
    bool attitude_loop_enabled;                 /* default false */
    ctrl_pid_t pitch_pid;                       /* outer loop, output deg */
    ctrl_pid_t roll_pid;                        /* outer loop, output deg */
    float pitch_trim_deg;                       /* outer loop output, + = nose up */
    float roll_trim_deg;                        /* outer loop output, + = left high */
    float susp_eff_target_mm[CTRL_SUSP_CHANNELS]; /* base + attitude offsets, clamped */

    uint32_t last_tick_ms;
    bool tick_initialized;

    /* pending EVENT frames (drained by main.c) */
    ctrl_event_t events[CTRL_EVENT_QUEUE_LEN];
    uint8_t ev_head, ev_tail, ev_count;

    uint32_t safe_stops;
    uint32_t commands_accepted;
    uint32_t command_timeouts;
    uint32_t watchdog_trips;
} ctrl_state_t;

/* ---- helpers -------------------------------------------------------------- */
float control_clampf(float v, float lo, float hi);

/* ---- attitude ------------------------------------------------------------- */
void control_attitude_init(ctrl_attitude_t *a);
void control_attitude_update(ctrl_attitude_t *a, float ax_g, float ay_g, float az_g,
                             float gyro_roll_dps, float gyro_pitch_dps, float dt_s);

/* ---- PID ------------------------------------------------------------------ */
void control_pid_init(ctrl_pid_t *p, float kp, float ki, float kd, float out_min, float out_max);
void control_pid_reset(ctrl_pid_t *p);
float control_pid_update(ctrl_pid_t *p, float setpoint, float measured, float dt_s);

/* ---- optional body-attitude outer loop ------------------------------------ */
void control_attitude_loop_set_enabled(ctrl_state_t *c, bool enabled);
void control_attitude_loop_reset(ctrl_state_t *c);

/* ---- differential kinematics ---------------------------------------------- */
/* rpm_out[FL,FR,RL,RR] = f(linear_mps, angular_rps, radius_m, track_m), rounded. */
void control_diff_kinematics(float linear_mps, float angular_rps,
                             float wheel_radius_m, float track_width_m,
                             float rpm_out[4]);

/* ---- lifecycle & inputs --------------------------------------------------- */
void control_init(ctrl_state_t *c, uint32_t now_ms);
void control_contacts(ctrl_state_t *c, bool closed);
void control_set_imu(ctrl_state_t *c, float ax_g, float ay_g, float az_g,
                     float gyro_roll_dps, float gyro_pitch_dps, float gyro_yaw_dps,
                     bool valid);
void control_set_environment(ctrl_state_t *c, float temperature_c, bool temp_valid,
                             float humidity_pct, float gas_ppm, bool gas_valid,
                             uint16_t battery_mv, bool battery_valid);
void control_set_suspension_feedback(ctrl_state_t *c, const float heights_mm[4], bool valid);

/* ---- command handling & periodic tick ------------------------------------- */
/* Returns ACK status; *detail receives the ACK detail byte (may be NULL). */
pb_ack_status_t control_apply_command(ctrl_state_t *c, const pb_command_t *cmd,
                                      uint8_t seq, uint32_t now_ms, uint8_t *detail);
void control_tick(ctrl_state_t *c, uint32_t now_ms);
void control_watchdog_kick(ctrl_state_t *c, uint32_t now_ms);
bool control_pop_event(ctrl_state_t *c, ctrl_event_t *out);
void control_fill_telemetry(const ctrl_state_t *c, uint32_t now_ms, pb_telemetry_t *t);

#ifdef __cplusplus
}
#endif

#endif /* PIGBEAR_CONTROL_H */
