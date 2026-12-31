/*
 * control.c — safety state machine, differential kinematics, complementary
 *             attitude filter and suspension PID. Host-testable, no hardware.
 */
#include "control.h"

#include <string.h>

#include "math_utils.h"

#define RAD_TO_DEG 57.2957795131f
#define KIN_RPM_FACTOR (30.0f / 3.14159265359f) /* (v / r) rad/s -> rpm: * 30/pi / r */

/* ---- small numeric helpers ------------------------------------------------ */
float control_clampf(float v, float lo, float hi)
{
    if (v < lo) {
        return lo;
    }
    if (v > hi) {
        return hi;
    }
    return v;
}

static int32_t round_f_to_i32(float v)
{
    if (v >= 0.0f) {
        return (int32_t)(v + 0.5f);
    }
    return (int32_t)(v - 0.5f);
}

static int16_t clamp_to_i16(int32_t v)
{
    if (v > 32767) {
        return 32767;
    }
    if (v < -32768) {
        return -32768;
    }
    return (int16_t)v;
}

static uint16_t clamp_u16_i32(int32_t v)
{
    if (v < 0) {
        return 0u;
    }
    if (v > 65535) {
        return 65535u;
    }
    return (uint16_t)v;
}

/* ---- attitude complementary filter ---------------------------------------- */
void control_attitude_init(ctrl_attitude_t *a)
{
    if (a == NULL) {
        return;
    }
    memset(a, 0, sizeof(*a));
}

void control_attitude_update(ctrl_attitude_t *a, float ax_g, float ay_g, float az_g,
                             float gyro_roll_dps, float gyro_pitch_dps, float dt_s)
{
    if (a == NULL) {
        return;
    }
    if (!(dt_s > 0.0f)) {
        return;
    }
    const float norm = pb_sqrtf(ax_g * ax_g + ay_g * ay_g + az_g * az_g);
    const bool acc_ok = (norm > CTRL_ACCEL_NORM_MIN_G) && (norm < CTRL_ACCEL_NORM_MAX_G);
    a->acc_usable = acc_ok;

    if (acc_ok) {
        /* pitch + = nose up: ax = +g sin(pitch).  roll + = right side down:
         * ay = +g sin(roll). */
        const float pitch_acc = pb_atan2f(ax_g, pb_sqrtf(ay_g * ay_g + az_g * az_g)) * RAD_TO_DEG;
        const float roll_acc = pb_atan2f(ay_g, az_g) * RAD_TO_DEG;
        if (!a->initialized) {
            /* First usable accelerometer sample defines the initial attitude. */
            a->pitch_deg = pitch_acc;
            a->roll_deg = roll_acc;
            a->initialized = true;
        } else {
            const float alpha = CTRL_ATTITUDE_TAU_S / (CTRL_ATTITUDE_TAU_S + dt_s);
            const float pitch_pred = a->pitch_deg + gyro_pitch_dps * dt_s;
            const float roll_pred = a->roll_deg + gyro_roll_dps * dt_s;
            a->pitch_deg = alpha * pitch_pred + (1.0f - alpha) * pitch_acc;
            a->roll_deg = alpha * roll_pred + (1.0f - alpha) * roll_acc;
        }
    } else {
        /* Accelerometer unusable (e.g. |a| far from 1 g): gyro-only dead reckoning. */
        if (!a->initialized) {
            a->pitch_deg = 0.0f;
            a->roll_deg = 0.0f;
            a->initialized = true;
        }
        a->pitch_deg += gyro_pitch_dps * dt_s;
        a->roll_deg += gyro_roll_dps * dt_s;
    }
}

/* ---- PID controller -------------------------------------------------------
 * Position PID with derivative on measurement and conditional-integration
 * anti-windup.  Output is clamped to [out_min, out_max] = +-1000 permille.
 */
void control_pid_init(ctrl_pid_t *p, float kp, float ki, float kd, float out_min, float out_max)
{
    if (p == NULL) {
        return;
    }
    memset(p, 0, sizeof(*p));
    p->kp = kp;
    p->ki = ki;
    p->kd = kd;
    p->out_min = out_min;
    p->out_max = out_max;
}

