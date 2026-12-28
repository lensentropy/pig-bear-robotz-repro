/*
 * protocol.h — PigBear Link Protocol v1 (see protocol/SPEC.md).
 *
 * Frame (little-endian):
 *   AA 55 | VERSION(0x01) | TYPE | SEQ | LEN | PAYLOAD[LEN] | CRC16(lo,hi)
 * CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF, no reflection, xorout 0)
 * covers VERSION..PAYLOAD (4 + LEN bytes) and is transmitted little-endian.
 */
#ifndef PIGBEAR_PROTOCOL_H
#define PIGBEAR_PROTOCOL_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PB_PREAMBLE0        0xAAu
#define PB_PREAMBLE1        0x55u
#define PB_VERSION          0x01u
#define PB_MAX_PAYLOAD      128u
#define PB_HEADER_LEN       6u
#define PB_CRC_LEN          2u
#define PB_MAX_FRAME_LEN    (PB_HEADER_LEN + PB_MAX_PAYLOAD + PB_CRC_LEN)

/* HELLO identity */
#define PB_PROTOCOL_VERSION 1u
#define PB_ROBOT_CLASS      1u      /* four-wheel differential + active suspension */
/* Version aligned with protocol/test_vectors.json canonical HELLO (fw 0.3.0). */
#define PB_FW_MAJOR         0u
#define PB_FW_MINOR         3u
#define PB_FW_PATCH         0u

/* HELLO capabilities */
#define PB_CAP_CAN_MOTOR    (1u << 0)
#define PB_CAP_IMU          (1u << 1)
#define PB_CAP_ENV_SENSOR   (1u << 2)
#define PB_CAP_SUSP_PWM     (1u << 3)
#define PB_CAP_WIFI_ESP32   (1u << 4)
#define PB_CAPABILITIES     (PB_CAP_CAN_MOTOR | PB_CAP_IMU | PB_CAP_ENV_SENSOR | \
                             PB_CAP_SUSP_PWM | PB_CAP_WIFI_ESP32)

typedef enum {
    PB_MSG_HELLO     = 0x01,
    PB_MSG_TELEMETRY = 0x02,
    PB_MSG_HEARTBEAT = 0x03,
    PB_MSG_COMMAND   = 0x04,
    PB_MSG_ACK       = 0x05,
    PB_MSG_EVENT     = 0x06
} pb_msg_type_t;

/* COMMAND mode_target / TELEMETRY mode */
typedef enum {
    PB_MODE_IDLE   = 0,
    PB_MODE_MANUAL = 1,
    PB_MODE_AUTO   = 2,
    PB_MODE_ESTOP  = 3
} pb_mode_t;

/* COMMAND command_flags */
#define PB_CMD_FLAG_ARM         0x01u
#define PB_CMD_FLAG_CLEAR_FAULTS 0x02u
#define PB_CMD_FLAG_CLEAR_ESTOP 0x04u

/* ACK status */
typedef enum {
    PB_ACK_OK           = 0,
    PB_ACK_BUSY         = 1,   /* reserved, not emitted by this firmware */
    PB_ACK_ESTOP_ACTIVE = 2,
    PB_ACK_INVALID      = 3,
    PB_ACK_FAULT        = 4
} pb_ack_status_t;

/* ACK detail codes used by this firmware */
#define PB_ACK_DETAIL_NONE              0x00u
#define PB_ACK_DETAIL_BAD_MODE          0x01u
#define PB_ACK_DETAIL_MOTION_UNARMED    0x02u
/* PB_ACK_FAULT: detail = current fault_flags bitmask (telemetry bit layout) */

/* TELEMETRY fault_flags bits */
#define PB_FAULT_IMU            (1u << 0)
#define PB_FAULT_MOTOR_OC       (1u << 1)
#define PB_FAULT_OVER_TEMP      (1u << 2)
#define PB_FAULT_GAS            (1u << 3)
#define PB_FAULT_LINK_TIMEOUT   (1u << 4)
#define PB_FAULT_TILT           (1u << 5)
#define PB_FAULT_WATCHDOG       (1u << 6)
#define PB_FAULT_SUSPENSION     (1u << 7)

/* EVENT codes */
#define PB_EVT_OVER_TEMP        0x0001u
#define PB_EVT_GAS              0x0002u
#define PB_EVT_TILT             0x0003u
#define PB_EVT_LINK_TIMEOUT     0x0004u
#define PB_EVT_ESTOP            0x0005u
#define PB_EVT_MOTOR_OC         0x0006u
#define PB_EVT_BATTERY_LOW      0x0007u

/* EVENT levels */
#define PB_EVT_LEVEL_INFO       0u
#define PB_EVT_LEVEL_WARNING    1u
#define PB_EVT_LEVEL_ERROR      2u

#define PB_HELLO_LEN        8u
#define PB_TELEMETRY_LEN    38u
#define PB_HEARTBEAT_LEN    4u
#define PB_COMMAND_LEN      18u
#define PB_ACK_LEN          3u
#define PB_EVENT_LEN        7u

typedef struct {
    uint8_t version;
    uint8_t type;
    uint8_t seq;
    uint8_t len;
    uint8_t payload[PB_MAX_PAYLOAD];
} pb_frame_t;

typedef struct {
    uint8_t  protocol_version;  /* 1 */
    uint8_t  robot_class;       /* 1 */
    uint8_t  fw_major;
    uint8_t  fw_minor;
    uint8_t  fw_patch;
    uint16_t capabilities;
    uint8_t  max_payload;       /* 128 */
} pb_hello_t;

