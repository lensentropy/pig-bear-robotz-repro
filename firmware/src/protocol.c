/*
 * protocol.c — PigBear Link Protocol v1 codec and streaming parser.
 * No heap, no libc beyond <string.h> (memcpy/memset/memmove).
 */
#include "protocol.h"

#include <string.h>

/* ---- little-endian helpers ------------------------------------------------ */
static void put_u16le(uint8_t *p, uint16_t v)
{
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)((v >> 8) & 0xFFu);
}

static void put_i16le(uint8_t *p, int16_t v)
{
    put_u16le(p, (uint16_t)v);
}

static void put_u32le(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)((v >> 8) & 0xFFu);
    p[2] = (uint8_t)((v >> 16) & 0xFFu);
    p[3] = (uint8_t)((v >> 24) & 0xFFu);
}

static void put_i32le(uint8_t *p, int32_t v)
{
    put_u32le(p, (uint32_t)v);
}

static uint16_t get_u16le(const uint8_t *p)
{
    return (uint16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

static int16_t get_i16le(const uint8_t *p)
{
    return (int16_t)get_u16le(p);
}

static uint32_t get_u32le(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static int32_t get_i32le(const uint8_t *p)
{
    return (int32_t)get_u32le(p);
}

/* ---- CRC-16/CCITT-FALSE --------------------------------------------------- */
uint16_t pb_crc16_ccitt_false(const uint8_t *data, size_t len)
{
    uint16_t crc = 0xFFFFu;
    if (data == NULL) {
        return crc;
    }
    for (size_t i = 0; i < len; ++i) {
        crc ^= (uint16_t)((uint16_t)data[i] << 8);
        for (int bit = 0; bit < 8; ++bit) {
            if (crc & 0x8000u) {
                crc = (uint16_t)((crc << 1) ^ 0x1021u);
            } else {
                crc = (uint16_t)(crc << 1);
            }
        }
    }
    return crc;
}

/* ---- payload length / type tables ----------------------------------------- */
bool pb_type_is_known(uint8_t type)
{
    return type >= PB_MSG_HELLO && type <= PB_MSG_EVENT;
}

uint8_t pb_expected_payload_len(uint8_t type)
{
    switch (type) {
    case PB_MSG_HELLO:     return PB_HELLO_LEN;
    case PB_MSG_TELEMETRY: return PB_TELEMETRY_LEN;
    case PB_MSG_HEARTBEAT: return PB_HEARTBEAT_LEN;
    case PB_MSG_COMMAND:   return PB_COMMAND_LEN;
    case PB_MSG_ACK:       return PB_ACK_LEN;
    case PB_MSG_EVENT:     return PB_EVENT_LEN;
    default:               return 0u;
    }
}

bool pb_payload_len_valid(uint8_t type, uint8_t len)
{
    if (!pb_type_is_known(type)) {
        return false;
    }
    return len == pb_expected_payload_len(type);
}

/* ---- generic frame encoder ------------------------------------------------ */
size_t pb_encode_frame(uint8_t type, uint8_t seq, const uint8_t *payload, uint8_t len,
                       uint8_t *out, size_t out_cap)
{
    if (out == NULL) {
        return 0;
    }
    if (len > PB_MAX_PAYLOAD || !pb_type_is_known(type) || !pb_payload_len_valid(type, len)) {
        return 0;
    }
    if (len > 0 && payload == NULL) {
        return 0;
    }
    const size_t total = (size_t)PB_HEADER_LEN + (size_t)len + (size_t)PB_CRC_LEN;
    if (out_cap < total) {
        return 0;
    }
    out[0] = PB_PREAMBLE0;
    out[1] = PB_PREAMBLE1;
    out[2] = PB_VERSION;
    out[3] = type;
    out[4] = seq;
    out[5] = len;
    if (len > 0) {
        memcpy(&out[6], payload, len);
    }
    const uint16_t crc = pb_crc16_ccitt_false(&out[2], (size_t)4u + (size_t)len);
    put_u16le(&out[6 + len], crc);
    return total;
}

/* ---- payload encoders ----------------------------------------------------- */
size_t pb_payload_hello(const pb_hello_t *msg, uint8_t *out)
{
    if (msg == NULL || out == NULL) {
        return 0;
    }
    out[0] = msg->protocol_version;
    out[1] = msg->robot_class;
    out[2] = msg->fw_major;
    out[3] = msg->fw_minor;
    out[4] = msg->fw_patch;
    put_u16le(&out[5], msg->capabilities);
    out[7] = msg->max_payload;
    return PB_HELLO_LEN;
}

size_t pb_payload_telemetry(const pb_telemetry_t *msg, uint8_t *out)
{
    if (msg == NULL || out == NULL) {
        return 0;
    }
    put_u32le(&out[0], msg->timestamp_ms);
    put_i16le(&out[4], msg->pitch_cdeg);
    put_i16le(&out[6], msg->roll_cdeg);
    put_i16le(&out[8], msg->yaw_rate_dcdeg);
    for (int i = 0; i < 4; ++i) {
        put_u16le(&out[10 + 2 * i], msg->suspension_dmm[i]);
    }
    put_u16le(&out[18], msg->battery_mv);
    put_i16le(&out[20], msg->temperature_cdeg);
    put_u16le(&out[22], msg->humidity_cpct);
    put_u16le(&out[24], msg->gas_dppm);
    for (int i = 0; i < 4; ++i) {
        put_i16le(&out[26 + 2 * i], msg->wheel_rpm[i]);
    }
    out[34] = msg->mode;
    out[35] = msg->fault_flags;
    out[36] = (uint8_t)msg->link_rssi_dbm;
    out[37] = msg->reserved;
    return PB_TELEMETRY_LEN;
}

size_t pb_payload_command(const pb_command_t *msg, uint8_t *out)
{
    if (msg == NULL || out == NULL) {
        return 0;
    }
    out[0] = msg->mode_target;
    out[1] = msg->command_flags;
    put_i16le(&out[2], msg->linear_mmps);
    put_i16le(&out[4], msg->angular_mrps);
    put_i16le(&out[6], msg->pitch_cdeg);
    put_i16le(&out[8], msg->roll_cdeg);
    for (int i = 0; i < 4; ++i) {
        put_u16le(&out[10 + 2 * i], msg->suspension_dmm[i]);
    }
    return PB_COMMAND_LEN;
}

/* ---- typed frame encoders -------------------------------------------------- */
size_t pb_encode_hello(uint8_t seq, const pb_hello_t *msg, uint8_t *out, size_t out_cap)
{
    uint8_t payload[PB_MAX_PAYLOAD];
    const size_t n = pb_payload_hello(msg, payload);
    if (n == 0) {
        return 0;
    }
    return pb_encode_frame(PB_MSG_HELLO, seq, payload, (uint8_t)n, out, out_cap);
}

size_t pb_encode_telemetry(uint8_t seq, const pb_telemetry_t *msg, uint8_t *out, size_t out_cap)
{
    uint8_t payload[PB_MAX_PAYLOAD];
    const size_t n = pb_payload_telemetry(msg, payload);
    if (n == 0) {
        return 0;
    }
    return pb_encode_frame(PB_MSG_TELEMETRY, seq, payload, (uint8_t)n, out, out_cap);
}

size_t pb_encode_heartbeat(uint8_t seq, const pb_heartbeat_t *msg, uint8_t *out, size_t out_cap)
{
    if (msg == NULL) {
        return 0;
    }
    uint8_t payload[PB_MAX_PAYLOAD];
    put_u32le(&payload[0], msg->uptime_ms);
    return pb_encode_frame(PB_MSG_HEARTBEAT, seq, payload, PB_HEARTBEAT_LEN, out, out_cap);
}

size_t pb_encode_command(uint8_t seq, const pb_command_t *msg, uint8_t *out, size_t out_cap)
{
    uint8_t payload[PB_MAX_PAYLOAD];
    const size_t n = pb_payload_command(msg, payload);
    if (n == 0) {
        return 0;
    }
    return pb_encode_frame(PB_MSG_COMMAND, seq, payload, (uint8_t)n, out, out_cap);
}

size_t pb_encode_ack(uint8_t seq, const pb_ack_t *msg, uint8_t *out, size_t out_cap)
{
    if (msg == NULL) {
        return 0;
    }
    uint8_t payload[PB_MAX_PAYLOAD];
    payload[0] = msg->acked_seq;
    payload[1] = msg->status;
    payload[2] = msg->detail;
    return pb_encode_frame(PB_MSG_ACK, seq, payload, PB_ACK_LEN, out, out_cap);
}

size_t pb_encode_event(uint8_t seq, const pb_event_t *msg, uint8_t *out, size_t out_cap)
{
    if (msg == NULL) {
        return 0;
    }
    uint8_t payload[PB_MAX_PAYLOAD];
    payload[0] = msg->level;
    put_u16le(&payload[1], msg->code);
    put_i32le(&payload[3], msg->value);
    return pb_encode_frame(PB_MSG_EVENT, seq, payload, PB_EVENT_LEN, out, out_cap);
}

/* ---- one-shot frame decoder ------------------------------------------------ */
bool pb_decode_frame(const uint8_t *buf, size_t frame_len, pb_frame_t *out)
{
    if (buf == NULL || frame_len < PB_HEADER_LEN + PB_CRC_LEN) {
        return false;
    }
    if (buf[0] != PB_PREAMBLE0 || buf[1] != PB_PREAMBLE1 || buf[2] != PB_VERSION) {
        return false;
    }
    const uint8_t type = buf[3];
    const uint8_t seq = buf[4];
    const uint8_t plen = buf[5];
    if (!pb_type_is_known(type) || !pb_payload_len_valid(type, plen)) {
        return false;
    }
    const size_t total = (size_t)PB_HEADER_LEN + (size_t)plen + (size_t)PB_CRC_LEN;
    if (frame_len != total) {
        return false;
    }
    const uint16_t crc_rx = get_u16le(&buf[PB_HEADER_LEN + plen]);
    const uint16_t crc_calc = pb_crc16_ccitt_false(&buf[2], (size_t)4u + (size_t)plen);
    if (crc_rx != crc_calc) {
        return false;
    }
    if (out != NULL) {
        out->version = buf[2];
        out->type = type;
        out->seq = seq;
        out->len = plen;
        memcpy(out->payload, &buf[PB_HEADER_LEN], plen);
    }
    return true;
}

/* ---- typed payload decoders ------------------------------------------------ */
static bool frame_is_type(const pb_frame_t *f, uint8_t type, uint8_t expected_len)
{
    return f != NULL && f->type == type && f->len == expected_len && f->version == PB_VERSION;
}

bool pb_decode_hello(const pb_frame_t *f, pb_hello_t *out)
{
    if (!frame_is_type(f, PB_MSG_HELLO, PB_HELLO_LEN) || out == NULL) {
        return false;
    }
    out->protocol_version = f->payload[0];
    out->robot_class = f->payload[1];
    out->fw_major = f->payload[2];
    out->fw_minor = f->payload[3];
    out->fw_patch = f->payload[4];
    out->capabilities = get_u16le(&f->payload[5]);
    out->max_payload = f->payload[7];
    return true;
}

bool pb_decode_telemetry(const pb_frame_t *f, pb_telemetry_t *out)
{
    if (!frame_is_type(f, PB_MSG_TELEMETRY, PB_TELEMETRY_LEN) || out == NULL) {
        return false;
    }
    const uint8_t *p = f->payload;
    out->timestamp_ms = get_u32le(&p[0]);
    out->pitch_cdeg = get_i16le(&p[4]);
    out->roll_cdeg = get_i16le(&p[6]);
    out->yaw_rate_dcdeg = get_i16le(&p[8]);
    for (int i = 0; i < 4; ++i) {
        out->suspension_dmm[i] = get_u16le(&p[10 + 2 * i]);
    }
    out->battery_mv = get_u16le(&p[18]);
    out->temperature_cdeg = get_i16le(&p[20]);
    out->humidity_cpct = get_u16le(&p[22]);
    out->gas_dppm = get_u16le(&p[24]);
    for (int i = 0; i < 4; ++i) {
        out->wheel_rpm[i] = get_i16le(&p[26 + 2 * i]);
    }
    out->mode = p[34];
    out->fault_flags = p[35];
    out->link_rssi_dbm = (int8_t)p[36];
    out->reserved = p[37];
    return true;
}

bool pb_decode_heartbeat(const pb_frame_t *f, pb_heartbeat_t *out)
{
    if (!frame_is_type(f, PB_MSG_HEARTBEAT, PB_HEARTBEAT_LEN) || out == NULL) {
        return false;
    }
    out->uptime_ms = get_u32le(&f->payload[0]);
    return true;
}

bool pb_decode_command(const pb_frame_t *f, pb_command_t *out)
{
    if (!frame_is_type(f, PB_MSG_COMMAND, PB_COMMAND_LEN) || out == NULL) {
        return false;
    }
    const uint8_t *p = f->payload;
    out->mode_target = p[0];
    out->command_flags = p[1];
    out->linear_mmps = get_i16le(&p[2]);
    out->angular_mrps = get_i16le(&p[4]);
    out->pitch_cdeg = get_i16le(&p[6]);
    out->roll_cdeg = get_i16le(&p[8]);
    for (int i = 0; i < 4; ++i) {
        out->suspension_dmm[i] = get_u16le(&p[10 + 2 * i]);
    }
    return true;
}

bool pb_decode_ack(const pb_frame_t *f, pb_ack_t *out)
{
    if (!frame_is_type(f, PB_MSG_ACK, PB_ACK_LEN) || out == NULL) {
        return false;
    }
    out->acked_seq = f->payload[0];
    out->status = f->payload[1];
    out->detail = f->payload[2];
    return true;
}

bool pb_decode_event(const pb_frame_t *f, pb_event_t *out)
{
    if (!frame_is_type(f, PB_MSG_EVENT, PB_EVENT_LEN) || out == NULL) {
        return false;
    }
    out->level = f->payload[0];
    out->code = get_u16le(&f->payload[1]);
    out->value = get_i32le(&f->payload[3]);
    return true;
}

/* ---- streaming parser ----------------------------------------------------- */
void pb_parser_init(pb_parser_t *p)
{
    if (p == NULL) {
        return;
    }
    memset(p, 0, sizeof(*p));
}

/* Drop n leading bytes as garbage and count them. */
static void parser_discard(pb_parser_t *p, size_t n)
{
    if (n >= (size_t)p->len) {
        p->bytes_discarded += (uint32_t)p->len;
        p->len = 0;
        return;
    }
    memmove(p->buf, &p->buf[n], (size_t)p->len - n);
    p->len = (uint16_t)((size_t)p->len - n);
    p->bytes_discarded += (uint32_t)n;
}

/* Consume n leading bytes of a valid frame (not counted as discarded). */
static void parser_consume(pb_parser_t *p, size_t n)
{
    if (n >= (size_t)p->len) {
        p->len = 0;
        return;
    }
    memmove(p->buf, &p->buf[n], (size_t)p->len - n);
    p->len = (uint16_t)((size_t)p->len - n);
}

bool pb_parser_feed_byte(pb_parser_t *p, uint8_t byte, pb_frame_t *out)
{
    if (p == NULL) {
        return false;
    }
    if ((size_t)p->len >= (size_t)PB_MAX_FRAME_LEN) {
        /* Defensive: should be unreachable because oversized candidates are
         * rejected as soon as the 6-byte header is available. */
        parser_discard(p, 1);
    }
    p->buf[p->len++] = byte;

    for (;;) {
        if (p->len == 0) {
            return false;
        }
        /* 1. preamble byte 0 */
        if (p->buf[0] != PB_PREAMBLE0) {
            parser_discard(p, 1);
            continue;
        }
        if (p->len < 2) {
            return false;
        }
        /* 2. preamble byte 1; on mismatch drop only the leading AA so that an
         *    overlapping AA AA 55 sequence still synchronises. */
        if (p->buf[1] != PB_PREAMBLE1) {
            parser_discard(p, 1);
            continue;
        }
        if (p->len < PB_HEADER_LEN) {
            return false;
        }
        const uint8_t version = p->buf[2];
        const uint8_t type = p->buf[3];
        const uint8_t seq = p->buf[4];
        const uint8_t plen = p->buf[5];
        /* 3. header validation: version, type and exact per-type LEN */
        if (version != PB_VERSION || !pb_type_is_known(type) ||
            plen > PB_MAX_PAYLOAD || !pb_payload_len_valid(type, plen)) {
            p->frames_rejected++;
            parser_discard(p, 1);
            continue;
        }
        const size_t total = (size_t)PB_HEADER_LEN + (size_t)plen + (size_t)PB_CRC_LEN;
        if ((size_t)p->len < total) {
            return false;
        }
        /* 4. CRC over VERSION..PAYLOAD, little-endian on the wire */
        const uint16_t crc_rx = get_u16le(&p->buf[PB_HEADER_LEN + plen]);
        const uint16_t crc_calc = pb_crc16_ccitt_false(&p->buf[2], (size_t)4u + (size_t)plen);
        if (crc_rx != crc_calc) {
            p->frames_rejected++;
            parser_discard(p, 1);
            continue;
        }
        /* 5. valid frame */
        if (out != NULL) {
            out->version = version;
            out->type = type;
            out->seq = seq;
            out->len = plen;
            memcpy(out->payload, &p->buf[PB_HEADER_LEN], plen);
        }
        p->frames_ok++;
        p->last_seq = seq;
        p->has_last_seq = true;
        parser_consume(p, total);
        return true;
    }
}

size_t pb_parser_feed(pb_parser_t *p, const uint8_t *data, size_t len,
                      pb_frame_cb_t cb, void *ctx)
{
    size_t count = 0;
    if (p == NULL || data == NULL) {
        return 0;
    }
    for (size_t i = 0; i < len; ++i) {
        pb_frame_t frame;
        if (pb_parser_feed_byte(p, data[i], &frame)) {
            count++;
            if (cb != NULL) {
                cb(&frame, ctx);
            }
        }
    }
    return count;
}