void control_pid_reset(ctrl_pid_t *p)
{
    if (p == NULL) {
        return;
    }
    p->integral = 0.0f;
    p->prev_meas = 0.0f;
    p->has_prev = false;
}

float control_pid_update(ctrl_pid_t *p, float setpoint, float measured, float dt_s)
{
    if (p == NULL) {
        return 0.0f;
    }
    if (!(dt_s > 0.0f)) {
        dt_s = (float)CTRL_CONTROL_PERIOD_MS / 1000.0f;
    }
    const float error = setpoint - measured;
    const float pterm = p->kp * error;

    float dterm = 0.0f;
    if (p->has_prev) {
        dterm = -p->kd * (measured - p->prev_meas) / dt_s;
        const float dlim = 0.25f * (p->out_max > p->out_min ? p->out_max : -p->out_min);
        dterm = control_clampf(dterm, -dlim, dlim);
    }

    /* Candidate integral step; only commit when it does not push a saturated
     * output further into saturation (conditional integration). */
    const float i_try = control_clampf(p->integral + p->ki * error * dt_s, p->out_min, p->out_max);
    const float cand_unsat = pterm + i_try + dterm;
    const float cand_old = pterm + p->integral + dterm;
    if (cand_unsat > p->out_max) {
        if (cand_old > p->out_max) {
            if (error < 0.0f) {
                p->integral = i_try;
            }
        } else {
            p->integral = i_try;
        }
    } else if (cand_unsat < p->out_min) {
        if (cand_old < p->out_min) {
            if (error > 0.0f) {
                p->integral = i_try;
            }
        } else {
            p->integral = i_try;
        }
    } else {
        p->integral = i_try;
    }

    const float out = control_clampf(pterm + p->integral + dterm, p->out_min, p->out_max);
    p->prev_meas = measured;
    p->has_prev = true;
    return out;
}

/* ---- optional body-attitude outer loop ------------------------------------ */
void control_attitude_loop_reset(ctrl_state_t *c)
{
    if (c == NULL) {
        return;
    }
    control_pid_reset(&c->pitch_pid);
    control_pid_reset(&c->roll_pid);
    c->pitch_trim_deg = 0.0f;
    c->roll_trim_deg = 0.0f;
}

void control_attitude_loop_set_enabled(ctrl_state_t *c, bool enabled)
{
    if (c == NULL) {
        return;
    }
    if (c->attitude_loop_enabled != enabled) {
        c->attitude_loop_enabled = enabled;
        control_attitude_loop_reset(c);
    }
}

/* ---- differential drive kinematics ---------------------------------------- */
void control_diff_kinematics(float linear_mps, float angular_rps,
                             float wheel_radius_m, float track_width_m,
                             float rpm_out[4])
{
    if (rpm_out == NULL) {
        return;
    }
    if (!(wheel_radius_m > 0.0f)) {
        wheel_radius_m = CTRL_WHEEL_RADIUS_M;
    }
    const float half_track = 0.5f * track_width_m;
    /* FL, RL on the left side; FR, RR on the right side. */
    const float v_left = linear_mps - angular_rps * half_track;
    const float v_right = linear_mps + angular_rps * half_track;
    const float k = KIN_RPM_FACTOR / wheel_radius_m;
    rpm_out[0] = v_left * k;   /* FL */
    rpm_out[1] = v_right * k;  /* FR */
    rpm_out[2] = v_left * k;   /* RL */
    rpm_out[3] = v_right * k;  /* RR */
}

/* ---- internal helpers ----------------------------------------------------- */
static void push_event(ctrl_state_t *c, uint8_t level, uint16_t code, int32_t value)
{
    if (c->ev_count >= CTRL_EVENT_QUEUE_LEN) {
        return; /* queue full: drop newest event; telemetry fault bits remain authoritative */
    }
    ctrl_event_t *e = &c->events[c->ev_tail];
    e->level = level;
    e->code = code;
    e->value = value;
    c->ev_tail = (uint8_t)((c->ev_tail + 1u) % CTRL_EVENT_QUEUE_LEN);
    c->ev_count++;
}