typedef struct {
    uint32_t timestamp_ms;
    int16_t  pitch_cdeg;              /* 0.01 deg */
    int16_t  roll_cdeg;               /* 0.01 deg */
    int16_t  yaw_rate_dcdeg;          /* 0.1 deg/s */
    uint16_t suspension_dmm[4];       /* 0.1 mm, FL/FR/RL/RR */
    uint16_t battery_mv;              /* mV */
    int16_t  temperature_cdeg;        /* 0.01 degC */
    uint16_t humidity_cpct;           /* 0.01 %RH */
    uint16_t gas_dppm;                /* 0.1 ppm */
    int16_t  wheel_rpm[4];            /* 1 rpm, FL/FR/RL/RR */
    uint8_t  mode;                    /* pb_mode_t */
    uint8_t  fault_flags;
    int8_t   link_rssi_dbm;           /* 0 = not measured */
    uint8_t  reserved;                /* 0 */
} pb_telemetry_t;

typedef struct {
    uint32_t uptime_ms;
} pb_heartbeat_t;

typedef struct {
    uint8_t  mode_target;             /* pb_mode_t */
    uint8_t  command_flags;
    int16_t  linear_mmps;             /* 0.001 m/s */
    int16_t  angular_mrps;            /* 0.001 rad/s */
    int16_t  pitch_cdeg;              /* 0.01 deg */
    int16_t  roll_cdeg;               /* 0.01 deg */
    uint16_t suspension_dmm[4];       /* 0.1 mm, FL/FR/RL/RR */
} pb_command_t;

typedef struct {
    uint8_t acked_seq;
    uint8_t status;                   /* pb_ack_status_t */
    uint8_t detail;
} pb_ack_t;

typedef struct {
    uint8_t level;                    /* 0 info, 1 warning, 2 error */
    uint16_t code;
    int32_t value;
} pb_event_t;

/* ---- CRC / framing -------------------------------------------------------- */
uint16_t pb_crc16_ccitt_false(const uint8_t *data, size_t len);
bool pb_type_is_known(uint8_t type);
bool pb_payload_len_valid(uint8_t type, uint8_t len);
uint8_t pb_expected_payload_len(uint8_t type);

size_t pb_encode_frame(uint8_t type, uint8_t seq, const uint8_t *payload, uint8_t len,
                       uint8_t *out, size_t out_cap);

size_t pb_encode_hello(uint8_t seq, const pb_hello_t *msg, uint8_t *out, size_t out_cap);
size_t pb_encode_telemetry(uint8_t seq, const pb_telemetry_t *msg, uint8_t *out, size_t out_cap);
size_t pb_encode_heartbeat(uint8_t seq, const pb_heartbeat_t *msg, uint8_t *out, size_t out_cap);
size_t pb_encode_command(uint8_t seq, const pb_command_t *msg, uint8_t *out, size_t out_cap);
size_t pb_encode_ack(uint8_t seq, const pb_ack_t *msg, uint8_t *out, size_t out_cap);
size_t pb_encode_event(uint8_t seq, const pb_event_t *msg, uint8_t *out, size_t out_cap);
/* Expose the raw payload encoders for tests / re-framing. Return payload bytes or 0. */
size_t pb_payload_hello(const pb_hello_t *msg, uint8_t *out);
size_t pb_payload_telemetry(const pb_telemetry_t *msg, uint8_t *out);
size_t pb_payload_command(const pb_command_t *msg, uint8_t *out);

/* Decode one complete frame held in buf[0..frame_len). Returns false on any
 * framing/CRC/length error (strict: frame_len must equal 10 + LEN). */
bool pb_decode_frame(const uint8_t *buf, size_t frame_len, pb_frame_t *out);

/* Typed payload decoders: check type + exact LEN, ignore reserved bytes. */
bool pb_decode_hello(const pb_frame_t *f, pb_hello_t *out);
bool pb_decode_telemetry(const pb_frame_t *f, pb_telemetry_t *out);
bool pb_decode_heartbeat(const pb_frame_t *f, pb_heartbeat_t *out);
bool pb_decode_command(const pb_frame_t *f, pb_command_t *out);
bool pb_decode_ack(const pb_frame_t *f, pb_ack_t *out);
bool pb_decode_event(const pb_frame_t *f, pb_event_t *out);

/* ---- streaming parser ----------------------------------------------------- */
typedef struct {
    uint8_t  buf[PB_MAX_FRAME_LEN];
    uint16_t len;
    uint32_t frames_ok;
    uint32_t frames_rejected;   /* complete-looking candidates dropped (version/type/len/CRC) */
    uint32_t bytes_discarded;   /* garbage bytes skipped during (re)synchronisation */
    uint8_t  last_seq;
    bool     has_last_seq;
} pb_parser_t;

typedef void (*pb_frame_cb_t)(const pb_frame_t *frame, void *ctx);

void pb_parser_init(pb_parser_t *p);
/* Feed one byte. Returns true if this byte completed a valid frame (copied to
 * *out when out != NULL). Handles fragmentation, coalescing and resync. */
bool pb_parser_feed_byte(pb_parser_t *p, uint8_t byte, pb_frame_t *out);
/* Feed a chunk; each valid frame invokes cb (may be NULL). Returns frame count. */
size_t pb_parser_feed(pb_parser_t *p, const uint8_t *data, size_t len,
                      pb_frame_cb_t cb, void *ctx);

#ifdef __cplusplus
}
#endif

#endif /* PIGBEAR_PROTOCOL_H */