bool control_pop_event(ctrl_state_t *c, ctrl_event_t *out)
{
    if (c == NULL || out == NULL || c->ev_count == 0u) {
        return false;
    }
    *out = c->events[c->ev_head];
    c->ev_head = (uint8_t)((c->ev_head + 1u) % CTRL_EVENT_QUEUE_LEN);
    c->ev_count--;
    return true;
}

static void reset_outputs(ctrl_state_t *c)
{
    for (unsigned i = 0; i < CTRL_SUSP_CHANNELS; ++i) {
        c->wheel_rpm_out[i] = 0;
        c->wheel_rpm_meas[i] = 0;
        c->susp_pwm[i] = CTRL_SUSP_PWM_NEUTRAL;
        control_pid_reset(&c->susp_pid[i]);
        c->susp_eff_target_mm[i] = 0.0f;
    }
    control_attitude_loop_reset(c);
}

static void clear_motion_targets(ctrl_state_t *c)
{
    c->linear_cmd_mps = 0.0f;
    c->angular_cmd_rps = 0.0f;
    c->pitch_target_deg = 0.0f;
    c->roll_target_deg = 0.0f;
    for (unsigned i = 0; i < CTRL_SUSP_CHANNELS; ++i) {
        c->susp_target_mm[i] = 0.0f;
    }
    reset_outputs(c);
}

static void enter_safe_stop(ctrl_state_t *c, ctrl_mode_t mode)
{
    const bool was_active = c->armed || c->mode == CTRL_MODE_MANUAL || c->mode == CTRL_MODE_AUTO;
    c->mode = mode;
    c->armed = false;
    clear_motion_targets(c);
    if (was_active) {
        c->safe_stops++;
    }
}

/* Latch fault bits from the current sensor snapshot; emit EVENT on first
 * occurrence; trip a safe stop if a blocking fault appears while not IDLE. */
static uint8_t blocking_faults(const ctrl_state_t *c)
{
    uint8_t mask = CTRL_FAULT_BLOCKING_MASK;
    if (c->height_required) {
        mask |= CTRL_FAULT_SUSPENSION;
    }
    return c->fault_flags & mask;
}

static void safety_evaluate(ctrl_state_t *c)
{
    if (!c->imu_valid) {
        if (!(c->fault_flags & CTRL_FAULT_IMU)) {
            c->fault_flags |= CTRL_FAULT_IMU;
        }
    }
    if (c->temp_valid && c->temperature_c > CTRL_OVERTEMP_LIMIT_C) {
        if (!(c->fault_flags & CTRL_FAULT_OVER_TEMP)) {
            c->fault_flags |= CTRL_FAULT_OVER_TEMP;
            push_event(c, PB_EVT_LEVEL_ERROR, PB_EVT_OVER_TEMP,
                       round_f_to_i32(c->temperature_c * 100.0f));
        }
    }
    if (c->gas_valid && c->gas_ppm > CTRL_GAS_LIMIT_PPM) {
        if (!(c->fault_flags & CTRL_FAULT_GAS)) {
            c->fault_flags |= CTRL_FAULT_GAS;
            push_event(c, PB_EVT_LEVEL_ERROR, PB_EVT_GAS,
                       round_f_to_i32(c->gas_ppm * 10.0f));
        }
    }
    if (c->att.initialized) {
        const float ap = pb_fabsf(c->att.pitch_deg);
        const float ar = pb_fabsf(c->att.roll_deg);
        const float max_tilt = (ap > ar) ? ap : ar;
        if (max_tilt > CTRL_TILT_LIMIT_DEG) {
            if (!(c->fault_flags & CTRL_FAULT_TILT)) {
                c->fault_flags |= CTRL_FAULT_TILT;
                push_event(c, PB_EVT_LEVEL_ERROR, PB_EVT_TILT,
                           round_f_to_i32(max_tilt * 100.0f));
            }
        }
    }
    if (c->battery_valid) {
        if (c->battery_mv < CTRL_VBAT_LOW_MV) {
            if (!c->vbat_low_latched) {
                c->vbat_low_latched = true;
                push_event(c, PB_EVT_LEVEL_WARNING, PB_EVT_BATTERY_LOW, (int32_t)c->battery_mv);
            }
        } else if (c->battery_mv >= CTRL_VBAT_LOW_CLEAR_MV) {
            c->vbat_low_latched = false;
        }
    }
    if (!c->susp_fb_valid) {
        if (!(c->fault_flags & CTRL_FAULT_SUSPENSION)) {
            c->fault_flags |= CTRL_FAULT_SUSPENSION;
        }
    }
    if (blocking_faults(c) != 0u &&
        c->mode != CTRL_MODE_ESTOP &&
        (c->mode == CTRL_MODE_MANUAL || c->mode == CTRL_MODE_AUTO)) {
        enter_safe_stop(c, CTRL_MODE_IDLE);
    }
}

/* ---- lifecycle & inputs --------------------------------------------------- */
void control_init(ctrl_state_t *c, uint32_t now_ms)
{
    if (c == NULL) {
        return;
    }
    memset(c, 0, sizeof(*c));
    c->mode = CTRL_MODE_IDLE;
    c->armed = false;
    c->estop_latched = false;
    c->has_command = false;
    c->link_timed_out = false;
    c->last_cmd_ms = now_ms;
    c->last_watchdog_kick_ms = now_ms;
    c->last_tick_ms = now_ms;
    c->tick_initialized = false;
    c->imu_valid = false;
    c->temp_valid = false;
    c->gas_valid = false;
    c->battery_valid = false;
    c->susp_fb_valid = false;
    c->height_required = false;
    control_attitude_init(&c->att);
    for (unsigned i = 0; i < CTRL_SUSP_CHANNELS; ++i) {
        c->susp_height_mm[i] = 0.0f;
        c->susp_pwm[i] = CTRL_SUSP_PWM_NEUTRAL;
        c->susp_eff_target_mm[i] = 0.0f;
        control_pid_init(&c->susp_pid[i], CTRL_SUSP_KP, CTRL_SUSP_KI, CTRL_SUSP_KD,
                         -(float)CTRL_SUSP_PWM_MAX, (float)CTRL_SUSP_PWM_MAX);
    }
    c->attitude_loop_enabled = CTRL_ATTITUDE_LOOP_ENABLED_DEFAULT;
    control_pid_init(&c->pitch_pid, CTRL_ATTITUDE_KP, CTRL_ATTITUDE_KI, CTRL_ATTITUDE_KD,
                     -CTRL_ATTITUDE_TRIM_LIMIT_DEG, CTRL_ATTITUDE_TRIM_LIMIT_DEG);
    control_pid_init(&c->roll_pid, CTRL_ATTITUDE_KP, CTRL_ATTITUDE_KI, CTRL_ATTITUDE_KD,
                     -CTRL_ATTITUDE_TRIM_LIMIT_DEG, CTRL_ATTITUDE_TRIM_LIMIT_DEG);
    control_attitude_loop_reset(c);
}

void control_set_imu(ctrl_state_t *c, float ax_g, float ay_g, float az_g,
                     float gyro_roll_dps, float gyro_pitch_dps, float gyro_yaw_dps,
                     bool valid)
{
    if (c == NULL) {
        return;
    }
    c->imu_valid = valid;
    c->imu_ax_g = ax_g;
    c->imu_ay_g = ay_g;
    c->imu_az_g = az_g;
    c->imu_gyro_roll_dps = gyro_roll_dps;
    c->imu_gyro_pitch_dps = gyro_pitch_dps;
    c->imu_gyro_yaw_dps = gyro_yaw_dps;
}

void control_set_environment(ctrl_state_t *c, float temperature_c, bool temp_valid,
                             float humidity_pct, float gas_ppm, bool gas_valid,
                             uint16_t battery_mv, bool battery_valid)
{
    if (c == NULL) {
        return;
    }
    c->temperature_c = temperature_c;
    c->temp_valid = temp_valid;
    c->humidity_pct = humidity_pct;
    c->gas_ppm = gas_ppm;
    c->gas_valid = gas_valid;
    c->battery_mv = battery_mv;
    c->battery_valid = battery_valid;
}

void control_set_suspension_feedback(ctrl_state_t *c, const float heights_mm[4], bool valid)
{
    if (c == NULL) {
        return;
    }
    c->susp_fb_valid = valid;
    if (heights_mm != NULL) {
        for (unsigned i = 0; i < CTRL_SUSP_CHANNELS; ++i) {
            c->susp_height_mm[i] = heights_mm[i];
        }
    }
}

/* ---- command handling ----------------------------------------------------- */
static bool command_has_motion(const pb_command_t *cmd)
{
    if (cmd->linear_mmps != 0 || cmd->angular_mrps != 0 ||
        cmd->pitch_cdeg != 0 || cmd->roll_cdeg != 0) {
        return true;
    }
    for (unsigned i = 0; i < CTRL_SUSP_CHANNELS; ++i) {
        if (cmd->suspension_dmm[i] != 0u) {
            return true;
        }
    }
    return false;
}

void control_contacts(ctrl_state_t *c, bool closed)
{
    c->contact_open = !closed;
    if (!closed) {
        if (!c->contact_trip) {
            push_event(c, PB_EVT_LEVEL_ERROR, PB_EVT_ESTOP, 1);
        }
        c->contact_trip = true;
        c->estop_latched = true;
        enter_safe_stop(c, CTRL_MODE_ESTOP);
    }
}

pb_ack_status_t control_apply_command(ctrl_state_t *c, const pb_command_t *cmd,
                                      uint8_t seq, uint32_t now_ms, uint8_t *detail)
{
    (void)seq;
    if (detail != NULL) {
        *detail = PB_ACK_DETAIL_NONE;
    }
    if (c == NULL || cmd == NULL) {
        return PB_ACK_INVALID;
    }

    if (cmd->mode_target > (uint8_t)PB_MODE_ESTOP) {
        if (detail != NULL) {
            *detail = PB_ACK_DETAIL_BAD_MODE;
        }
        return PB_ACK_INVALID;
    }

    c->last_cmd_ms = now_ms;
    c->has_command = true;
    c->link_timed_out = false;

    /* ESTOP has the highest priority: always latch, disarm and stop. */
    if (cmd->mode_target == (uint8_t)PB_MODE_ESTOP) {
        const bool newly_latched = !c->estop_latched;
        c->estop_latched = true;
        enter_safe_stop(c, CTRL_MODE_ESTOP);
        if (newly_latched) {
            push_event(c, PB_EVT_LEVEL_ERROR, PB_EVT_ESTOP, 0);
        }
        return PB_ACK_OK;
    }

    /* clear_faults: recoverable latched faults are cleared here; live sensor
     * conditions are immediately re-evaluated below and re-latch if present. */
    if (cmd->command_flags & PB_CMD_FLAG_CLEAR_FAULTS) {
        c->fault_flags &= (uint8_t)~(CTRL_FAULT_LINK_TIMEOUT | CTRL_FAULT_TILT |
                                     CTRL_FAULT_WATCHDOG | CTRL_FAULT_MOTOR_OC |
                                     CTRL_FAULT_SUSPENSION | CTRL_FAULT_OVER_TEMP |
                                     CTRL_FAULT_GAS | CTRL_FAULT_IMU);
        safety_evaluate(c);
    }

    /* Leaving ESTOP requires an explicit clear_estop flag on a non-ESTOP command. */
    if (cmd->command_flags & PB_CMD_FLAG_CLEAR_ESTOP) {
        if (c->contact_open || (c->contact_trip && ((cmd->command_flags & PB_CMD_FLAG_ARM) ||
                                                    cmd->mode_target != PB_MODE_IDLE))) {
            return PB_ACK_ESTOP_ACTIVE;
        }
        c->contact_trip = false;
        c->estop_latched = false;
    }
    if (c->estop_latched) {
        enter_safe_stop(c, CTRL_MODE_ESTOP);
        return PB_ACK_ESTOP_ACTIVE;
    }

    const bool arm_req = (cmd->command_flags & PB_CMD_FLAG_ARM) != 0u;
    const bool has_motion = command_has_motion(cmd);

    if (cmd->mode_target == (uint8_t)PB_MODE_IDLE) {
        /* IDLE always stops and disarms; motion fields are ignored. */
        enter_safe_stop(c, CTRL_MODE_IDLE);
        return PB_ACK_OK;
    }

    /* MANUAL / AUTO */
    if (!arm_req) {
        c->armed = false;
        c->mode = (ctrl_mode_t)cmd->mode_target;
        clear_motion_targets(c);
        if (has_motion) {
            if (detail != NULL) {
                *detail = PB_ACK_DETAIL_MOTION_UNARMED;
            }
            return PB_ACK_INVALID;
        }
        return PB_ACK_OK;
    }

    /* Arm requested: re-check live sensor conditions and latched faults. */
    safety_evaluate(c);
    const uint8_t blocking = (uint8_t)blocking_faults(c);
    if (blocking != 0u) {
        enter_safe_stop(c, CTRL_MODE_IDLE);
        if (detail != NULL) {
            *detail = blocking;
        }
        return PB_ACK_FAULT;
    }

    c->armed = true;
    c->mode = (ctrl_mode_t)cmd->mode_target;
    c->linear_cmd_mps = control_clampf((float)cmd->linear_mmps / 1000.0f,
                                       -CTRL_LINEAR_LIMIT_MPS, CTRL_LINEAR_LIMIT_MPS);
    c->angular_cmd_rps = control_clampf((float)cmd->angular_mrps / 1000.0f,
                                        -CTRL_ANGULAR_LIMIT_RPS, CTRL_ANGULAR_LIMIT_RPS);
    c->pitch_target_deg = control_clampf((float)cmd->pitch_cdeg / 100.0f,
                                         -CTRL_PITCH_TARGET_LIMIT_DEG, CTRL_PITCH_TARGET_LIMIT_DEG);
    c->roll_target_deg = control_clampf((float)cmd->roll_cdeg / 100.0f,
                                        -CTRL_ROLL_TARGET_LIMIT_DEG, CTRL_ROLL_TARGET_LIMIT_DEG);
    for (unsigned i = 0; i < CTRL_SUSP_CHANNELS; ++i) {
        const uint16_t raw = cmd->suspension_dmm[i];
        if (raw == 0u) {
            /* 0 = no explicit height target: hold the present height (limited). */
            float h = c->susp_height_mm[i];
            if (!(h >= CTRL_SUSP_MIN_MM && h <= CTRL_SUSP_MAX_MM)) {
                h = CTRL_SUSP_HOLD_DEFAULT_MM;
            }
            c->susp_target_mm[i] = h;
        } else {
            c->susp_target_mm[i] = control_clampf((float)raw / 10.0f,
                                                  CTRL_SUSP_MIN_MM, CTRL_SUSP_MAX_MM);
        }
    }
    c->commands_accepted++;
    return PB_ACK_OK;
}

/* ---- 200 Hz control tick -------------------------------------------------- */
void control_tick(ctrl_state_t *c, uint32_t now_ms)
{
    if (c == NULL) {
        return;
    }

    float dt;
    if (!c->tick_initialized) {
        dt = (float)CTRL_CONTROL_PERIOD_MS / 1000.0f;
        c->tick_initialized = true;
    } else {
        const uint32_t delta_ms = now_ms - c->last_tick_ms;
        dt = (float)delta_ms / 1000.0f;
        if (delta_ms == 0u || delta_ms > 100u) {
            dt = (float)CTRL_CONTROL_PERIOD_MS / 1000.0f;
        }
    }
    c->last_tick_ms = now_ms;

    /* ---- software watchdog on control-tick cadence ---- */
    if ((uint32_t)(now_ms - c->last_watchdog_kick_ms) > (uint32_t)CTRL_WATCHDOG_TIMEOUT_MS) {
        /* Rebase so a single stall produces one latched trip; resuming kicks
         * restores ticking, but the fault must be cleared explicitly. */
        c->last_watchdog_kick_ms = now_ms;
        c->watchdog_trips++;
        if (!(c->fault_flags & CTRL_FAULT_WATCHDOG)) {
            c->fault_flags |= CTRL_FAULT_WATCHDOG;
        }
        enter_safe_stop(c, c->estop_latched ? CTRL_MODE_ESTOP : CTRL_MODE_IDLE);
    }

    /* ---- command link timeout (500 ms without a valid COMMAND) ---- */
    if (c->has_command && !c->link_timed_out &&
        (uint32_t)(now_ms - c->last_cmd_ms) > (uint32_t)CTRL_COMMAND_TIMEOUT_MS) {
        c->link_timed_out = true;
        c->command_timeouts++;
        if (!(c->fault_flags & CTRL_FAULT_LINK_TIMEOUT)) {
            c->fault_flags |= CTRL_FAULT_LINK_TIMEOUT;
            push_event(c, PB_EVT_LEVEL_WARNING, PB_EVT_LINK_TIMEOUT,
                       (int32_t)(uint32_t)(now_ms - c->last_cmd_ms));
        }
        enter_safe_stop(c, c->estop_latched ? CTRL_MODE_ESTOP : CTRL_MODE_IDLE);
    }

    /* ---- attitude update from latest IMU snapshot ---- */
    if (c->imu_valid) {
        control_attitude_update(&c->att, c->imu_ax_g, c->imu_ay_g, c->imu_az_g,
                                c->imu_gyro_roll_dps, c->imu_gyro_pitch_dps, dt);
    }

    /* ---- latch faults / trip stops on live sensor conditions ---- */
    safety_evaluate(c);

    /* ---- ESTOP dominates everything else ---- */
    if (c->estop_latched) {
        c->mode = CTRL_MODE_ESTOP;
        c->armed = false;
        reset_outputs(c);
        return;
    }

    /* ---- output stage ---- */
    if (c->armed && (c->mode == CTRL_MODE_MANUAL || c->mode == CTRL_MODE_AUTO) &&
        blocking_faults(c) == 0u) {
        float rpm[4];
        control_diff_kinematics(c->linear_cmd_mps, c->angular_cmd_rps,
                                CTRL_WHEEL_RADIUS_M, CTRL_TRACK_WIDTH_M, rpm);
        for (unsigned i = 0; i < CTRL_SUSP_CHANNELS; ++i) {
            const int16_t r = clamp_to_i16(round_f_to_i32(rpm[i]));
            c->wheel_rpm_out[i] = r;
            /* No wheel encoders / CAN feedback in v1: telemetry reports the
             * commanded rpm as an open-loop estimate (see docs/firmware.md). */
            c->wheel_rpm_meas[i] = r;
        }
        if (c->susp_fb_valid && (c->fault_flags & CTRL_FAULT_SUSPENSION) == 0u) {
            if (c->attitude_loop_enabled && c->imu_valid && c->att.initialized) {
                const float ip = c->pitch_pid.integral;
                const float ir = c->roll_pid.integral;
                c->pitch_trim_deg = control_pid_update(&c->pitch_pid, c->pitch_target_deg,
                                                       c->att.pitch_deg, dt);
                c->roll_trim_deg = control_pid_update(&c->roll_pid, c->roll_target_deg,
                                                      c->att.roll_deg, dt);
                const float pr = c->pitch_trim_deg * 0.01745329252f;
                const float rr = c->roll_trim_deg * 0.01745329252f;
                /* Fifth-order tan approximation over +/-15 degrees. */
                const float p_tan = pr * (1.0f + pr * pr * (1.0f / 3.0f + pr * pr * (2.0f / 15.0f)));
                const float r_tan = rr * (1.0f + rr * rr * (1.0f / 3.0f + rr * rr * (2.0f / 15.0f)));
                const float a = 500.0f * CTRL_WHEELBASE_M;
                const float b = 500.0f * CTRL_TRACK_WIDTH_M;
                float p_off = a * p_tan;
                float r_off = b * r_tan;
                const float mid = (CTRL_SUSP_MAX_MM + CTRL_SUSP_MIN_MM) * 0.5f;
                const float limit = CTRL_SUSP_MAX_MM - mid;
                const float excess = pb_fabsf(p_off) + pb_fabsf(r_off) - limit;
                if (excess > 0.0f) {
                    const float cut = excess / (a + b);
                    float p = control_clampf(pb_fabsf(p_off) - a * cut, 0.0f, limit);
                    float r = control_clampf(pb_fabsf(r_off) - b * cut, 0.0f, limit);
                    p_off = p_off < 0.0f ? -p : p;
                    r_off = r_off < 0.0f ? -r : r;
                    if ((c->pitch_target_deg - c->att.pitch_deg) * p_tan > 0.0f)
                        c->pitch_pid.integral = ip;
                    if ((c->roll_target_deg - c->att.roll_deg) * r_tan > 0.0f)
                        c->roll_pid.integral = ir;
                }
                const float off[CTRL_SUSP_CHANNELS] = {
                    +p_off + r_off, /* FL */
                    +p_off - r_off, /* FR */
                    -p_off + r_off, /* RL */
                    -p_off - r_off, /* RR */
                };
                for (unsigned i = 0; i < CTRL_SUSP_CHANNELS; ++i) {
                    c->susp_eff_target_mm[i] = control_clampf(
                        c->susp_target_mm[i] + off[i], CTRL_SUSP_MIN_MM, CTRL_SUSP_MAX_MM);
                }
            } else {
                /* Disabled or outer-loop feedback unavailable: reset outer
                 * state and fall back to the unmodified corner targets. */
                control_attitude_loop_reset(c);
                for (unsigned i = 0; i < CTRL_SUSP_CHANNELS; ++i) {
                    c->susp_eff_target_mm[i] = c->susp_target_mm[i];
                }
            }
            for (unsigned i = 0; i < CTRL_SUSP_CHANNELS; ++i) {
                const float u = control_pid_update(&c->susp_pid[i], c->susp_eff_target_mm[i],
                                                   c->susp_height_mm[i], dt);
                c->susp_pwm[i] = round_f_to_i32(control_clampf(u, -(float)CTRL_SUSP_PWM_MAX,
                                                               (float)CTRL_SUSP_PWM_MAX));
            }
        } else {
            /* No usable suspension feedback (invalid or latched fault): fail-safe neutral PWM. */
            for (unsigned i = 0; i < CTRL_SUSP_CHANNELS; ++i) {
                c->susp_pwm[i] = CTRL_SUSP_PWM_NEUTRAL;
                control_pid_reset(&c->susp_pid[i]);
                c->susp_eff_target_mm[i] = 0.0f;
            }
            control_attitude_loop_reset(c);
        }
    } else {
        reset_outputs(c);
    }
}

void control_watchdog_kick(ctrl_state_t *c, uint32_t now_ms)
{
    if (c != NULL) {
        c->last_watchdog_kick_ms = now_ms;
    }
}

/* ---- telemetry conversion ------------------------------------------------- */
void control_fill_telemetry(const ctrl_state_t *c, uint32_t now_ms, pb_telemetry_t *t)
{
    if (c == NULL || t == NULL) {
        return;
    }
    memset(t, 0, sizeof(*t));
    t->timestamp_ms = now_ms;
    t->pitch_cdeg = clamp_to_i16(round_f_to_i32(c->att.pitch_deg * 100.0f));
    t->roll_cdeg = clamp_to_i16(round_f_to_i32(c->att.roll_deg * 100.0f));
    t->yaw_rate_dcdeg = clamp_to_i16(round_f_to_i32(c->imu_gyro_yaw_dps * 10.0f));
    for (unsigned i = 0; i < CTRL_SUSP_CHANNELS; ++i) {
        t->suspension_dmm[i] = clamp_u16_i32(round_f_to_i32(c->susp_height_mm[i] * 10.0f));
        t->wheel_rpm[i] = c->wheel_rpm_meas[i];
    }
    t->battery_mv = c->battery_mv;
    t->temperature_cdeg = clamp_to_i16(round_f_to_i32(c->temperature_c * 100.0f));
    t->humidity_cpct = clamp_u16_i32(round_f_to_i32(c->humidity_pct * 100.0f));
    t->gas_dppm = clamp_u16_i32(round_f_to_i32(c->gas_ppm * 10.0f));
    t->mode = (uint8_t)c->mode;
    t->fault_flags = c->fault_flags;
    t->link_rssi_dbm = 0; /* not measured in v1 */
    t->reserved = 0;
}
