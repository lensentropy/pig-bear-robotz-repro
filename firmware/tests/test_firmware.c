#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "board.h"
#include "control.h"
#include "math_utils.h"
#include "motor_can.h"
#include "protocol.h"
#include "sensors.h"

static int g_checks = 0;
static int g_checks_failed = 0;
static int g_cases = 0;
static int g_cases_failed = 0;
static bool g_case_failed = false;

#define CHECK(cond, ...)                                                   \
    do {                                                                   \
        g_checks++;                                                        \
        if (!(cond)) {                                                     \
            g_checks_failed++;                                             \
            g_case_failed = true;                                          \
            printf("    FAIL %s:%d: ", __FILE__, __LINE__);                \
            printf(__VA_ARGS__);                                           \
            printf("\n");                                                  \
        }                                                                  \
    } while (0)

#define RUN_CASE(fn)                                                       \
    do {                                                                   \
        g_cases++;                                                         \
        g_case_failed = false;                                             \
        printf("[ RUN      ] %s\n", #fn);                                  \
        fn();                                                              \
        if (g_case_failed) {                                               \
            g_cases_failed++;                                              \
            printf("[  FAILED  ] %s\n", #fn);                              \
        } else {                                                           \
            printf("[       OK ] %s\n", #fn);                              \
        }                                                                  \
    } while (0)

#define PI_F 3.14159265359f

static bool approx(float a, float b, float tol)
{
    return pb_fabsf(a - b) <= tol;
}

static char *to_hex(const uint8_t *buf, size_t n, char *out)
{
    static const char digits[] = "0123456789ABCDEF";
    for (size_t i = 0; i < n; ++i) {
        out[2 * i] = digits[(buf[i] >> 4) & 0x0F];
        out[2 * i + 1] = digits[buf[i] & 0x0F];
    }
    out[2 * n] = '\0';
    return out;
}

static bool hex_eq(const uint8_t *buf, size_t n, const char *hex)
{
    char tmp[600];
    if (n * 2 >= sizeof(tmp)) {
        return false;
    }
    to_hex(buf, n, tmp);
    for (size_t i = 0; i <= n * 2; ++i) {
        char h = hex[i];
        if (h >= 'a' && h <= 'f') {
            h = (char)(h - 'a' + 'A');
        }
        if (tmp[i] != h) {
            return false;
        }
    }
    return true;
}

/* Fixed golden frames from tests/reference_protocol.py (independent Python
 * implementation of protocol/SPEC.md). */
#define GOLDEN_HELLO     "AA550101000801010003001F00808099"
#define GOLDEN_HEARTBEAT "AA55010301042C010000852D"
#define GOLDEN_TELEMETRY "AA5501020226E803000083FFFA00CEFF58028A02BC02EE02182EF609B815D20493006DFF94006CFF0221C4009564"
#define GOLDEN_COMMAND   "AA55010403120101F40106FF83FF0A0058022003E803B004E08C"
#define GOLDEN_ACK       "AA55010504030302004627"
#define GOLDEN_EVENT     "AA550106050702040078ECFFFF86A6"

/* ---- shared message fixtures --------------------------------------------- */
static pb_telemetry_t golden_telemetry(void)
{
    pb_telemetry_t t;
    memset(&t, 0, sizeof(t));
    t.timestamp_ms = 1000;
    t.pitch_cdeg = -125;
    t.roll_cdeg = 250;
    t.yaw_rate_dcdeg = -50;
    t.suspension_dmm[0] = 600;
    t.suspension_dmm[1] = 650;
    t.suspension_dmm[2] = 700;
    t.suspension_dmm[3] = 750;
    t.battery_mv = 11800;
    t.temperature_cdeg = 2550;
    t.humidity_cpct = 5560;
    t.gas_dppm = 1234;
    t.wheel_rpm[0] = 147;
    t.wheel_rpm[1] = -147;
    t.wheel_rpm[2] = 148;
    t.wheel_rpm[3] = -148;
    t.mode = PB_MODE_AUTO;
    t.fault_flags = 0x21;
    t.link_rssi_dbm = -60;
    t.reserved = 0;
    return t;
}

static pb_command_t golden_command(void)
{
    pb_command_t c;
    memset(&c, 0, sizeof(c));
    c.mode_target = PB_MODE_MANUAL;
    c.command_flags = PB_CMD_FLAG_ARM;
    c.linear_mmps = 500;
    c.angular_mrps = -250;
    c.pitch_cdeg = -125;
    c.roll_cdeg = 10;
    c.suspension_dmm[0] = 600;
    c.suspension_dmm[1] = 800;
    c.suspension_dmm[2] = 1000;
    c.suspension_dmm[3] = 1200;
    return c;
}

static size_t build_frame(uint8_t type, uint8_t seq, const uint8_t *payload, uint8_t len, uint8_t *out)
{
    return pb_encode_frame(type, seq, payload, len, out, PB_MAX_FRAME_LEN);
}

/* Craft a syntactically framed message with arbitrary header fields + CRC. */
static size_t craft_frame(uint8_t version, uint8_t type, uint8_t seq, uint8_t len,
                          const uint8_t *payload, uint8_t *out)
{
    out[0] = PB_PREAMBLE0;
    out[1] = PB_PREAMBLE1;
    out[2] = version;
    out[3] = type;
    out[4] = seq;
    out[5] = len;
    for (uint8_t i = 0; i < len; ++i) {
        out[6 + i] = payload[i];
    }
    const uint16_t crc = pb_crc16_ccitt_false(&out[2], (size_t)4u + (size_t)len);
    out[6 + len] = (uint8_t)(crc & 0xFFu);
    out[7 + len] = (uint8_t)(crc >> 8);
    return (size_t)8u + (size_t)len;
}

/* ========================================================================== */
/* Protocol tests                                                             */
/* ========================================================================== */
static void test_crc_vectors(void)
{
    const uint8_t vec[9] = {'1', '2', '3', '4', '5', '6', '7', '8', '9'};
    CHECK(pb_crc16_ccitt_false(vec, 9) == 0x29B1u, "CRC('123456789')=0x%04X", pb_crc16_ccitt_false(vec, 9));
    CHECK(pb_crc16_ccitt_false(vec, 0) == 0xFFFFu, "CRC(empty)=0x%04X", pb_crc16_ccitt_false(vec, 0));
    const uint8_t zero = 0x00;
    CHECK(pb_crc16_ccitt_false(&zero, 1) == 0xE1F0u, "CRC(00)=0x%04X", pb_crc16_ccitt_false(&zero, 1));
    const uint8_t a[4] = {0x01, 0x01, 0x00, 0x08};
    const uint16_t c = pb_crc16_ccitt_false(a, 4);
    CHECK(pb_crc16_ccitt_false(a, 4) == c, "CRC deterministic");
}

static void test_encode_golden_hello_heartbeat(void)
{
    uint8_t out[PB_MAX_FRAME_LEN];
    char hex[600];

    const pb_hello_t h = {PB_PROTOCOL_VERSION, PB_ROBOT_CLASS, PB_FW_MAJOR, PB_FW_MINOR,
                          PB_FW_PATCH, PB_CAPABILITIES, PB_MAX_PAYLOAD};
    CHECK(h.protocol_version == 1 && h.robot_class == 1 && h.max_payload == 128, "HELLO constants");
    CHECK(PB_CAPABILITIES == 0x001Fu, "capabilities=0x1F got 0x%X", PB_CAPABILITIES);
    size_t n = pb_encode_hello(0, &h, out, sizeof(out));
    to_hex(out, n, hex);
    CHECK(n == 16, "HELLO len=%u", (unsigned)n);
    CHECK(hex_eq(out, n, GOLDEN_HELLO), "HELLO golden %s", hex);

    pb_frame_t f;
    pb_hello_t hd;
    CHECK(pb_decode_frame(out, n, &f), "HELLO decode_frame");
    CHECK(pb_decode_hello(&f, &hd), "HELLO decode_hello");
    CHECK(hd.protocol_version == 1 && hd.robot_class == 1 && hd.fw_major == 0 && hd.fw_minor == 3 &&
          hd.fw_patch == 0 && hd.capabilities == 0x1F && hd.max_payload == 128, "HELLO fields");

    const pb_heartbeat_t hb = {300u};
    n = pb_encode_heartbeat(1, &hb, out, sizeof(out));
    to_hex(out, n, hex);
    CHECK(n == 12, "HEARTBEAT len=%u", (unsigned)n);
    CHECK(hex_eq(out, n, GOLDEN_HEARTBEAT), "HEARTBEAT golden %s", hex);
    pb_heartbeat_t hb_dec;
    CHECK(pb_decode_frame(out, n, &f) && pb_decode_heartbeat(&f, &hb_dec), "HEARTBEAT roundtrip");
    CHECK(hb_dec.uptime_ms == 300u, "HEARTBEAT uptime=%u", (unsigned)hb_dec.uptime_ms);

    const pb_heartbeat_t hb2 = {0x12345678u};
    n = pb_encode_heartbeat(255, &hb2, out, sizeof(out));
    CHECK(n == 12 && out[4] == 255 && out[6] == 0x78 && out[7] == 0x56 && out[8] == 0x34 && out[9] == 0x12,
          "HEARTBEAT little-endian payload");
    pb_heartbeat_t hb3;
    CHECK(pb_decode_frame(out, n, &f) && pb_decode_heartbeat(&f, &hb3) && hb3.uptime_ms == 0x12345678u,
          "HEARTBEAT 0x12345678 roundtrip");
}

static void test_encode_golden_telemetry(void)
{
    uint8_t out[PB_MAX_FRAME_LEN];
    char hex[600];
    const pb_telemetry_t t = golden_telemetry();
    const size_t n = pb_encode_telemetry(2, &t, out, sizeof(out));
    to_hex(out, n, hex);
    CHECK(n == 46, "TELEMETRY len=%u", (unsigned)n);
    CHECK(out[5] == 38, "TELEMETRY LEN field=%u", out[5]);
    CHECK(hex_eq(out, n, GOLDEN_TELEMETRY), "TELEMETRY golden %s", hex);

    /* SPEC section 3 numeric examples */
    CHECK(out[26] == 0xF6 && out[27] == 0x09, "temp 25.50C -> F6 09");
    CHECK(out[10] == 0x83 && out[11] == 0xFF, "pitch -1.25deg -> 83 FF");

    pb_frame_t f;
    pb_telemetry_t d;
    CHECK(pb_decode_frame(out, n, &f) && pb_decode_telemetry(&f, &d), "TELEMETRY decode");
    CHECK(d.timestamp_ms == 1000u, "ts");
    CHECK(d.pitch_cdeg == -125 && d.roll_cdeg == 250 && d.yaw_rate_dcdeg == -50, "angles");
    CHECK(d.suspension_dmm[0] == 600 && d.suspension_dmm[1] == 650 &&
          d.suspension_dmm[2] == 700 && d.suspension_dmm[3] == 750, "susp");
    CHECK(d.battery_mv == 11800 && d.temperature_cdeg == 2550 && d.humidity_cpct == 5560 &&
          d.gas_dppm == 1234, "env");
    CHECK(d.wheel_rpm[0] == 147 && d.wheel_rpm[1] == -147 && d.wheel_rpm[2] == 148 &&
          d.wheel_rpm[3] == -148, "rpm");
    CHECK(d.mode == PB_MODE_AUTO && d.fault_flags == 0x21 && d.link_rssi_dbm == -60 && d.reserved == 0,
          "mode/fault/rssi/reserved");
}

static void test_encode_golden_command_ack_event(void)
{
    uint8_t out[PB_MAX_FRAME_LEN];
    char hex[600];

    const pb_command_t cmd = golden_command();
    size_t n = pb_encode_command(3, &cmd, out, sizeof(out));
    to_hex(out, n, hex);
    CHECK(n == 26, "COMMAND len=%u", (unsigned)n);
    CHECK(out[5] == 18 && out[8] == 0xF4 && out[9] == 0x01, "COMMAND LEN=18, linear 0.5 -> F4 01");
    CHECK(hex_eq(out, n, GOLDEN_COMMAND), "COMMAND golden %s", hex);
    pb_frame_t f;
    pb_command_t d;
    CHECK(pb_decode_frame(out, n, &f) && pb_decode_command(&f, &d), "COMMAND decode");
    CHECK(d.mode_target == 1 && d.command_flags == 1 && d.linear_mmps == 500 &&
          d.angular_mrps == -250 && d.pitch_cdeg == -125 && d.roll_cdeg == 10, "COMMAND scalars");
    CHECK(d.suspension_dmm[0] == 600 && d.suspension_dmm[1] == 800 &&
          d.suspension_dmm[2] == 1000 && d.suspension_dmm[3] == 1200, "COMMAND susp");

    const pb_ack_t ack = {3, PB_ACK_ESTOP_ACTIVE, 0};
    n = pb_encode_ack(4, &ack, out, sizeof(out));
    to_hex(out, n, hex);
    CHECK(n == 11, "ACK len=%u", (unsigned)n);
    CHECK(hex_eq(out, n, GOLDEN_ACK), "ACK golden %s", hex);
    pb_ack_t ad;
    CHECK(pb_decode_frame(out, n, &f) && pb_decode_ack(&f, &ad), "ACK decode");
    CHECK(ad.acked_seq == 3 && ad.status == 2 && ad.detail == 0, "ACK fields");

    const pb_event_t ev = {2, PB_EVT_LINK_TIMEOUT, -5000};
    n = pb_encode_event(5, &ev, out, sizeof(out));
    to_hex(out, n, hex);
    CHECK(n == 15, "EVENT len=%u", (unsigned)n);
    CHECK(hex_eq(out, n, GOLDEN_EVENT), "EVENT golden %s", hex);
    pb_event_t ed;
    CHECK(pb_decode_frame(out, n, &f) && pb_decode_event(&f, &ed), "EVENT decode");
    CHECK(ed.level == 2 && ed.code == 0x0004 && ed.value == -5000, "EVENT fields");

    /* Encoder input validation */
    uint8_t payload[130];
    memset(payload, 0x5A, sizeof(payload));
    CHECK(build_frame(PB_MSG_HELLO, 0, payload, 129, out) == 0, "LEN=129 rejected by encoder");
    CHECK(build_frame(0x7F, 0, payload, 3, out) == 0, "unknown type rejected by encoder");
    CHECK(build_frame(PB_MSG_COMMAND, 0, payload, 17, out) == 0, "bad length rejected by encoder");
    CHECK(pb_encode_frame(PB_MSG_HELLO, 0, payload, 8, out, 15) == 0, "small buffer rejected");
    CHECK(pb_encode_frame(PB_MSG_HELLO, 0, NULL, 8, out, sizeof(out)) == 0, "NULL payload rejected");
}

static void test_decode_rejects_malformed(void)
{
    uint8_t buf[PB_MAX_FRAME_LEN];
    const pb_telemetry_t t = golden_telemetry();
    const size_t n = pb_encode_telemetry(2, &t, buf, sizeof(buf));
    CHECK(n == 46 && pb_decode_frame(buf, n, NULL), "valid telemetry one-shot");

    pb_frame_t f;
    uint8_t bad[PB_MAX_FRAME_LEN];
    memcpy(bad, buf, n);
    bad[n - 1] ^= 0x01u; /* CRC high byte */
    CHECK(!pb_decode_frame(bad, n, &f), "bad CRC rejected");
    memcpy(bad, buf, n);
    bad[20] ^= 0x01u; /* payload bit flip */
    CHECK(!pb_decode_frame(bad, n, &f), "payload bit flip rejected");
    CHECK(!pb_decode_frame(buf, n - 1, &f), "truncated frame rejected");
    memcpy(bad, buf, n);
    bad[n] = 0x00;
    CHECK(!pb_decode_frame(bad, n + 1, &f), "trailing byte rejected (strict)");
    memcpy(bad, buf, n);
    bad[0] = 0xAB;
    CHECK(!pb_decode_frame(bad, n, &f), "bad preamble rejected");
    memcpy(bad, buf, n);
    bad[2] = 0x02;
    CHECK(!pb_decode_frame(bad, n, &f), "bad version rejected");

    /* Typed decoder type/length checks */
    uint8_t hello[PB_MAX_FRAME_LEN];
    const pb_hello_t h = {1, 1, 0, 3, 0, 0x1F, 128};
    const size_t hn = pb_encode_hello(0, &h, hello, sizeof(hello));
    CHECK(pb_decode_frame(hello, hn, &f) && !pb_decode_heartbeat(&f, NULL), "heartbeat decoder rejects HELLO");
    pb_heartbeat_t hb;
    CHECK(!pb_decode_heartbeat(&f, &hb), "heartbeat decoder rejects HELLO (non-null out)");
    pb_command_t cd;
    CHECK(!pb_decode_command(&f, &cd), "command decoder rejects HELLO");
    memcpy(bad, buf, n);
    CHECK(pb_decode_frame(bad, n, &f), "telemetry frame");
    f.len = 37;
    CHECK(!pb_decode_telemetry(&f, NULL) && !pb_decode_telemetry(&f, &(pb_telemetry_t){0}), "telemetry decoder checks LEN");
    CHECK(pb_encode_command(0, NULL, buf, sizeof(buf)) == 0, "NULL command rejected");
    CHECK(pb_encode_hello(0, NULL, buf, sizeof(buf)) == 0, "NULL hello rejected");
}

static size_t hex_to_bytes(const char *hex, uint8_t *out, size_t cap)
{
    size_t len = 0;
    while (hex[len] != '\0') {
        len++;
    }
    if ((len & 1u) != 0u || len / 2u > cap) {
        return 0;
    }
    for (size_t i = 0; i < len / 2u; ++i) {
        int hi = -1, lo = -1;
        for (int k = 0; k < 2; ++k) {
            const char ch = hex[2 * i + (size_t)k];
            int v = -1;
            if (ch >= '0' && ch <= '9') v = ch - '0';
            else if (ch >= 'a' && ch <= 'f') v = ch - 'a' + 10;
            else if (ch >= 'A' && ch <= 'F') v = ch - 'A' + 10;
            if (k == 0) hi = v; else lo = v;
        }
        if (hi < 0 || lo < 0) {
            return 0;
        }
        out[i] = (uint8_t)((hi << 4) | lo);
    }
    return len / 2u;
}

/* Cross-check against the canonical host-side vectors in
 * protocol/test_vectors.json (generated by host-eng from protocol/SPEC.md):
 * identical bytes must decode to the same fields and re-encode byte-for-byte. */
static void test_host_canonical_vectors(void)
{
    static const char *const vectors[6] = {
        "aa550101000801010003001f00808099",
        "aa550103010440e2010035f1",
        "aa550102022640e2010083ff32007b005802590256025a027030f609b8157b000a00f6ff0a00f6ff0100000038cd",
        "aa55010407120101f40106ffc8006aff58028a022602580212f5",
        "aa550105030307000030fa",
        "aa550106040702010034210000a356",
    };
    pb_parser_t p;
    pb_parser_init(&p);
    pb_frame_t frames[6];
    int count = 0;
    for (int v = 0; v < 6; ++v) {
        uint8_t raw[PB_MAX_FRAME_LEN];
        const size_t n = hex_to_bytes(vectors[v], raw, sizeof(raw));
        CHECK(n >= 10, "vector %d hex decoded (%u bytes)", v, (unsigned)n);
        for (size_t i = 0; i < n; ++i) {
            pb_frame_t f;
            if (pb_parser_feed_byte(&p, raw[i], &f)) {
                if (count < 6) frames[count] = f;
                count++;
            }
        }
    }
    CHECK(count == 6 && p.frames_ok == 6 && p.frames_rejected == 0 && p.bytes_discarded == 0,
          "host canonical stream parsed: count=%d rejected=%u", count, (unsigned)p.frames_rejected);
    if (count != 6) {
        return;
    }
    uint8_t out[PB_MAX_FRAME_LEN];

    pb_hello_t h;
    CHECK(pb_decode_hello(&frames[0], &h), "canonical HELLO decode");
    CHECK(h.protocol_version == 1 && h.robot_class == 1 && h.fw_major == 0 && h.fw_minor == 3 &&
          h.fw_patch == 0 && h.capabilities == 31 && h.max_payload == 128, "canonical HELLO fields");
    CHECK(frames[0].seq == 0 && pb_encode_hello(0, &h, out, sizeof(out)) == 16 &&
          hex_eq(out, 16, vectors[0]), "canonical HELLO re-encodes identically (fw 0.3.0)");

    pb_heartbeat_t hb;
    CHECK(pb_decode_heartbeat(&frames[1], &hb) && hb.uptime_ms == 123456u, "canonical HEARTBEAT uptime=%u",
          (unsigned)hb.uptime_ms);
    CHECK(pb_encode_heartbeat(1, &hb, out, sizeof(out)) == 12 && hex_eq(out, 12, vectors[1]),
          "canonical HEARTBEAT re-encodes identically");

    pb_telemetry_t tm;
    CHECK(pb_decode_telemetry(&frames[2], &tm), "canonical TELEMETRY decode");
    CHECK(tm.timestamp_ms == 123456u && tm.pitch_cdeg == -125 && tm.roll_cdeg == 50 && tm.yaw_rate_dcdeg == 123,
          "canonical TELEMETRY attitude fields");
    CHECK(tm.suspension_dmm[0] == 600 && tm.suspension_dmm[1] == 601 && tm.suspension_dmm[2] == 598 &&
          tm.suspension_dmm[3] == 602, "canonical TELEMETRY suspension");
    CHECK(tm.battery_mv == 12400 && tm.temperature_cdeg == 2550 && tm.humidity_cpct == 5560 && tm.gas_dppm == 123,
          "canonical TELEMETRY env");
    CHECK(tm.wheel_rpm[0] == 10 && tm.wheel_rpm[1] == -10 && tm.wheel_rpm[2] == 10 && tm.wheel_rpm[3] == -10 &&
          tm.mode == 1 && tm.fault_flags == 0 && tm.link_rssi_dbm == 0 && tm.reserved == 0, "canonical TELEMETRY rest");
    CHECK(pb_encode_telemetry(2, &tm, out, sizeof(out)) == 46 && hex_eq(out, 46, vectors[2]),
          "canonical TELEMETRY re-encodes identically");

    pb_command_t cmd;
    CHECK(pb_decode_command(&frames[3], &cmd), "canonical COMMAND decode");
    CHECK(cmd.mode_target == 1 && cmd.command_flags == 1 && cmd.linear_mmps == 500 && cmd.angular_mrps == -250 &&
          cmd.pitch_cdeg == 200 && cmd.roll_cdeg == -150 && cmd.suspension_dmm[0] == 600 &&
          cmd.suspension_dmm[1] == 650 && cmd.suspension_dmm[2] == 550 && cmd.suspension_dmm[3] == 600,
          "canonical COMMAND fields");
    CHECK(pb_encode_command(7, &cmd, out, sizeof(out)) == 26 && hex_eq(out, 26, vectors[3]),
          "canonical COMMAND re-encodes identically");

    pb_ack_t ack;
    CHECK(pb_decode_ack(&frames[4], &ack) && ack.acked_seq == 7 && ack.status == 0 && ack.detail == 0,
          "canonical ACK fields");
    CHECK(pb_encode_ack(3, &ack, out, sizeof(out)) == 11 && hex_eq(out, 11, vectors[4]),
          "canonical ACK re-encodes identically");

    pb_event_t ev;
    CHECK(pb_decode_event(&frames[5], &ev) && ev.level == 2 && ev.code == 1 && ev.value == 8500,
          "canonical EVENT fields");
    CHECK(pb_encode_event(4, &ev, out, sizeof(out)) == 15 && hex_eq(out, 15, vectors[5]),
          "canonical EVENT re-encodes identically");
}

static void test_parser_byte_by_byte(void)
{
    uint8_t stream[600];
    size_t total = 0;
    uint8_t f1[PB_MAX_FRAME_LEN], f2[PB_MAX_FRAME_LEN];
    const pb_hello_t h = {1, 1, 0, 3, 0, 0x1F, 128};
    const pb_heartbeat_t hb = {300};
    const pb_command_t cmd = golden_command();
    const pb_ack_t ack = {3, 2, 0};
    const pb_event_t ev = {2, 0x0004, -5000};
    const pb_telemetry_t tm = golden_telemetry();
    size_t n;
    n = pb_encode_hello(0, &h, f1, sizeof(f1)); CHECK(n == 16, "hello n"); memcpy(stream + total, f1, n); total += n;
    n = pb_encode_heartbeat(1, &hb, f2, sizeof(f2)); memcpy(stream + total, f2, n); total += n;
    n = pb_encode_telemetry(2, &tm, f2, sizeof(f2)); memcpy(stream + total, f2, n); total += n;
    n = pb_encode_command(3, &cmd, f2, sizeof(f2)); memcpy(stream + total, f2, n); total += n;
    n = pb_encode_ack(4, &ack, f2, sizeof(f2)); memcpy(stream + total, f2, n); total += n;
    n = pb_encode_event(5, &ev, f2, sizeof(f2)); memcpy(stream + total, f2, n); total += n;
    CHECK(total == 16 + 12 + 46 + 26 + 11 + 15, "stream total=%u", (unsigned)total);

    pb_parser_t p;
    pb_parser_init(&p);
    int produced = 0;
    static const uint8_t expected_types[6] = {PB_MSG_HELLO, PB_MSG_HEARTBEAT, PB_MSG_TELEMETRY,
                                              PB_MSG_COMMAND, PB_MSG_ACK, PB_MSG_EVENT};
    for (size_t i = 0; i < total; ++i) {
        pb_frame_t f;
        const bool got = pb_parser_feed_byte(&p, stream[i], &f);
        if (got) {
            CHECK(produced < 6 && f.type == expected_types[produced], "byte-by-byte frame %d type=%u", produced, f.type);
            CHECK(f.seq == (uint8_t)produced, "byte-by-byte seq=%u", f.seq);
            produced++;
        } else {
            CHECK(i != total - 1, "last byte must complete frame");
        }
    }
    CHECK(produced == 6, "byte-by-byte produced=%d", produced);
    CHECK(p.frames_ok == 6 && p.frames_rejected == 0 && p.bytes_discarded == 0, "parser stats ok=%u rej=%u disc=%u",
          (unsigned)p.frames_ok, (unsigned)p.frames_rejected, (unsigned)p.bytes_discarded);
    CHECK(p.has_last_seq && p.last_seq == 5, "last_seq=%u", p.last_seq);

    /* Every possible 2-way split of the 46-byte TELEMETRY frame recovers. */
    n = pb_encode_telemetry(9, &tm, f2, sizeof(f2));
    for (size_t cut = 1; cut < n; ++cut) {
        pb_parser_t q;
        pb_parser_init(&q);
        pb_frame_t got;
        bool a = false, b = false;
        for (size_t i = 0; i < cut; ++i) a = pb_parser_feed_byte(&q, f2[i], &got) || a;
        for (size_t i = cut; i < n; ++i) b = pb_parser_feed_byte(&q, f2[i], &got) || b;
        if (!(b && !a && got.type == PB_MSG_TELEMETRY && got.seq == 9 && got.len == 38)) {
            CHECK(false, "split at %u failed", (unsigned)cut);
        }
    }
    CHECK(true, "all 45 split points checked");
}

typedef struct {
    uint8_t types[16];
    uint8_t seqs[16];
    uint8_t lens[16];
    uint8_t count;
} frame_log_t;

static void collect_frame(const pb_frame_t *f, void *ctx)
{
    frame_log_t *log = (frame_log_t *)ctx;
    if (log->count < 16) {
        log->types[log->count] = f->type;
        log->seqs[log->count] = f->seq;
        log->lens[log->count] = f->len;
    }
    log->count++;
}

static void test_parser_coalesced_and_noisy(void)
{
    uint8_t f_hello[PB_MAX_FRAME_LEN], f_tele[PB_MAX_FRAME_LEN], f_heart[PB_MAX_FRAME_LEN];
    const pb_hello_t h = {1, 1, 0, 3, 0, 0x1F, 128};
    const pb_telemetry_t tm = golden_telemetry();
    const pb_heartbeat_t hb = {300};
    const size_t nh = pb_encode_hello(0, &h, f_hello, sizeof(f_hello));
    const size_t nt = pb_encode_telemetry(2, &tm, f_tele, sizeof(f_tele));
    const size_t nb = pb_encode_heartbeat(7, &hb, f_heart, sizeof(f_heart));

    /* Coalesced frames in 3-byte chunks and one big chunk. */
    uint8_t stream[128];
    const size_t total = nh + nt + nb;
    memcpy(stream, f_hello, nh);
    memcpy(stream + nh, f_tele, nt);
    memcpy(stream + nh + nt, f_heart, nb);

    pb_parser_t p;
    pb_parser_init(&p);
    frame_log_t log;
    memset(&log, 0, sizeof(log));
    size_t got = 0;
    for (size_t off = 0; off < total; off += 3) {
        const size_t chunk = (total - off < 3) ? (total - off) : 3;
        got += pb_parser_feed(&p, stream + off, chunk, collect_frame, &log);
    }
    CHECK(got == 3 && log.count == 3, "coalesced chunks frames=%u", (unsigned)log.count);
    CHECK(log.types[0] == PB_MSG_HELLO && log.types[1] == PB_MSG_TELEMETRY && log.types[2] == PB_MSG_HEARTBEAT,
          "chunked order");
    CHECK(log.seqs[0] == 0 && log.seqs[1] == 2 && log.seqs[2] == 7, "chunked seqs");
    CHECK(p.frames_ok == 3 && p.frames_rejected == 0 && p.bytes_discarded == 0, "chunked stats");
    CHECK(pb_parser_feed(&p, stream, total, NULL, NULL) == 3, "single big chunk yields 3 frames");

    /* Garbage prefix, embedded false AA 55, and overlapping AA AA 55. */
    pb_parser_init(&p);
    memset(&log, 0, sizeof(log));
    const uint8_t garbage[] = {0x00, 0xFF, 0xAA, 0x00, 0xAA, 0x55, 0xAA, 0x13, 0x37, 0xAA};
    pb_parser_feed(&p, garbage, sizeof(garbage), collect_frame, &log);
    pb_parser_feed(&p, f_hello, nh, collect_frame, &log);
    /* A stray 0xAA immediately followed by the frame forms an overlapping
     * "AA AA 55" sequence: only the second AA starts the real preamble. */
    const uint8_t stray_aa = 0xAA;
    pb_parser_feed(&p, &stray_aa, 1, collect_frame, &log);
    pb_parser_feed(&p, f_tele, nt, collect_frame, &log);
    CHECK(log.count == 2, "garbage resync frames=%u", (unsigned)log.count);
    CHECK(log.types[0] == PB_MSG_HELLO && log.seqs[0] == 0, "first frame after garbage");
    CHECK(log.types[1] == PB_MSG_TELEMETRY && log.seqs[1] == 2, "second frame after overlapping preamble");
    CHECK(p.bytes_discarded >= (uint32_t)(sizeof(garbage) + 1), "discarded=%u", (unsigned)p.bytes_discarded);
    CHECK(p.frames_ok == 2, "ok=%u", (unsigned)p.frames_ok);
}

static void test_parser_rejects_bad_candidates(void)
{
    uint8_t good[PB_MAX_FRAME_LEN];
    const pb_heartbeat_t hb = {300};
    const size_t ng = pb_encode_heartbeat(42, &hb, good, sizeof(good));

    /* 1. corrupt CRC frame followed by a valid frame */
    {
        pb_parser_t p;
        pb_parser_init(&p);
        uint8_t bad[PB_MAX_FRAME_LEN];
        const pb_hello_t h = {1, 1, 0, 3, 0, 0x1F, 128};
        size_t nb = pb_encode_hello(1, &h, bad, sizeof(bad));
        bad[nb - 2] ^= 0x55u;
        uint8_t s[64];
        memcpy(s, bad, nb);
        memcpy(s + nb, good, ng);
        frame_log_t log; memset(&log, 0, sizeof(log));
        const size_t got = pb_parser_feed(&p, s, nb + ng, collect_frame, &log);
        CHECK(got == 1 && log.count == 1 && log.types[0] == PB_MSG_HEARTBEAT && log.seqs[0] == 42,
              "bad CRC + good frame: got=%u count=%u", (unsigned)got, (unsigned)log.count);
        CHECK(p.frames_rejected >= 1, "bad CRC counted rejected=%u", (unsigned)p.frames_rejected);
    }

    /* 2. wrong version, unknown type, bad LEN, LEN>128 — each followed by good frame */
    {
        const uint8_t payload8[8] = {1, 1, 0, 3, 0, 0x1F, 0, 0x80};
        const uint8_t payload17[17] = {0};
        uint8_t s[128];
        size_t total = 0;
        total += craft_frame(0x02, PB_MSG_HELLO, 1, 8, payload8, s + total);        /* bad version */
        total += craft_frame(0x01, 0x7F, 2, 8, payload8, s + total);              /* unknown type */
        total += craft_frame(0x01, PB_MSG_COMMAND, 3, 17, payload17, s + total);  /* wrong LEN for type */
        s[total++] = 0xAA; s[total++] = 0x55; s[total++] = 0x01; s[total++] = 0x04;
        s[total++] = 0x00; s[total++] = 0x81;                                   /* LEN=129 */
        total += craft_frame(0x01, PB_MSG_HELLO, 4, 8, payload8, s + total);      /* valid? payload has max_payload=0x80 -> full valid */
        pb_parser_t p;
        pb_parser_init(&p);
        frame_log_t log; memset(&log, 0, sizeof(log));
        const size_t got = pb_parser_feed(&p, s, total, collect_frame, &log);
        /* The crafted 8-byte HELLO with payload [1,1,1,0,0,0x1F,0,0x80] is a valid HELLO. */
        CHECK(got == 1, "bad candidates -> only valid frame, got=%u", (unsigned)got);
        CHECK(log.count == 1 && log.types[0] == PB_MSG_HELLO && log.seqs[0] == 4, "valid frame is craft HELLO seq 4");
        CHECK(p.frames_rejected >= 4, "rejected count=%u", (unsigned)p.frames_rejected);
    }

    /* 3. truncated frame (only 5 header bytes) directly followed by a valid frame */
    {
        uint8_t bad[PB_MAX_FRAME_LEN];
        const pb_command_t cmd = golden_command();
        const size_t nb = pb_encode_command(9, &cmd, bad, sizeof(bad));
        (void)nb;
        uint8_t s[128];
        memcpy(s, bad, 5); /* AA 55 01 04 seq, missing LEN */
        memcpy(s + 5, good, ng);
        pb_parser_t p;
        pb_parser_init(&p);
        frame_log_t log; memset(&log, 0, sizeof(log));
        const size_t got = pb_parser_feed(&p, s, 5 + ng, collect_frame, &log);
        /* Next byte (AA) lands in LEN position -> LEN=0xAA > 128 -> resync finds AA 55. */
        CHECK(got == 1 && log.count == 1 && log.types[0] == PB_MSG_HEARTBEAT && log.seqs[0] == 42,
              "truncated header resync got=%u", (unsigned)got);
        CHECK(p.frames_rejected >= 1, "truncated header counted rejected");
    }

    /* 4. valid frame whose payload contains AA 55 is delivered intact */
    {
        uint8_t payload[PB_COMMAND_LEN];
        memset(payload, 0, sizeof(payload));
        payload[0] = PB_MODE_IDLE;
        payload[10] = 0xAA;
        payload[11] = 0x55;
        payload[12] = 0xAA;
        payload[13] = 0x55;
        uint8_t frame[PB_MAX_FRAME_LEN];
        const size_t nf = build_frame(PB_MSG_COMMAND, 77, payload, PB_COMMAND_LEN, frame);
        pb_parser_t p;
        pb_parser_init(&p);
        frame_log_t log; memset(&log, 0, sizeof(log));
        const size_t got = pb_parser_feed(&p, frame, nf, collect_frame, &log);
        CHECK(got == 1 && log.count == 1 && log.seqs[0] == 77 && log.lens[0] == 18,
              "AA 55 inside payload does not break framing");
        CHECK(p.frames_rejected == 0 && p.bytes_discarded == 0, "no rejections for clean payload");
    }
}

/* ========================================================================== */
/* Control / safety tests                                                     */
/* ========================================================================== */
static ctrl_state_t make_ctrl(uint32_t t0)
{
    ctrl_state_t c;
    control_init(&c, t0);
    control_set_imu(&c, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, true);
    control_set_environment(&c, 25.0f, true, 50.0f, 50.0f, true, 11800u, true);
    const float h[4] = {60.0f, 60.0f, 60.0f, 60.0f};
    control_set_suspension_feedback(&c, h, true);
    return c;
}

static void tick_kick(ctrl_state_t *c, uint32_t t)
{
    control_tick(c, t);
    control_watchdog_kick(c, t);
}

static pb_command_t cmd_arm(uint8_t mode, int16_t linear, int16_t angular)
{
    pb_command_t cmd;
    memset(&cmd, 0, sizeof(cmd));
    cmd.mode_target = mode;
    cmd.command_flags = PB_CMD_FLAG_ARM;
    cmd.linear_mmps = linear;
    cmd.angular_mrps = angular;
    return cmd;
}

static void test_boot_defaults(void)
{
    ctrl_state_t c = make_ctrl(0);
    CHECK(c.mode == CTRL_MODE_IDLE && !c.armed && !c.estop_latched, "boot state IDLE/unarmed/not estop");
    tick_kick(&c, 0);
    CHECK(c.mode == CTRL_MODE_IDLE && !c.armed, "after tick still IDLE/unarmed");
    CHECK(c.fault_flags == 0, "fault_flags=0x%02X", c.fault_flags);
    for (int i = 0; i < 4; ++i) {
        CHECK(c.wheel_rpm_out[i] == 0 && c.susp_pwm[i] == 0, "boot output %d zero", i);
    }
    CHECK(approx(c.att.pitch_deg, 0.0f, 0.01f) && approx(c.att.roll_deg, 0.0f, 0.01f), "flat attitude");
    pb_telemetry_t t;
    control_fill_telemetry(&c, 0, &t);
    CHECK(t.mode == PB_MODE_IDLE && t.fault_flags == 0, "telemetry boot mode/fault");
}

static void test_unarmed_restrictions(void)
{
    ctrl_state_t c = make_ctrl(0);
    tick_kick(&c, 0);
    uint8_t detail = 0;

    /* Nonzero linear speed without arm -> INVALID, outputs stay zero. */
    pb_command_t cmd = cmd_arm(PB_MODE_MANUAL, 500, 0);
    cmd.command_flags = 0;
    pb_ack_status_t st = control_apply_command(&c, &cmd, 1, 5, &detail);
    CHECK(st == PB_ACK_INVALID && detail == PB_ACK_DETAIL_MOTION_UNARMED, "linear w/o arm -> INVALID/2 (st=%u detail=%u)",
          (unsigned)st, (unsigned)detail);
    CHECK(!c.armed, "not armed");
    tick_kick(&c, 5);
    for (int i = 0; i < 4; ++i) {
        CHECK(c.wheel_rpm_out[i] == 0 && c.susp_pwm[i] == 0, "unarmed output %d zero", i);
    }

    /* Nonzero suspension target without arm -> INVALID. */
    cmd = cmd_arm(PB_MODE_MANUAL, 0, 0);
    cmd.command_flags = 0;
    cmd.suspension_dmm[0] = 600;
    st = control_apply_command(&c, &cmd, 2, 10, &detail);
    CHECK(st == PB_ACK_INVALID && detail == PB_ACK_DETAIL_MOTION_UNARMED, "susp w/o arm -> INVALID/2");
    tick_kick(&c, 10);
    CHECK(c.susp_pwm[0] == 0 && !c.armed, "unarmed susp neutral");

    /* Zero-motion MANUAL without arm: accepted, mode set, disarmed. */
    cmd = cmd_arm(PB_MODE_MANUAL, 0, 0);
    cmd.command_flags = 0;
    st = control_apply_command(&c, &cmd, 3, 15, &detail);
    CHECK(st == PB_ACK_OK && detail == 0 && !c.armed && c.mode == CTRL_MODE_MANUAL, "MANUAL unarmed zero -> OK");
    tick_kick(&c, 15);
    CHECK(c.wheel_rpm_out[0] == 0 && c.susp_pwm[0] == 0, "no output while unarmed MANUAL");

    /* Arbitrary angular-only motion without arm also rejected. */
    cmd = cmd_arm(PB_MODE_AUTO, 0, 500);
    cmd.command_flags = 0;
    st = control_apply_command(&c, &cmd, 4, 20, &detail);
    CHECK(st == PB_ACK_INVALID && detail == 2, "angular w/o arm -> INVALID/2");

    /* IDLE with arm bit + motion is still IDLE, disarmed, zero output. */
    cmd = cmd_arm(PB_MODE_IDLE, 500, 0);
    st = control_apply_command(&c, &cmd, 5, 25, &detail);
    CHECK(st == PB_ACK_OK && detail == 0 && c.mode == CTRL_MODE_IDLE && !c.armed, "IDLE wins over arm bit");
    tick_kick(&c, 25);
    CHECK(c.wheel_rpm_out[0] == 0 && c.susp_pwm[2] == 0, "IDLE outputs zero");

    /* Invalid mode target -> INVALID/1 */
    cmd = cmd_arm(7, 0, 0);
    st = control_apply_command(&c, &cmd, 6, 30, &detail);
    CHECK(st == PB_ACK_INVALID && detail == PB_ACK_DETAIL_BAD_MODE, "mode 7 -> INVALID/1");

    /* Arming, then a zero-flag command disarms immediately and zeroes outputs. */
    cmd = cmd_arm(PB_MODE_MANUAL, 500, 0);
    st = control_apply_command(&c, &cmd, 7, 35, &detail);
    CHECK(st == PB_ACK_OK && c.armed && c.mode == CTRL_MODE_MANUAL, "armed MANUAL");
    tick_kick(&c, 35);
    CHECK(c.wheel_rpm_out[0] == 80, "drives after arm: rpm0=%d", c.wheel_rpm_out[0]);
    cmd.command_flags = 0;
    cmd.linear_mmps = 0;
    st = control_apply_command(&c, &cmd, 8, 40, &detail);
    CHECK(st == PB_ACK_OK && !c.armed, "disarm on command without arm bit");
    tick_kick(&c, 40);
    CHECK(c.wheel_rpm_out[0] == 0, "outputs zero after disarm");
}

static void test_arm_clamps_kinematics_and_suspension(void)
{
    ctrl_state_t c = make_ctrl(0);
    tick_kick(&c, 0);
    const float h[4] = {70.0f, 70.0f, 70.0f, 70.0f};
    control_set_suspension_feedback(&c, h, true);

    pb_command_t cmd;
    memset(&cmd, 0, sizeof(cmd));
    cmd.mode_target = PB_MODE_MANUAL;
    cmd.command_flags = PB_CMD_FLAG_ARM;
    cmd.linear_mmps = 5000;      /* clamp to +1.500 m/s */
    cmd.angular_mrps = -3000;    /* clamp to -2.000 rad/s */
    cmd.pitch_cdeg = 5000;       /* clamp to +30.00 deg */
    cmd.roll_cdeg = -5000;       /* clamp to -30.00 deg */
    cmd.suspension_dmm[0] = 100;  /* 10.0 mm -> 20.0 mm */
    cmd.suspension_dmm[1] = 600;  /* 60.0 mm */
    cmd.suspension_dmm[2] = 1500; /* 150.0 mm -> 120.0 mm */
    cmd.suspension_dmm[3] = 0;    /* hold current 70.0 mm */
    uint8_t detail = 99;
    const pb_ack_status_t st = control_apply_command(&c, &cmd, 7, 5, &detail);
    CHECK(st == PB_ACK_OK && detail == 0, "arm+clamp ACK OK detail=%u", (unsigned)detail);
    CHECK(c.armed && c.mode == CTRL_MODE_MANUAL, "armed");
    CHECK(approx(c.linear_cmd_mps, 1.5f, 1e-5f), "linear clamp 1.5 got %.4f", c.linear_cmd_mps);
    CHECK(approx(c.angular_cmd_rps, -2.0f, 1e-5f), "angular clamp -2.0 got %.4f", c.angular_cmd_rps);
    CHECK(approx(c.pitch_target_deg, 30.0f, 1e-4f), "pitch target clamp +30 got %.3f", c.pitch_target_deg);
    CHECK(approx(c.roll_target_deg, -30.0f, 1e-4f), "roll target clamp -30 got %.3f", c.roll_target_deg);
    CHECK(approx(c.susp_target_mm[0], 20.0f, 1e-4f), "susp low clamp 20 got %.2f", c.susp_target_mm[0]);
    CHECK(approx(c.susp_target_mm[1], 60.0f, 1e-4f), "susp mid 60 got %.2f", c.susp_target_mm[1]);
    CHECK(approx(c.susp_target_mm[2], 120.0f, 1e-4f), "susp high clamp 120 got %.2f", c.susp_target_mm[2]);
    CHECK(approx(c.susp_target_mm[3], 70.0f, 1e-4f), "susp zero -> hold 70 got %.2f", c.susp_target_mm[3]);

    tick_kick(&c, 5);
    /* K = 30/(pi*0.060) = 159.15494 rpm per m/s; half track = 0.16 m */
    CHECK(c.wheel_rpm_out[0] == 290 && c.wheel_rpm_out[1] == 188 &&
          c.wheel_rpm_out[2] == 290 && c.wheel_rpm_out[3] == 188,
          "wheel rpm %d %d %d %d (expect 290 188 290 188)",
          c.wheel_rpm_out[0], c.wheel_rpm_out[1], c.wheel_rpm_out[2], c.wheel_rpm_out[3]);
    CHECK(c.susp_pwm[0] < 0 && c.susp_pwm[0] >= -1000, "susp FL target below height -> negative pwm=%d", (int)c.susp_pwm[0]);
    CHECK(c.susp_pwm[1] < 0, "susp FR negative pwm=%d", (int)c.susp_pwm[1]);
    CHECK(c.susp_pwm[2] > 0 && c.susp_pwm[2] <= 1000, "susp RL positive pwm=%d", (int)c.susp_pwm[2]);
    CHECK(c.susp_pwm[3] == 0, "susp RR on target -> pwm=%d", (int)c.susp_pwm[3]);

    /* Pure forward 0.5 m/s */
    cmd = cmd_arm(PB_MODE_MANUAL, 500, 0);
    CHECK(control_apply_command(&c, &cmd, 8, 10, &detail) == PB_ACK_OK, "apply forward");
    tick_kick(&c, 10);
    CHECK(c.wheel_rpm_out[0] == 80 && c.wheel_rpm_out[1] == 80 && c.wheel_rpm_out[2] == 80 && c.wheel_rpm_out[3] == 80,
          "0.5 m/s -> 80 rpm each: %d %d %d %d", c.wheel_rpm_out[0], c.wheel_rpm_out[1], c.wheel_rpm_out[2], c.wheel_rpm_out[3]);

    /* Pure rotation +0.5 rad/s: left negative, right positive (-12.73 -> -13, +13 rpm) */
    cmd = cmd_arm(PB_MODE_MANUAL, 0, 500);
    CHECK(control_apply_command(&c, &cmd, 9, 15, &detail) == PB_ACK_OK, "apply spin");
    tick_kick(&c, 15);
    CHECK(c.wheel_rpm_out[0] == -13 && c.wheel_rpm_out[1] == 13 && c.wheel_rpm_out[2] == -13 && c.wheel_rpm_out[3] == 13,
          "+0.5 rad/s -> -13 +13 -13 +13: got %d %d %d %d",
          c.wheel_rpm_out[0], c.wheel_rpm_out[1], c.wheel_rpm_out[2], c.wheel_rpm_out[3]);

    /* Reverse with rotation: linear -0.5, angular +0.5 -> left -92, right -67 */
    cmd = cmd_arm(PB_MODE_MANUAL, -500, 500);
    CHECK(control_apply_command(&c, &cmd, 10, 20, &detail) == PB_ACK_OK, "apply reverse spin");
    tick_kick(&c, 20);
    CHECK(c.wheel_rpm_out[0] == -92 && c.wheel_rpm_out[1] == -67 && c.wheel_rpm_out[2] == -92 && c.wheel_rpm_out[3] == -67,
          "-0.5,+0.5 -> -92 -67 -92 -67: got %d %d %d %d",
          c.wheel_rpm_out[0], c.wheel_rpm_out[1], c.wheel_rpm_out[2], c.wheel_rpm_out[3]);

    /* Lower limits: linear -5000/-1500 boundary, angular +3000/+2000, pitch/roll boundary 3000 */
    cmd = cmd_arm(PB_MODE_AUTO, -5000, 3000);
    cmd.pitch_cdeg = -3000;
    cmd.roll_cdeg = 3000;
    cmd.suspension_dmm[0] = 200;  /* 20.0 mm boundary */
    cmd.suspension_dmm[1] = 1200; /* 120.0 mm boundary */
    cmd.command_flags = PB_CMD_FLAG_ARM | 0xF8u; /* reserved flag bits must be ignored */
    CHECK(control_apply_command(&c, &cmd, 11, 25, &detail) == PB_ACK_OK, "AUTO arm lower limits");
    CHECK(c.mode == CTRL_MODE_AUTO && c.armed, "AUTO mode armed");
    CHECK(approx(c.linear_cmd_mps, -1.5f, 1e-5f) && approx(c.angular_cmd_rps, 2.0f, 1e-5f), "negative clamps");
    CHECK(approx(c.pitch_target_deg, -30.0f, 1e-4f) && approx(c.roll_target_deg, 30.0f, 1e-4f), "pitch/roll clamps");
    CHECK(approx(c.susp_target_mm[0], 20.0f, 1e-4f) && approx(c.susp_target_mm[1], 120.0f, 1e-4f),
          "inclusive boundaries 20/120: %.2f %.2f", c.susp_target_mm[0], c.susp_target_mm[1]);
    tick_kick(&c, 25);
    /* linear -1.5, angular +2.0: vL=-1.82 -> -289.66 -> -290; vR=-1.18 -> -187.80 -> -188 */
    CHECK(c.wheel_rpm_out[0] == -290 && c.wheel_rpm_out[1] == -188 && c.wheel_rpm_out[2] == -290 && c.wheel_rpm_out[3] == -188,
          "angular 2.0 reverse rpm: %d %d %d %d", c.wheel_rpm_out[0], c.wheel_rpm_out[1], c.wheel_rpm_out[2], c.wheel_rpm_out[3]);

    /* Exact unbounded values through the pure kinematics function */
    float rpm[4];
    control_diff_kinematics(0.5f, 0.0f, CTRL_WHEEL_RADIUS_M, CTRL_TRACK_WIDTH_M, rpm);
    CHECK(approx(rpm[0], 79.57747f, 0.01f) && approx(rpm[1], 79.57747f, 0.01f) &&
          approx(rpm[2], 79.57747f, 0.01f) && approx(rpm[3], 79.57747f, 0.01f), "pure kinematics forward %.4f", rpm[0]);
    control_diff_kinematics(0.75f, 0.5f, CTRL_WHEEL_RADIUS_M, CTRL_TRACK_WIDTH_M, rpm);
    CHECK(approx(rpm[0], 106.6338f, 0.01f) && approx(rpm[2], 106.6338f, 0.01f) &&
          approx(rpm[1], 132.0986f, 0.01f) && approx(rpm[3], 132.0986f, 0.01f),
          "pure kinematics 0.75/0.5: %.4f %.4f %.4f %.4f", rpm[0], rpm[1], rpm[2], rpm[3]);
    control_diff_kinematics(0.0f, 0.5f, CTRL_WHEEL_RADIUS_M, CTRL_TRACK_WIDTH_M, rpm);
    CHECK(approx(rpm[0], -12.7324f, 0.01f) && approx(rpm[1], 12.7324f, 0.01f), "pure kinematics spin %.4f %.4f", rpm[0], rpm[1]);

    /* New geometry constants: radius 60 mm, track 320 mm, wheelbase 360 mm,
     * suspension travel 20..120 mm with 70 mm mid-stroke. */
    CHECK(approx(CTRL_WHEEL_RADIUS_M, 0.060f, 1e-6f) && approx(CTRL_TRACK_WIDTH_M, 0.320f, 1e-6f) &&
          approx(CTRL_WHEELBASE_M, 0.360f, 1e-6f), "geometry constants r=%.3f track=%.3f wheelbase=%.3f",
          CTRL_WHEEL_RADIUS_M, CTRL_TRACK_WIDTH_M, CTRL_WHEELBASE_M);
    CHECK(approx(CTRL_SUSP_MIN_MM, 20.0f, 1e-4f) && approx(CTRL_SUSP_MAX_MM, 120.0f, 1e-4f) &&
          approx(CTRL_SUSP_HOLD_DEFAULT_MM, 70.0f, 1e-4f), "suspension 20..120, mid 70");
}

static void test_contact_trip(void)
{
    ctrl_state_t c = make_ctrl(0);
    uint8_t detail = 0;
    pb_command_t arm = cmd_arm(PB_MODE_MANUAL, 300, 0);
    pb_command_t clear = {0};
    clear.mode_target = PB_MODE_IDLE;
    clear.command_flags = PB_CMD_FLAG_CLEAR_ESTOP;
    CHECK(control_apply_command(&c, &arm, 1, 0, &detail) == PB_ACK_OK, "arm");
    control_contacts(&c, false);
    CHECK(c.estop_latched && !c.armed, "open contact");
    CHECK(control_apply_command(&c, &clear, 2, 1, &detail) == PB_ACK_ESTOP_ACTIVE, "open");
    control_contacts(&c, true);
    CHECK(c.estop_latched && !c.armed, "no auto resume");
    arm.command_flags |= PB_CMD_FLAG_CLEAR_ESTOP;
    CHECK(control_apply_command(&c, &arm, 3, 2, &detail) == PB_ACK_ESTOP_ACTIVE, "separate reset");
    CHECK(control_apply_command(&c, &clear, 4, 3, &detail) == PB_ACK_OK, "reset");
    CHECK(!c.estop_latched && !c.armed, "idle");
}

static void test_estop_priority(void)
{
    ctrl_state_t c = make_ctrl(0);
    uint8_t detail = 0;
    pb_command_t cmd = cmd_arm(PB_MODE_MANUAL, 500, 0);
    CHECK(control_apply_command(&c, &cmd, 1, 0, &detail) == PB_ACK_OK, "arm");
    tick_kick(&c, 0);
    CHECK(c.wheel_rpm_out[0] == 80, "moving before estop");

    /* ESTOP wins even when sent with arm + clear_estop + clear_faults + motion. */
    pb_command_t estop = cmd_arm(PB_MODE_ESTOP, 500, 500);
    estop.command_flags = PB_CMD_FLAG_ARM | PB_CMD_FLAG_CLEAR_ESTOP | PB_CMD_FLAG_CLEAR_FAULTS;
    estop.suspension_dmm[0] = 800;
    pb_ack_status_t st = control_apply_command(&c, &estop, 2, 5, &detail);
    CHECK(st == PB_ACK_OK && detail == 0, "ESTOP command ACK OK (got %u detail %u)", (unsigned)st, (unsigned)detail);
    CHECK(c.mode == CTRL_MODE_ESTOP && c.estop_latched && !c.armed, "ESTOP latched+disarmed");
    tick_kick(&c, 5);
    for (int i = 0; i < 4; ++i) {
        CHECK(c.wheel_rpm_out[i] == 0 && c.susp_pwm[i] == 0, "ESTOP output %d zero", i);
    }
    ctrl_event_t ev;
    bool found = false;
    while (control_pop_event(&c, &ev)) {
        if (ev.level == 2 && ev.code == PB_EVT_ESTOP && ev.value == 0) {
            found = true;
        }
    }
    CHECK(found, "ESTOP event level=2 code=0x0005 value=0");

    /* Non-ESTOP command while latched is rejected with ESTOP_ACTIVE and no motion. */
    cmd = cmd_arm(PB_MODE_MANUAL, 500, 0);
    st = control_apply_command(&c, &cmd, 3, 10, &detail);
    CHECK(st == PB_ACK_ESTOP_ACTIVE && detail == 0, "non-ESTOP while latched -> ESTOP_ACTIVE (st=%u)", (unsigned)st);
    CHECK(!c.armed && c.mode == CTRL_MODE_ESTOP, "remains ESTOP");
    tick_kick(&c, 10);
    CHECK(c.wheel_rpm_out[0] == 0, "no speed while ESTOP");
    CHECK(c.fault_flags == 0, "ESTOP latch is not a fault flag");

    /* ESTOP target again, even with clear_estop, keeps ESTOP latched. */
    estop.command_flags = PB_CMD_FLAG_CLEAR_ESTOP | PB_CMD_FLAG_ARM;
    st = control_apply_command(&c, &estop, 4, 15, &detail);
    CHECK(st == PB_ACK_OK && c.estop_latched && c.mode == CTRL_MODE_ESTOP, "ESTOP priority over clear_estop");

    /* clear_estop without arm: leaves ESTOP, still disarmed, zero output. */
    cmd = cmd_arm(PB_MODE_MANUAL, 500, 0);
    cmd.command_flags = PB_CMD_FLAG_CLEAR_ESTOP;
    st = control_apply_command(&c, &cmd, 5, 20, &detail);
    CHECK(st == PB_ACK_INVALID && detail == PB_ACK_DETAIL_MOTION_UNARMED, "clear_estop + motion w/o arm -> INVALID/2");
    CHECK(!c.estop_latched && !c.armed && c.mode == CTRL_MODE_MANUAL, "estop cleared, still unarmed");
    tick_kick(&c, 20);
    CHECK(c.wheel_rpm_out[0] == 0, "zero after clear_estop without arm");
    pb_command_t rearm = cmd_arm(PB_MODE_MANUAL, 500, 0);
    st = control_apply_command(&c, &rearm, 6, 25, &detail);
    CHECK(st == PB_ACK_OK && c.armed, "re-arm after estop cleared");
    tick_kick(&c, 25);
    CHECK(c.wheel_rpm_out[0] == 80, "motion resumes after re-arm");

    /* clear_estop + arm in a single COMMAND also recovers. */
    st = control_apply_command(&c, &estop, 7, 30, &detail);
    CHECK(st == PB_ACK_OK && c.estop_latched, "second ESTOP latched");
    cmd = cmd_arm(PB_MODE_AUTO, 500, 0);
    cmd.command_flags = PB_CMD_FLAG_ARM | PB_CMD_FLAG_CLEAR_ESTOP;
    st = control_apply_command(&c, &cmd, 8, 35, &detail);
    CHECK(st == PB_ACK_OK && !c.estop_latched && c.armed && c.mode == CTRL_MODE_AUTO, "clear_estop+arm same command");
    tick_kick(&c, 35);
    CHECK(c.wheel_rpm_out[0] == 80, "motion after clear_estop+arm");
}

static void test_link_timeout_and_rearm(void)
{
    ctrl_state_t c = make_ctrl(0);
    uint8_t detail = 0;
    pb_command_t cmd = cmd_arm(PB_MODE_MANUAL, 500, 0);
    CHECK(control_apply_command(&c, &cmd, 1, 0, &detail) == PB_ACK_OK, "arm at t=0");
    tick_kick(&c, 0);
    CHECK(c.wheel_rpm_out[0] == 80 && c.armed, "driving at t=0");

    uint32_t t = 0;
    for (int i = 0; i < 100; ++i) { /* t = 5 .. 500 ms */
        t += 5;
        tick_kick(&c, t);
    }
    CHECK(t == 500 && c.armed && c.wheel_rpm_out[0] == 80 && !(c.fault_flags & CTRL_FAULT_LINK_TIMEOUT),
          "at exactly 500 ms (not >500) still armed, fault=0x%02X", c.fault_flags);
    t = 505;
    tick_kick(&c, t);
    CHECK(!c.armed && c.mode == CTRL_MODE_IDLE, "timeout at 505 ms -> IDLE unarmed");
    CHECK((c.fault_flags & CTRL_FAULT_LINK_TIMEOUT) != 0, "LINK_TIMEOUT bit4 set");
    CHECK(c.command_timeouts == 1u, "command_timeouts=%u", (unsigned)c.command_timeouts);
    for (int i = 0; i < 4; ++i) {
        CHECK(c.wheel_rpm_out[i] == 0 && c.susp_pwm[i] == 0, "timeout output %d zero", i);
    }
    ctrl_event_t ev;
    CHECK(control_pop_event(&c, &ev) && ev.level == PB_EVT_LEVEL_WARNING && ev.code == PB_EVT_LINK_TIMEOUT &&
          ev.value == 505, "LINK_TIMEOUT event level=1 code=4 value=505 (got level=%u code=0x%X value=%d)",
          (unsigned)ev.level, (unsigned)ev.code, (int)ev.value);
    CHECK(!control_pop_event(&c, &ev), "no extra event on first timeout");

    /* While the link stays silent, timeout does not retrigger/emit again. */
    for (uint32_t tt = 510; tt <= 800; tt += 5) {
        tick_kick(&c, tt);
    }
    CHECK(c.command_timeouts == 1u && !control_pop_event(&c, &ev), "timeout stays single-shot");
    CHECK(!c.armed && c.mode == CTRL_MODE_IDLE && c.wheel_rpm_out[0] == 0, "stays stopped");

    /* MANUAL without arm after timeout: link timer restarts, still disarmed, zero
     * output; the latched LINK_TIMEOUT fault remains until clear_faults. */
    pb_command_t noarm = cmd_arm(PB_MODE_MANUAL, 0, 0);
    noarm.command_flags = 0;
    pb_ack_status_t st = control_apply_command(&c, &noarm, 2, 805, &detail);
    CHECK(st == PB_ACK_OK && !c.armed && c.mode == CTRL_MODE_MANUAL, "unarmed command after timeout accepted, disarmed");
    CHECK((c.fault_flags & CTRL_FAULT_LINK_TIMEOUT) != 0, "LINK_TIMEOUT stays latched until clear_faults");
    tick_kick(&c, 805);
    CHECK(c.wheel_rpm_out[0] == 0, "no motion without arm bit");

    /* Arming with only the arm bit is refused (FAULT, detail=fault mask). */
    cmd = cmd_arm(PB_MODE_AUTO, 500, 0);
    st = control_apply_command(&c, &cmd, 3, 810, &detail);
    CHECK(st == PB_ACK_FAULT && (detail & PB_FAULT_LINK_TIMEOUT) != 0 && !c.armed,
          "arm without clear_faults refused (st=%u detail=0x%02X)", (unsigned)st, (unsigned)detail);
    tick_kick(&c, 810);
    CHECK(c.wheel_rpm_out[0] == 0, "still stopped");

    /* Re-enable: clear_faults + arm (clear_faults alone would leave it unarmed). */
    cmd.command_flags = PB_CMD_FLAG_ARM | PB_CMD_FLAG_CLEAR_FAULTS;
    st = control_apply_command(&c, &cmd, 4, 815, &detail);
    CHECK(st == PB_ACK_OK && detail == 0 && c.armed && c.mode == CTRL_MODE_AUTO && c.fault_flags == 0,
          "re-armed by clear_faults+arm (st=%u fault=0x%02X)", (unsigned)st, c.fault_flags);
    tick_kick(&c, 815);
    CHECK(c.wheel_rpm_out[0] == 80, "motion resumes after re-arm");

    /* A second timeout after a fresh COMMAND is detected again (timer restarted). */
    tick_kick(&c, 815 + 501);
    CHECK(!c.armed && c.command_timeouts == 2u && (c.fault_flags & CTRL_FAULT_LINK_TIMEOUT) != 0,
          "second timeout detected: count=%u fault=0x%02X", (unsigned)c.command_timeouts, c.fault_flags);

    /* clear_faults + arm in the same COMMAND also re-enables after timeout. */
    st = control_apply_command(&c, &cmd, 5, 1400, &detail);
    CHECK(st == PB_ACK_OK && c.armed && c.fault_flags == 0, "clear_faults+arm after second timeout");
    tick_kick(&c, 1400);
    CHECK(c.wheel_rpm_out[0] == 80, "driving again");

    /* If motion had been unarmed at t0, timeout still zeroes targets; re-arm required. */
    ctrl_state_t c2 = make_ctrl(0);
    const uint32_t t0 = 1000;
    control_init(&c2, t0);
    control_set_imu(&c2, 0, 0, 1, 0, 0, 0, true);
    control_set_environment(&c2, 25, true, 50, 50, true, 11800, true);
    const float h[4] = {60, 60, 60, 60};
    control_set_suspension_feedback(&c2, h, true);
    CHECK(control_apply_command(&c2, &cmd, 6, t0, &detail) == PB_ACK_OK, "arm c2");
    tick_kick(&c2, t0);
    CHECK(c2.wheel_rpm_out[0] == 80, "c2 driving");
    tick_kick(&c2, t0 + 501);
    CHECK(!c2.armed && c2.mode == CTRL_MODE_IDLE && c2.wheel_rpm_out[0] == 0, "c2 timeout after 501 ms");
    /* No COMMAND at all before ever receiving one: no link timeout. */
    ctrl_state_t c3 = make_ctrl(0);
    for (uint32_t tt = 0; tt <= 3000; tt += 5) {
        tick_kick(&c3, tt);
    }
    CHECK(c3.fault_flags == 0 && c3.command_timeouts == 0u, "no timeout before first COMMAND (fault=0x%02X)", c3.fault_flags);
}

static bool pop_event_of_code(ctrl_state_t *c, uint16_t code, ctrl_event_t *out)
{
    ctrl_event_t ev;
    bool found = false;
    while (control_pop_event(c, &ev)) {
        if (ev.code == code && !found) {
            *out = ev;
            found = true;
        }
    }
    return found;
}

static void test_environment_and_tilt_faults(void)
{
    uint8_t detail = 0;
    ctrl_event_t ev;

    /* ---- over-temperature: trip while driving, block arm, clear_faults re-latches ---- */
    ctrl_state_t c = make_ctrl(0);
    pb_command_t cmd = cmd_arm(PB_MODE_MANUAL, 500, 0);
    CHECK(control_apply_command(&c, &cmd, 1, 0, &detail) == PB_ACK_OK, "arm");
    tick_kick(&c, 0);
    CHECK(c.wheel_rpm_out[0] == 80, "driving");
    control_set_environment(&c, 75.0f, true, 50.0f, 50.0f, true, 11800u, true);
    tick_kick(&c, 5);
    CHECK(!c.armed && c.mode == CTRL_MODE_IDLE && c.wheel_rpm_out[0] == 0, "overtemp trips safe stop");
    CHECK((c.fault_flags & CTRL_FAULT_OVER_TEMP) != 0, "OVER_TEMP bit2 set (fault=0x%02X)", c.fault_flags);
    CHECK(pop_event_of_code(&c, PB_EVT_OVER_TEMP, &ev) && ev.level == PB_EVT_LEVEL_ERROR && ev.value == 7500,
          "OVER_TEMP event level=2 value=7500 (got %d)", (int)ev.value);

    cmd = cmd_arm(PB_MODE_MANUAL, 0, 0);
    pb_ack_status_t st = control_apply_command(&c, &cmd, 2, 10, &detail);
    CHECK(st == PB_ACK_FAULT && !c.armed, "arm refused while hot: st=%u", (unsigned)st);
    CHECK(detail == (uint8_t)(c.fault_flags & CTRL_FAULT_BLOCKING_MASK) && (detail & PB_FAULT_OVER_TEMP) != 0,
          "ACK FAULT detail=fault mask (detail=0x%02X)", (unsigned)detail);

    /* clear_faults while still hot: gate re-latches on the same sensor reading. */
    cmd.command_flags = PB_CMD_FLAG_ARM | PB_CMD_FLAG_CLEAR_FAULTS;
    st = control_apply_command(&c, &cmd, 3, 15, &detail);
    CHECK(st == PB_ACK_FAULT && (detail & PB_FAULT_OVER_TEMP) != 0 && !c.armed,
          "clear_faults cannot bypass live overtemp (st=%u detail=0x%02X)", (unsigned)st, (unsigned)detail);
    CHECK(c.fault_flags == CTRL_FAULT_OVER_TEMP, "fault re-latched only overtemp (0x%02X)", c.fault_flags);

    /* Cool down + clear_faults + arm: recovers. */
    control_set_environment(&c, 30.0f, true, 50.0f, 50.0f, true, 11800u, true);
    st = control_apply_command(&c, &cmd, 4, 20, &detail);
    CHECK(st == PB_ACK_OK && detail == 0 && c.armed && c.fault_flags == 0, "cool + clear_faults + arm recovers");

    /* Boundary: 70.00 C is NOT above the 70.0 C limit. */
    ctrl_state_t cb = make_ctrl(0);
    tick_kick(&cb, 0);
    control_set_environment(&cb, 70.0f, true, 50.0f, 50.0f, true, 11800u, true);
    tick_kick(&cb, 5);
    CHECK((cb.fault_flags & CTRL_FAULT_OVER_TEMP) == 0, "70.0C boundary not latched");

    /* ---- gas: > 1000.0 ppm ---- */
    ctrl_state_t g = make_ctrl(0);
    cmd = cmd_arm(PB_MODE_MANUAL, 500, 0);
    CHECK(control_apply_command(&g, &cmd, 1, 0, &detail) == PB_ACK_OK, "arm gas case");
    tick_kick(&g, 0);
    control_set_environment(&g, 25.0f, true, 50.0f, 1500.0f, true, 11800u, true);
    tick_kick(&g, 5);
    CHECK(!g.armed && g.mode == CTRL_MODE_IDLE && g.wheel_rpm_out[0] == 0, "gas trips safe stop");
    CHECK((g.fault_flags & CTRL_FAULT_GAS) != 0, "GAS bit3 set fault=0x%02X", g.fault_flags);
    CHECK(pop_event_of_code(&g, PB_EVT_GAS, &ev) && ev.level == PB_EVT_LEVEL_ERROR && ev.value == 15000,
          "GAS event level=2 value=15000 (got %d)", (int)ev.value);
    cmd = cmd_arm(PB_MODE_MANUAL, 0, 0);
    st = control_apply_command(&g, &cmd, 2, 10, &detail);
    CHECK(st == PB_ACK_FAULT && (detail & PB_FAULT_GAS) != 0, "gas blocks arming");
    control_set_environment(&g, 25.0f, true, 50.0f, 100.0f, true, 11800u, true);
    cmd.command_flags = PB_CMD_FLAG_ARM | PB_CMD_FLAG_CLEAR_FAULTS;
    st = control_apply_command(&g, &cmd, 3, 15, &detail);
    CHECK(st == PB_ACK_OK && g.armed && g.fault_flags == 0, "gas cleared");

    /* 1000.0 ppm boundary not latched */
    ctrl_state_t gb = make_ctrl(0);
    tick_kick(&gb, 0);
    control_set_environment(&gb, 25.0f, true, 50.0f, 1000.0f, true, 11800u, true);
    tick_kick(&gb, 5);
    CHECK((gb.fault_flags & CTRL_FAULT_GAS) == 0, "1000.0 ppm boundary not latched");

    /* ---- tilt: complementary filter converges, 30 deg limit trips ---- */
    ctrl_state_t ti = make_ctrl(0);
    cmd = cmd_arm(PB_MODE_MANUAL, 500, 0);
    CHECK(control_apply_command(&ti, &cmd, 1, 0, &detail) == PB_ACK_OK, "arm tilt case");
    tick_kick(&ti, 0);
    CHECK(ti.wheel_rpm_out[0] == 80, "tilt case driving");
    /* Nose-up 40 deg: ax = sin40, az = cos40 (body X forward, Z up) */
    control_set_imu(&ti, 0.64278761f, 0.0f, 0.76604444f, 0.0f, 0.0f, 0.0f, true);
    uint32_t t = 0;
    for (int i = 0; i < 300 && ti.armed; ++i) {
        t += 5;
        /* Keep the COMMAND link alive while the complementary filter converges
         * from 0 deg to 40 deg (~0.7 s to cross the 30 deg limit). */
        if (t == 250 || t == 500) {
            CHECK(control_apply_command(&ti, &cmd, (uint8_t)(10 + t / 250), t, &detail) == PB_ACK_OK,
                  "keep link alive during tilt convergence (t=%u)", (unsigned)t);
        }
        tick_kick(&ti, t);
    }
    CHECK(ti.att.pitch_deg > 30.0f, "filtered pitch > 30 deg (pitch=%.2f after %u ms)", ti.att.pitch_deg, (unsigned)t);
    CHECK(!ti.armed && ti.mode == CTRL_MODE_IDLE && ti.wheel_rpm_out[0] == 0, "tilt trips safe stop");
    CHECK((ti.fault_flags & CTRL_FAULT_TILT) != 0, "TILT bit5 set fault=0x%02X", ti.fault_flags);
    const bool got_tilt_ev = pop_event_of_code(&ti, PB_EVT_TILT, &ev);
    printf("  [tilt] tripped at t=%u ms, pitch=%.2f deg, tilted_event=%s value=%d\n",
           (unsigned)t, ti.att.pitch_deg, got_tilt_ev ? "yes" : "no", (int)ev.value);
    CHECK(got_tilt_ev && ev.level == PB_EVT_LEVEL_ERROR &&
          ev.value >= 3000 && ev.value <= 4000, "TILT event level=2 value in 3000..4000 (got %d)", (int)ev.value);
    cmd = cmd_arm(PB_MODE_MANUAL, 0, 0);
    st = control_apply_command(&ti, &cmd, 2, t + 5, &detail);
    CHECK(st == PB_ACK_FAULT && (detail & PB_FAULT_TILT) != 0, "tilt blocks arming while tilted");
    /* Level the robot: flat accel, filter decays back below 30 deg. */
    control_set_imu(&ti, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f, true);
    for (int i = 0; i < 400; ++i) {
        t += 5;
        tick_kick(&ti, t);
    }
    CHECK(pb_fabsf(ti.att.pitch_deg) < 2.0f, "pitch decays level (%.3f)", ti.att.pitch_deg);
    CHECK((ti.fault_flags & CTRL_FAULT_TILT) != 0, "TILT stays latched until clear_faults");
    cmd.command_flags = PB_CMD_FLAG_ARM | PB_CMD_FLAG_CLEAR_FAULTS;
    st = control_apply_command(&ti, &cmd, 3, t + 5, &detail);
    CHECK(st == PB_ACK_OK && ti.armed && ti.fault_flags == 0, "tilt cleared after levelling");

    /* ---- IMU invalid: fault bit0, blocks arm ---- */
    ctrl_state_t im = make_ctrl(0);
    tick_kick(&im, 0);
    control_set_imu(&im, 0, 0, 0, 0, 0, 0, false);
    tick_kick(&im, 5);
    CHECK((im.fault_flags & CTRL_FAULT_IMU) != 0, "IMU fault bit0 set (0x%02X)", im.fault_flags);
    cmd = cmd_arm(PB_MODE_MANUAL, 500, 0);
    st = control_apply_command(&im, &cmd, 2, 10, &detail);
    CHECK(st == PB_ACK_FAULT && (detail & PB_FAULT_IMU) != 0 && !im.armed, "IMU invalid blocks arm");
    control_set_imu(&im, 0, 0, 1, 0, 0, 0, true);
    cmd.command_flags = PB_CMD_FLAG_ARM | PB_CMD_FLAG_CLEAR_FAULTS;
    st = control_apply_command(&im, &cmd, 3, 15, &detail);
    CHECK(st == PB_ACK_OK && im.armed && im.fault_flags == 0, "IMU valid + clear_faults + arm recovers");
    tick_kick(&im, 15);
    CHECK(im.wheel_rpm_out[0] == 80, "motion after IMU recovery");

    /* ---- battery low: warning event only, no fault bit, no arm block, hysteresis ---- */
    ctrl_state_t b = make_ctrl(0);
    control_set_environment(&b, 25.0f, true, 50.0f, 50.0f, true, 9500u, true);
    tick_kick(&b, 0);
    CHECK(b.fault_flags == 0, "battery low sets no fault flag (0x%02X)", b.fault_flags);
    CHECK(pop_event_of_code(&b, PB_EVT_BATTERY_LOW, &ev) && ev.level == PB_EVT_LEVEL_WARNING && ev.value == 9500,
          "BATTERY_LOW warning value=9500 (level=%u value=%d)", (unsigned)ev.level, (int)ev.value);
    cmd = cmd_arm(PB_MODE_MANUAL, 500, 0);
    st = control_apply_command(&b, &cmd, 2, 5, &detail);
    CHECK(st == PB_ACK_OK && b.armed, "battery low does not block arming");
    tick_kick(&b, 5);
    CHECK(b.wheel_rpm_out[0] == 80, "still drives on low battery warning");
    tick_kick(&b, 10);
    CHECK(!pop_event_of_code(&b, PB_EVT_BATTERY_LOW, &ev), "no repeat event while latched low");
    control_set_environment(&b, 25.0f, true, 50.0f, 50.0f, true, 10600u, true);
    tick_kick(&b, 15);
    control_set_environment(&b, 25.0f, true, 50.0f, 50.0f, true, 9400u, true);
    tick_kick(&b, 20);
    CHECK(pop_event_of_code(&b, PB_EVT_BATTERY_LOW, &ev) && ev.value == 9400, "re-arms warning after hysteresis recovery");
}

static void test_watchdog_timeout_recovery(void)
{
    ctrl_state_t c = make_ctrl(0);
    uint8_t detail = 0;
    pb_command_t cmd = cmd_arm(PB_MODE_MANUAL, 500, 0);
    CHECK(control_apply_command(&c, &cmd, 1, 0, &detail) == PB_ACK_OK, "arm at t=0");
    tick_kick(&c, 0);
    CHECK(c.wheel_rpm_out[0] == 80, "driving");

    /* Normal operation with regular kicks and commands: no trip for 300 ms. */
    uint32_t t = 0;
    for (int i = 0; i < 60; ++i) {
        t += 5;
        if (t == 150 || t == 300) {
            CHECK(control_apply_command(&c, &cmd, (uint8_t)(2 + i), t, &detail) == PB_ACK_OK, "refresh cmd");
        }
        tick_kick(&c, t);
    }
    CHECK(t == 300 && c.armed && (c.fault_flags & CTRL_FAULT_WATCHDOG) == 0, "no watchdog trip while kicked (t=300)");

    /* Now the control task is serviced (ticks + fresh COMMANDs) but the watchdog
     * kick is withheld. Last kick was at t=300 -> trips at t=1305 (diff 1005 > 1000). */
    for (uint32_t tt = 305; tt <= 1305; tt += 5) {
        if (tt == 500 || tt == 700 || tt == 900 || tt == 1100 || tt == 1300) {
            CHECK(control_apply_command(&c, &cmd, (uint8_t)(tt / 100u), tt, &detail) == PB_ACK_OK, "keep link alive t=%u", (unsigned)tt);
        }
        control_tick(&c, tt); /* NO control_watchdog_kick */
    }
    t = 1305;
    CHECK(c.watchdog_trips == 1u, "watchdog_trips=%u", (unsigned)c.watchdog_trips);
    CHECK((c.fault_flags & CTRL_FAULT_WATCHDOG) != 0, "WATCHDOG bit6 set fault=0x%02X", c.fault_flags);
    CHECK((c.fault_flags & CTRL_FAULT_LINK_TIMEOUT) == 0, "link kept alive during watchdog test");
    CHECK(!c.armed && c.mode == CTRL_MODE_IDLE, "watchdog trips safe stop IDLE");
    CHECK(c.wheel_rpm_out[0] == 0 && c.susp_pwm[0] == 0, "watchdog zeroes outputs");

    /* Kicks resume: ticks work but the latched fault still blocks arming until clear_faults. */
    control_watchdog_kick(&c, t);
    cmd = cmd_arm(PB_MODE_MANUAL, 500, 0);
    pb_ack_status_t st = control_apply_command(&c, &cmd, 201, t + 5, &detail);
    CHECK(st == PB_ACK_FAULT && (detail & PB_FAULT_WATCHDOG) != 0 && !c.armed,
          "watchdog fault blocks arm until cleared (st=%u detail=0x%02X)", (unsigned)st, (unsigned)detail);
    tick_kick(&c, t + 5);
    CHECK(c.wheel_rpm_out[0] == 0 && c.watchdog_trips == 1u, "stays stopped, no retrigger");
    cmd.command_flags = PB_CMD_FLAG_ARM | PB_CMD_FLAG_CLEAR_FAULTS;
    st = control_apply_command(&c, &cmd, 202, t + 10, &detail);
    CHECK(st == PB_ACK_OK && detail == 0 && c.armed && c.fault_flags == 0, "clear_faults + arm recovers from watchdog");
    tick_kick(&c, t + 10);
    CHECK(c.wheel_rpm_out[0] == 80, "motion resumes after watchdog recovery");
}

static void test_suspension_feedback_invalid(void)
{
    ctrl_state_t c = make_ctrl(0);
    float h[4] = {60.0f, 60.0f, 60.0f, 60.0f};
    control_set_suspension_feedback(&c, h, false);
    pb_command_t cmd = cmd_arm(PB_MODE_MANUAL, 500, 0);
    cmd.suspension_dmm[0] = 800;
    uint8_t detail = 0;
    const pb_ack_status_t st = control_apply_command(&c, &cmd, 1, 0, &detail);
    CHECK(st == PB_ACK_OK && c.armed, "invalid suspension feedback does not block wheel arming");
    tick_kick(&c, 0);
    CHECK((c.fault_flags & CTRL_FAULT_SUSPENSION) != 0, "SUSPENSION bit7 set fault=0x%02X", c.fault_flags);
    for (int i = 0; i < 4; ++i) {
        CHECK(c.susp_pwm[i] == 0, "susp pwm %d neutral when feedback invalid", i);
    }
    CHECK(c.wheel_rpm_out[0] == 80 && c.wheel_rpm_out[1] == 80, "wheel drive unaffected (80 rpm)");
    /* Restore valid feedback + clear_faults: PID becomes active again. */
    control_set_suspension_feedback(&c, h, true);
    cmd.command_flags = PB_CMD_FLAG_ARM | PB_CMD_FLAG_CLEAR_FAULTS;
    CHECK(control_apply_command(&c, &cmd, 2, 5, &detail) == PB_ACK_OK, "clear_faults with valid feedback");
    tick_kick(&c, 5);
    CHECK(c.fault_flags == 0, "faults cleared (0x%02X)", c.fault_flags);
    CHECK(c.susp_pwm[0] > 0, "FL PID drives up toward 80 mm: pwm=%d", (int)c.susp_pwm[0]);
    CHECK(c.susp_pwm[1] == 0, "FR on target 60 mm -> pwm=%d", (int)c.susp_pwm[1]);
}

static void test_suspension_fault_latch_gates_actuator(void)
{
    ctrl_state_t c = make_ctrl(0);
    float h[4] = {60.0f, 60.0f, 60.0f, 60.0f};
    control_set_suspension_feedback(&c, h, true);
    pb_command_t cmd = cmd_arm(PB_MODE_MANUAL, 500, 0);
    cmd.suspension_dmm[0] = 800;
    uint8_t detail = 0;
    CHECK(control_apply_command(&c, &cmd, 1, 0, &detail) == PB_ACK_OK, "arm");
    tick_kick(&c, 0);
    CHECK(c.susp_pwm[0] > 0 && c.wheel_rpm_out[0] == 80, "driving before feedback failure");

    control_set_suspension_feedback(&c, h, false);
    tick_kick(&c, 5);
    CHECK((c.fault_flags & CTRL_FAULT_SUSPENSION) != 0, "SUSPENSION fault latched");
    for (int i = 0; i < 4; ++i) {
        CHECK(c.susp_pwm[i] == 0, "susp pwm %d neutral after fault", i);
    }
    CHECK(c.wheel_rpm_out[0] == 80 && c.armed, "wheels unaffected by suspension fault");

    /* Feedback returns before clear_faults: latched fault must keep the
     * suspension actuator disabled until the fault is explicitly cleared. */
    control_set_suspension_feedback(&c, h, true);
    tick_kick(&c, 10);
    CHECK((c.fault_flags & CTRL_FAULT_SUSPENSION) != 0, "SUSPENSION fault stays latched");
    for (int i = 0; i < 4; ++i) {
        CHECK(c.susp_pwm[i] == 0 && c.susp_eff_target_mm[i] == 0.0f,
              "latched fault keeps susp %d neutral", i);
    }
    CHECK(c.wheel_rpm_out[0] == 80, "wheels continue while suspension fault latched");

    cmd.command_flags = PB_CMD_FLAG_ARM | PB_CMD_FLAG_CLEAR_FAULTS;
    CHECK(control_apply_command(&c, &cmd, 2, 15, &detail) == PB_ACK_OK, "clear_faults + arm");
    CHECK(c.fault_flags == 0, "SUSPENSION fault cleared (0x%02X)", c.fault_flags);
    tick_kick(&c, 15);
    CHECK(c.susp_pwm[0] > 0, "suspension resumes after explicit clear (pwm=%d)", (int)c.susp_pwm[0]);
}

static void test_rev_g_height_interlock(void)
{
    ctrl_state_t c = make_ctrl(0);
    c.height_required = true;
    const float h[4] = {60.0f, 60.0f, 60.0f, 60.0f};
    pb_command_t cmd = cmd_arm(PB_MODE_MANUAL, 500, 0);
    uint8_t detail;
    CHECK(control_apply_command(&c, &cmd, 1, 0, &detail) == PB_ACK_OK, "arm");
    tick_kick(&c, 0);
    control_set_suspension_feedback(&c, h, false);
    tick_kick(&c, 5);
    CHECK(!c.armed && c.mode == CTRL_MODE_IDLE, "Rev G stops on feedback loss");
    for (unsigned i = 0; i < 4; ++i) {
        CHECK(c.wheel_rpm_out[i] == 0 && c.susp_pwm[i] == 0, "outputs stopped");
    }
    control_set_suspension_feedback(&c, h, true);
    CHECK(control_apply_command(&c, &cmd, 2, 10, &detail) == PB_ACK_FAULT, "explicit clear required");
    pb_command_t clear = {0};
    clear.command_flags = PB_CMD_FLAG_CLEAR_FAULTS;
    CHECK(control_apply_command(&c, &clear, 3, 15, &detail) == PB_ACK_OK && !c.armed, "clear in idle");
    CHECK(control_apply_command(&c, &cmd, 4, 20, &detail) == PB_ACK_OK, "manual restart");
    cmd.mode_target = 99;
    CHECK(control_apply_command(&c, &cmd, 5, 420, &detail) == PB_ACK_INVALID, "bad mode");
    tick_kick(&c, 525);
    CHECK(!c.armed && (c.fault_flags & CTRL_FAULT_LINK_TIMEOUT), "bad mode cannot refresh watchdog");
}

static void test_clear_faults_validation_and_relatch(void)
{
    uint8_t detail = 0;
    ctrl_state_t c = make_ctrl(0);
    pb_command_t cmd = cmd_arm(PB_MODE_MANUAL, 500, 0);
    CHECK(control_apply_command(&c, &cmd, 1, 0, &detail) == PB_ACK_OK, "arm");
    tick_kick(&c, 0);
    control_tick(&c, 1005); /* no watchdog kick and no COMMAND: both latches trip */
    CHECK((c.fault_flags & (CTRL_FAULT_WATCHDOG | CTRL_FAULT_LINK_TIMEOUT)) ==
          (CTRL_FAULT_WATCHDOG | CTRL_FAULT_LINK_TIMEOUT), "watchdog+link latched (0x%02X)", c.fault_flags);
    CHECK(!c.armed && c.mode == CTRL_MODE_IDLE, "safe stop");

    pb_command_t bad = {0};
    bad.mode_target = 7;
    bad.command_flags = PB_CMD_FLAG_CLEAR_FAULTS;
    CHECK(control_apply_command(&c, &bad, 2, 1010, &detail) == PB_ACK_INVALID &&
          detail == PB_ACK_DETAIL_BAD_MODE, "invalid mode rejected");
    CHECK((c.fault_flags & (CTRL_FAULT_WATCHDOG | CTRL_FAULT_LINK_TIMEOUT)) ==
          (CTRL_FAULT_WATCHDOG | CTRL_FAULT_LINK_TIMEOUT),
          "invalid command must not clear latched faults (0x%02X)", c.fault_flags);

    pb_command_t idle = {0};
    idle.mode_target = PB_MODE_IDLE;
    idle.command_flags = PB_CMD_FLAG_CLEAR_FAULTS;
    CHECK(control_apply_command(&c, &idle, 3, 1015, &detail) == PB_ACK_OK && detail == 0,
          "valid clear_faults IDLE accepted");
    CHECK(c.fault_flags == 0, "non-live latches cleared (0x%02X)", c.fault_flags);

    ctrl_state_t h = make_ctrl(0);
    tick_kick(&h, 0);
    control_set_environment(&h, 75.0f, true, 50.0f, 50.0f, true, 11800u, true);
    tick_kick(&h, 5);
    CHECK((h.fault_flags & CTRL_FAULT_OVER_TEMP) != 0, "overtemp latched");
    CHECK(control_apply_command(&h, &idle, 1, 10, &detail) == PB_ACK_OK, "clear IDLE while hot");
    CHECK((h.fault_flags & CTRL_FAULT_OVER_TEMP) != 0,
          "live overtemp re-latched in same command (0x%02X)", h.fault_flags);
}

static void test_attitude_loop_default_off(void)
{
    ctrl_state_t c = make_ctrl(0);
    CHECK(!c.attitude_loop_enabled, "attitude outer loop default OFF");
    pb_command_t cmd = cmd_arm(PB_MODE_MANUAL, 500, 0);
    cmd.pitch_cdeg = 1000;
    cmd.roll_cdeg = 1500;
    for (int i = 0; i < 4; ++i) {
        cmd.suspension_dmm[i] = 700;
    }
    uint8_t detail = 0;
    CHECK(control_apply_command(&c, &cmd, 1, 0, &detail) == PB_ACK_OK, "arm with attitude loop off");
    tick_kick(&c, 0);
    CHECK(c.pitch_trim_deg == 0.0f && c.roll_trim_deg == 0.0f &&
          c.pitch_pid.integral == 0.0f && c.roll_pid.integral == 0.0f,
          "disabled outer loop stays reset and does not run");
    for (int i = 0; i < 4; ++i) {
        CHECK(approx(c.susp_eff_target_mm[i], 70.0f, 1e-4f), "off: corner %d target unchanged %.2f",
              i, c.susp_eff_target_mm[i]);
    }
    CHECK(c.wheel_rpm_out[0] == 80, "wheel output still active while outer loop off");
}

static void test_combined_allocation(void)
{
    for (int pitch = -1; pitch <= 1; pitch += 2) {
        for (int roll = -1; roll <= 1; roll += 2) {
            ctrl_state_t c = make_ctrl(0);
            control_attitude_loop_set_enabled(&c, true);
            pb_command_t cmd = cmd_arm(PB_MODE_MANUAL, 0, 0);
            uint8_t detail = 0;
            cmd.pitch_cdeg = pitch * 1200;
            cmd.roll_cdeg = roll * 1000;
            for (int i = 0; i < 4; ++i) cmd.suspension_dmm[i] = 700;
            CHECK(control_apply_command(&c,&cmd,1,0,&detail)==PB_ACK_OK,"combined command");
            tick_kick(&c,0);
            const float *h = c.susp_eff_target_mm;
            float p = pitch * (h[0] + h[1] - h[2] - h[3]) * .25f;
            float r = roll * (h[0] - h[1] + h[2] - h[3]) * .25f;
            CHECK(approx(p+r,50.0f,.001f),"full travel use");
            CHECK(approx(p,29.55f,.08f) && approx(r,20.45f,.08f),"limited p %.3f r %.3f",p,r);
            CHECK(approx(h[0]+h[3],140.0f,.001f) && approx(h[1]+h[2],140.0f,.001f),"coplanar targets");
            CHECK(c.pitch_pid.integral==0.0f && c.roll_pid.integral==0.0f,"combined antiwindup");
        }
    }
}

static void test_attitude_loop_mixing_limit_and_reset(void)
{
    uint8_t detail = 0;

    /* Positive pitch target error (nose up): front corners raised, rear lowered. */
    ctrl_state_t c = make_ctrl(0);
    control_attitude_loop_set_enabled(&c, true);
    CHECK(c.attitude_loop_enabled, "enabled via API");
    pb_command_t cmd = cmd_arm(PB_MODE_MANUAL, 0, 0);
    cmd.pitch_cdeg = 500; /* +5.0 deg target */
    for (int i = 0; i < 4; ++i) {
        cmd.suspension_dmm[i] = 700;
    }
    CHECK(control_apply_command(&c, &cmd, 1, 0, &detail) == PB_ACK_OK, "arm outer loop pitch case");
    tick_kick(&c, 0);
    CHECK(c.pitch_trim_deg > 0.0f && approx(c.roll_trim_deg, 0.0f, 1e-4f),
          "pitch + target -> positive trim=%.3f roll=%.3f", c.pitch_trim_deg, c.roll_trim_deg);
    CHECK(c.susp_eff_target_mm[0] > 70.0f && c.susp_eff_target_mm[1] > 70.0f &&
          c.susp_eff_target_mm[2] < 70.0f && c.susp_eff_target_mm[3] < 70.0f,
          "front up / rear down: %.2f %.2f %.2f %.2f", c.susp_eff_target_mm[0],
          c.susp_eff_target_mm[1], c.susp_eff_target_mm[2], c.susp_eff_target_mm[3]);
    CHECK(approx(c.susp_eff_target_mm[0], c.susp_eff_target_mm[1], 1e-4f) &&
          approx(c.susp_eff_target_mm[2], c.susp_eff_target_mm[3], 1e-4f),
          "pitch error affects front/rear symmetrically");
    for (int i = 0; i < 4; ++i) {
        CHECK(c.susp_eff_target_mm[i] >= CTRL_SUSP_MIN_MM &&
              c.susp_eff_target_mm[i] <= CTRL_SUSP_MAX_MM, "eff target in 20..120");
    }

    /* Measured nose-up with zero target: trim negative, front lower than rear. */
    ctrl_state_t up = make_ctrl(0);
    control_set_imu(&up, 0.17364818f, 0.0f, 0.98480775f, 0.0f, 0.0f, 0.0f, true);
    control_attitude_loop_set_enabled(&up, true);
    cmd = cmd_arm(PB_MODE_MANUAL, 0, 0);
    for (int i = 0; i < 4; ++i) {
        cmd.suspension_dmm[i] = 700;
    }
    CHECK(control_apply_command(&up, &cmd, 2, 0, &detail) == PB_ACK_OK, "arm nose-up case");
    tick_kick(&up, 0);
    CHECK(up.att.pitch_deg > 9.0f && up.pitch_trim_deg < 0.0f,
          "nose-up measured -> negative trim (pitch=%.2f trim=%.2f)", up.att.pitch_deg, up.pitch_trim_deg);
    CHECK(up.susp_eff_target_mm[0] < 70.0f && up.susp_eff_target_mm[1] < 70.0f &&
          up.susp_eff_target_mm[2] > 70.0f && up.susp_eff_target_mm[3] > 70.0f,
          "nose-up error lowers front / raises rear");
    CHECK(up.susp_pwm[0] < 0 && up.susp_pwm[2] > 0,
          "inner PIDs follow corrected targets: FL=%d RL=%d", (int)up.susp_pwm[0], (int)up.susp_pwm[2]);

    /* Positive roll (left high, ay > 0): left corners lowered, right raised. */
    ctrl_state_t lh = make_ctrl(0);
    control_set_imu(&lh, 0.0f, 0.17364818f, 0.98480775f, 0.0f, 0.0f, 0.0f, true);
    control_attitude_loop_set_enabled(&lh, true);
    cmd = cmd_arm(PB_MODE_MANUAL, 0, 0);
    for (int i = 0; i < 4; ++i) {
        cmd.suspension_dmm[i] = 700;
    }
    CHECK(control_apply_command(&lh, &cmd, 3, 0, &detail) == PB_ACK_OK, "arm left-high case");
    tick_kick(&lh, 0);
    CHECK(lh.att.roll_deg > 9.0f && lh.roll_trim_deg < 0.0f,
          "left-high measured -> negative roll trim (roll=%.2f trim=%.2f)", lh.att.roll_deg, lh.roll_trim_deg);
    CHECK(lh.susp_eff_target_mm[0] < 70.0f && lh.susp_eff_target_mm[2] < 70.0f &&
          lh.susp_eff_target_mm[1] > 70.0f && lh.susp_eff_target_mm[3] > 70.0f,
          "left-high error lowers left / raises right: %.2f %.2f %.2f %.2f",
          lh.susp_eff_target_mm[0], lh.susp_eff_target_mm[1],
          lh.susp_eff_target_mm[2], lh.susp_eff_target_mm[3]);

    /* Saturation + conditional-integration anti-windup on the outer PID. */
    ctrl_state_t sat = make_ctrl(0);
    control_attitude_loop_set_enabled(&sat, true);
    cmd = cmd_arm(PB_MODE_MANUAL, 0, 0);
    cmd.pitch_cdeg = 3000; /* +30 deg -> P alone saturates +15 deg trim */
    for (int i = 0; i < 4; ++i) {
        cmd.suspension_dmm[i] = 700;
    }
    CHECK(control_apply_command(&sat, &cmd, 4, 0, &detail) == PB_ACK_OK, "arm saturation case");
    for (int k = 0; k < 50; ++k) { /* 250 ms sustained saturation */
        tick_kick(&sat, (uint32_t)k * 5u);
        CHECK(sat.susp_eff_target_mm[0] >= CTRL_SUSP_MIN_MM &&
              sat.susp_eff_target_mm[0] <= CTRL_SUSP_MAX_MM &&
              sat.susp_eff_target_mm[2] >= CTRL_SUSP_MIN_MM &&
              sat.susp_eff_target_mm[2] <= CTRL_SUSP_MAX_MM, "effective targets clamped in travel");
    }
    CHECK(approx(sat.pitch_trim_deg, CTRL_ATTITUDE_TRIM_LIMIT_DEG, 1e-3f),
          "outer PID output clamped to +15 deg (got %.4f)", sat.pitch_trim_deg);
    CHECK(pb_fabsf(sat.pitch_pid.integral) < 1e-4f,
          "conditional integration prevents outer wind-up (I=%.5f)", sat.pitch_pid.integral);
    CHECK(sat.susp_eff_target_mm[0] > 90.0f && sat.susp_eff_target_mm[2] < 50.0f,
          "clamped trim maps to front/rear target offsets %.2f / %.2f",
          sat.susp_eff_target_mm[0], sat.susp_eff_target_mm[2]);
    /* Remove error: integral is zero so output releases immediately. */
    cmd.pitch_cdeg = 0;
    CHECK(control_apply_command(&sat, &cmd, 5, 250, &detail) == PB_ACK_OK, "clear pitch target");
    tick_kick(&sat, 250);
    CHECK(pb_fabsf(sat.pitch_trim_deg) < 1e-3f, "outer output releases immediately (trim=%.4f)",
          sat.pitch_trim_deg);
    for (int i = 0; i < 4; ++i) {
        CHECK(approx(sat.susp_eff_target_mm[i], 70.0f, 1e-3f), "eff target returns to 70 mm");
    }

    /* Integral builds when unsaturated; feedback failure resets outer state
     * and keeps the fail-safe neutral PWM. Disabling also clears the state. */
    ctrl_state_t rst = make_ctrl(0);
    control_attitude_loop_set_enabled(&rst, true);
    cmd = cmd_arm(PB_MODE_MANUAL, 0, 0);
    cmd.pitch_cdeg = 500;
    for (int i = 0; i < 4; ++i) {
        cmd.suspension_dmm[i] = 700;
    }
    CHECK(control_apply_command(&rst, &cmd, 6, 0, &detail) == PB_ACK_OK, "arm reset case");
    tick_kick(&rst, 0);
    CHECK(rst.pitch_pid.integral > 0.0f && rst.pitch_pid.integral < 0.01f,
          "unsaturated outer integral builds: I=%.5f", rst.pitch_pid.integral);
    const float h_ok[4] = {70.0f, 70.0f, 70.0f, 70.0f};
    control_set_suspension_feedback(&rst, h_ok, false);
    tick_kick(&rst, 5);
    CHECK(rst.pitch_trim_deg == 0.0f && rst.roll_trim_deg == 0.0f &&
          rst.pitch_pid.integral == 0.0f && rst.roll_pid.integral == 0.0f &&
          !rst.pitch_pid.has_prev && !rst.roll_pid.has_prev,
          "feedback failure resets outer PID state");
    for (int i = 0; i < 4; ++i) {
        CHECK(rst.susp_pwm[i] == 0 && rst.susp_eff_target_mm[i] == 0.0f,
              "feedback failure leaves corner %d neutral", i);
    }
    control_set_suspension_feedback(&rst, h_ok, true);
    cmd.command_flags = PB_CMD_FLAG_ARM | PB_CMD_FLAG_CLEAR_FAULTS;
    CHECK(control_apply_command(&rst, &cmd, 7, 10, &detail) == PB_ACK_OK, "recover feedback");
    tick_kick(&rst, 10);
    CHECK(rst.pitch_trim_deg > 0.0f && rst.pitch_pid.integral > 0.0f &&
          rst.susp_pwm[0] > 0 && rst.susp_pwm[2] < 0,
          "outer loop resumes cleanly after recovery: trim=%.3f FL=%d RL=%d",
          rst.pitch_trim_deg, (int)rst.susp_pwm[0], (int)rst.susp_pwm[2]);
    control_attitude_loop_set_enabled(&rst, false);
    CHECK(!rst.attitude_loop_enabled && rst.pitch_trim_deg == 0.0f &&
          rst.roll_trim_deg == 0.0f && rst.pitch_pid.integral == 0.0f,
          "disabling outer loop resets trim and integral");
}

/* ========================================================================== */
/* Filter / PID / telemetry / sensor tests                                    */
/* ========================================================================== */
static void test_complementary_filter(void)
{
    ctrl_attitude_t a;
    control_attitude_init(&a);
    CHECK(!a.initialized, "attitude starts uninitialized");
    /* First valid accel sample: +10 deg nose up -> ax=sin10, az=cos10 */
    control_attitude_update(&a, 0.17364818f, 0.0f, 0.98480775f, 0.0f, 0.0f, 0.005f);
    CHECK(a.initialized && a.acc_usable, "initialized from accel");
    CHECK(approx(a.pitch_deg, 10.0f, 0.05f), "pitch +10 deg got %.4f", a.pitch_deg);
    CHECK(approx(a.roll_deg, 0.0f, 0.05f), "roll ~0 got %.4f", a.roll_deg);
    /* Flat accel afterwards: complementary filter decays with tau=0.5 s. */
    for (int i = 0; i < 200; ++i) { /* 1.0 s */
        control_attitude_update(&a, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.005f);
    }
    printf("  [filter] pitch after 1.0 s flat decay = %.3f deg (from +10)\n", a.pitch_deg);
    CHECK(a.pitch_deg > 0.5f && a.pitch_deg < 3.0f, "pitch after 1 s decay %.3f (expect ~1.36)", a.pitch_deg);
    for (int i = 0; i < 800; ++i) { /* +4 s */
        control_attitude_update(&a, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.005f);
    }
    CHECK(pb_fabsf(a.pitch_deg) < 0.05f, "pitch converged flat %.4f", a.pitch_deg);

    /* Negative pitch direction: nose down 10 deg -> ax=-sin10 */
    control_attitude_init(&a);
    control_attitude_update(&a, -0.17364818f, 0.0f, 0.98480775f, 0.0f, 0.0f, 0.005f);
    CHECK(approx(a.pitch_deg, -10.0f, 0.05f), "pitch -10 deg got %.4f", a.pitch_deg);

    /* Roll: +ay = right side down = positive roll. -15 deg test. */
    control_attitude_init(&a);
    control_attitude_update(&a, 0.0f, -0.25881905f, 0.96592583f, 0.0f, 0.0f, 0.005f);
    CHECK(approx(a.roll_deg, -15.0f, 0.05f), "roll -15 deg got %.4f", a.roll_deg);
    CHECK(approx(a.pitch_deg, 0.0f, 0.05f), "pure roll does not move pitch (%.4f)", a.pitch_deg);
    control_attitude_init(&a);
    control_attitude_update(&a, 0.0f, 0.25881905f, 0.96592583f, 0.0f, 0.0f, 0.005f);
    CHECK(approx(a.roll_deg, 15.0f, 0.05f), "roll +15 deg got %.4f", a.roll_deg);

    /* Gyro-only integration when accelerometer norm is invalid (0 g). */
    control_attitude_init(&a);
    control_attitude_update(&a, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.005f);
    for (int i = 0; i < 10; ++i) {
        control_attitude_update(&a, 0.0f, 0.0f, 0.0f, 0.0f, 20.0f, 0.005f);
    }
    CHECK(!a.acc_usable, "0 g sample flagged unusable");
    CHECK(approx(a.pitch_deg, 1.0f, 0.01f), "gyro-only pitch +20dps*0.05s = +1.0 got %.4f", a.pitch_deg);
    control_attitude_init(&a);
    control_attitude_update(&a, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.005f);
    for (int i = 0; i < 10; ++i) {
        control_attitude_update(&a, 0.0f, 0.0f, 0.0f, -10.0f, 0.0f, 0.005f);
    }
    CHECK(approx(a.roll_deg, -0.5f, 0.01f), "gyro-only roll -10dps*0.05s = -0.5 got %.4f", a.roll_deg);

    /* Gyro direction blended with valid flat accel: pitch +20 dps / roll -10 dps for 0.5 s. */
    control_attitude_init(&a);
    control_attitude_update(&a, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.005f);
    for (int i = 0; i < 100; ++i) {
        control_attitude_update(&a, 0.0f, 0.0f, 1.0f, -10.0f, 20.0f, 0.005f);
    }
    printf("  [filter] blended after 0.5 s: pitch=%.3f deg (gyro +20dps), roll=%.3f deg (gyro -10dps)\n",
           a.pitch_deg, a.roll_deg);
    CHECK(a.pitch_deg > 5.5f && a.pitch_deg < 7.0f, "blended pitch after 0.5s %.3f (expect ~6.3)", a.pitch_deg);
    CHECK(a.roll_deg < -2.7f && a.roll_deg > -3.6f, "blended roll after 0.5s %.3f (expect ~-3.15)", a.roll_deg);

    /* Invalid accelerometer with wrong norm (>1.25 g) also rejected. */
    control_attitude_init(&a);
    control_attitude_update(&a, 0.0f, 0.0f, 2.0f, 0.0f, 0.0f, 0.005f);
    CHECK(!a.acc_usable, "2 g sample flagged unusable");
}

static void test_pid_clamp_antiwindup_convergence(void)
{
    ctrl_pid_t pid;
    control_pid_init(&pid, 20.0f, 10.0f, 0.5f, -1000.0f, 1000.0f);
    /* proportional + tiny integral step: error 40 -> 800 + 10*40*0.005 = 802 */
    float u = control_pid_update(&pid, 100.0f, 60.0f, 0.005f);
    CHECK(approx(u, 802.0f, 0.02f), "first PID step %.3f (expect 802.0)", u);

    /* Saturation + conditional integration: huge positive error must clamp at +1000
     * and NOT wind up the integrator. */
    control_pid_reset(&pid);
    float max_seen = -1e9f, min_seen = 1e9f;
    for (int i = 0; i < 400; ++i) {
        u = control_pid_update(&pid, 1000.0f, 0.0f, 0.005f);
        if (u > max_seen) max_seen = u;
        if (u < min_seen) min_seen = u;
        CHECK(u <= 1000.0f && u >= -1000.0f, "PID output clamped (u=%.2f)", u);
    }
    CHECK(u == 1000.0f && max_seen == 1000.0f, "positive saturation at +1000 (max=%.2f)", max_seen);
    CHECK(pb_fabsf(pid.integral) < 1e-4f, "no integral wind-up during + saturation (I=%.4f)", pid.integral);
    u = control_pid_update(&pid, 0.0f, 0.0f, 0.005f);
    CHECK(approx(u, 0.0f, 0.01f), "releases immediately when error removed (u=%.3f)", u);

    /* Negative saturation symmetric. */
    control_pid_reset(&pid);
    for (int i = 0; i < 400; ++i) {
        u = control_pid_update(&pid, 0.0f, 1000.0f, 0.005f);
        CHECK(u >= -1000.0f && u <= 1000.0f, "negative clamp (u=%.2f)", u);
    }
    CHECK(u == -1000.0f, "negative saturation at -1000 (u=%.2f)", u);
    CHECK(pb_fabsf(pid.integral) < 1e-4f, "no integral wind-up during - saturation (I=%.4f)", pid.integral);

    /* Pure integrator build-up when unsaturated. */
    control_pid_init(&pid, 0.0f, 10.0f, 0.0f, -1000.0f, 1000.0f);
    for (int i = 0; i < 10; ++i) {
        u = control_pid_update(&pid, 10.0f, 0.0f, 0.005f);
    }
    CHECK(approx(u, 5.0f, 0.001f) && approx(pid.integral, 5.0f, 0.001f), "integral build 10*10*0.005*10 = 5.0 got %.4f", u);

    /* Derivative-on-measurement opposes motion: fixed error, rising measurement -> smaller output. */
    ctrl_pid_t pd1, pd2;
    control_pid_init(&pd1, 20.0f, 0.0f, 0.5f, -1000.0f, 1000.0f);
    control_pid_init(&pd2, 20.0f, 0.0f, 0.5f, -1000.0f, 1000.0f);
    (void)control_pid_update(&pd1, 80.0f, 60.0f, 0.005f);
    (void)control_pid_update(&pd2, 80.0f, 60.0f, 0.005f);
    const float u_static = control_pid_update(&pd1, 80.0f, 60.0f, 0.005f);
    const float u_rising = control_pid_update(&pd2, 80.0f, 61.0f, 0.005f); /* +200 mm/s */
    CHECK(u_rising < u_static, "derivative on measurement damps rising plant (%.2f < %.2f)", u_rising, u_static);
    /* Error shrinks 20 -> 19 (P: 400 -> 380, -20) and D adds -Kd*200 mm/s = -100. */
    CHECK(approx(u_static - u_rising, 20.0f + 0.5f * 200.0f, 0.1f),
          "delta = P(-20) + D(-100) = -120 (got %.2f)", u_static - u_rising);

    /* Closed-loop plant: first-order actuator (vmax 60 mm/s, tau 30 ms), default gains.
     * 60 -> 80 mm: converges within 0.5 mm in 8 s, output stays in +-1000. */
    control_pid_init(&pid, CTRL_SUSP_KP, CTRL_SUSP_KI, CTRL_SUSP_KD,
                     -(float)CTRL_SUSP_PWM_MAX, (float)CTRL_SUSP_PWM_MAX);
    float h = 60.0f, vel = 0.0f;
    const float dt = 0.005f, vmax = 60.0f, tau = 0.03f;
    float peak_u = -1e9f, trough_u = 1e9f;
    float max_h = h;
    bool clamp_ok = true;
    for (int i = 0; i < 1600; ++i) {
        u = control_pid_update(&pid, 80.0f, h, dt);
        if (u > peak_u) peak_u = u;
        if (u < trough_u) trough_u = u;
        if (u > 1000.0f || u < -1000.0f) clamp_ok = false;
        const float v_cmd = (u / 1000.0f) * vmax;
        vel += (v_cmd - vel) * (dt / tau);
        h += vel * dt;
        if (h > max_h) max_h = h;
    }
    printf("  [pid plant] 60->80 mm after 8 s: h=%.3f mm, max h=%.3f mm, peak u=%.2f, final u=%.2f\n",
           h, max_h, peak_u, u);
    CHECK(clamp_ok, "closed-loop outputs always within +-1000");
    CHECK(pb_fabsf(h - 80.0f) < 0.5f, "step 60->80 converged: h=%.3f in 8 s", h);
    CHECK(peak_u > 100.0f && peak_u <= 1000.0f, "positive drive effort peak=%.2f", peak_u);
    CHECK(pb_fabsf(u) < 50.0f, "settled effort small: |u|=%.2f", pb_fabsf(u));

    /* Negative step 80 -> 50 mm with the same controller. */
    float peak_neg = 0.0f;
    for (int i = 0; i < 1600; ++i) {
        u = control_pid_update(&pid, 50.0f, h, dt);
        if (u < peak_neg) peak_neg = u;
        if (u > 1000.0f || u < -1000.0f) clamp_ok = false;
        const float v_cmd = (u / 1000.0f) * vmax;
        vel += (v_cmd - vel) * (dt / tau);
        h += vel * dt;
    }
    printf("  [pid plant] 80->50 mm after 8 s: h=%.3f mm, peak negative u=%.2f, final u=%.2f\n",
           h, peak_neg, u);
    CHECK(clamp_ok, "negative-step outputs always within +-1000");
    CHECK(pb_fabsf(h - 50.0f) < 0.5f, "step 80->50 converged: h=%.3f in 8 s", h);
    CHECK(peak_neg < -100.0f && peak_neg >= -1000.0f, "negative drive effort peak=%.2f", peak_neg);
}

static void test_telemetry_conversion(void)
{
    ctrl_state_t c = make_ctrl(0);
    c.att.pitch_deg = -1.25f;
    c.att.roll_deg = 2.50f;
    c.imu_gyro_yaw_dps = -12.34f;
    control_set_environment(&c, 25.50f, true, 55.60f, 123.4f, true, 11800u, true);
    const float h[4] = {60.0f, 65.0f, 70.0f, 75.0f};
    control_set_suspension_feedback(&c, h, true);
    c.wheel_rpm_meas[0] = 147; c.wheel_rpm_meas[1] = -147;
    c.wheel_rpm_meas[2] = 148; c.wheel_rpm_meas[3] = -148;
    c.mode = CTRL_MODE_AUTO;
    c.fault_flags = 0x21u;
    c.armed = true;

    pb_telemetry_t t;
    control_fill_telemetry(&c, 1000u, &t);
    CHECK(t.timestamp_ms == 1000u, "timestamp");
    CHECK(t.pitch_cdeg == -125, "pitch -1.25deg -> -125 got %d", t.pitch_cdeg);
    CHECK(t.roll_cdeg == 250, "roll 2.50deg -> 250 got %d", t.roll_cdeg);
    CHECK(t.yaw_rate_dcdeg == -123, "yaw_rate -12.34dps -> -123 got %d", t.yaw_rate_dcdeg);
    CHECK(t.suspension_dmm[0] == 600 && t.suspension_dmm[1] == 650 &&
          t.suspension_dmm[2] == 700 && t.suspension_dmm[3] == 750, "suspension 0.1 mm");
    CHECK(t.battery_mv == 11800, "battery_mv");
    CHECK(t.temperature_cdeg == 2550, "temperature 0.01C got %d", t.temperature_cdeg);
    CHECK(t.humidity_cpct == 5560, "humidity 0.01%%RH got %u", (unsigned)t.humidity_cpct);
    CHECK(t.gas_dppm == 1234, "gas 0.1ppm got %u", (unsigned)t.gas_dppm);
    CHECK(t.wheel_rpm[0] == 147 && t.wheel_rpm[1] == -147 && t.wheel_rpm[2] == 148 && t.wheel_rpm[3] == -148, "wheel rpm");
    CHECK(t.mode == PB_MODE_AUTO && t.fault_flags == 0x21 && t.link_rssi_dbm == 0 && t.reserved == 0,
          "mode=%u fault=0x%02X rssi=%d reserved=%u", (unsigned)t.mode, (unsigned)t.fault_flags,
          (int)t.link_rssi_dbm, (unsigned)t.reserved);

    /* The telemetry produced from this control state round-trips through protocol.c. */
    uint8_t buf[PB_MAX_FRAME_LEN];
    const size_t n = pb_encode_telemetry(2, &t, buf, sizeof(buf));
    CHECK(n == 46, "encoded len=%u", (unsigned)n);
    pb_frame_t f2;
    pb_telemetry_t t2;
    CHECK(pb_decode_frame(buf, n, &f2) && pb_decode_telemetry(&f2, &t2), "converted telemetry round-trips");
    CHECK(t2.pitch_cdeg == -125 && t2.temperature_cdeg == 2550 && t2.humidity_cpct == 5560 &&
          t2.wheel_rpm[0] == 147 && t2.fault_flags == 0x21, "round-trip preserves converted fields");
}

static void test_sensor_conversions(void)
{
    /* MPU6050 +-4 g (8192 LSB/g), +-500 dps (65.5 LSB/dps) */
    CHECK(approx(sensors_mpu_accel_to_g(8192), 1.0f, 1e-6f), "accel 8192 -> 1 g");
    CHECK(approx(sensors_mpu_accel_to_g(-4096), -0.5f, 1e-6f), "accel -4096 -> -0.5 g");
    CHECK(approx(sensors_mpu_gyro_to_dps(655), 10.0f, 1e-4f), "gyro 655 -> 10 dps");
    CHECK(approx(sensors_mpu_gyro_to_dps(-3277), -50.0305f, 0.01f), "gyro -3277 -> -50.03 dps");

    /* SHT30 CRC8: bytes 0xBE 0xEF -> 0x92 (datasheet example); temp 0x6666 -> 25.0 C; RH 0x8000 -> 50 % */
    const uint8_t crc_in[2] = {0xBE, 0xEF};
    CHECK(sensors_sht30_crc8(crc_in, 2) == 0x92u, "SHT30 CRC8(BE EF)=0x%02X", sensors_sht30_crc8(crc_in, 2));
    CHECK(approx(sensors_sht30_temperature_c(0x6666u), 25.0f, 0.01f), "SHT30 temp 0x6666 -> 25.0 got %.3f",
          sensors_sht30_temperature_c(0x6666u));
    CHECK(approx(sensors_sht30_temperature_c(0x0000u), -45.0f, 0.01f), "SHT30 temp 0 -> -45 C");
    CHECK(approx(sensors_sht30_humidity_pct(0x8000u), 50.0f, 0.01f), "SHT30 RH 0x8000 -> 50%% got %.3f",
          sensors_sht30_humidity_pct(0x8000u));
    CHECK(approx(sensors_sht30_humidity_pct(0xFFFFu), 100.0f, 1e-4f), "SHT30 RH full-scale clamped 100%%");

    /* ADC 12-bit, 3.3 V reference.
     * Rev C hardware: VBAT divider 100k/20k = 6:1;
     * MQ-2 300k series + 200k to GND -> AOUT->ADC ratio 0.4, ADC->AOUT multiplier 2.5.
     * External sensor load = 10k || (300k + 200k) = 9803.92 ohm. */
    CHECK(BOARD_VBAT_DIVIDER == 6.0f, "BOARD_VBAT_DIVIDER=%.1f (expect 6.0)", BOARD_VBAT_DIVIDER);
    CHECK(BOARD_MQ2_DIVIDER == 2.5f, "BOARD_MQ2_DIVIDER=%.1f (expect 2.5)", BOARD_MQ2_DIVIDER);
    CHECK(approx(BOARD_MQ2_RL_OHM, 9803.9216f, 0.02f), "BOARD_MQ2_RL_OHM=%.4f (expect 9803.92)",
          BOARD_MQ2_RL_OHM);
    CHECK(sensors_adc_raw_to_mv(4095, 3300) == 3300u, "ADC full scale 3300 mV");
    CHECK(sensors_adc_raw_to_mv(1000, 3300) == 806u, "ADC 1000 -> 806 mV got %u", sensors_adc_raw_to_mv(1000, 3300));
    /* Vadc = 1000*3300/4095 = 805.8608 mV; Vbat = Vadc*6 = 4835.1648 mV -> 4835 mV */
    CHECK(sensors_battery_mv_from_adc(1000, 3300, BOARD_VBAT_DIVIDER) == 4835u, "VBAT raw 1000 -> 4835 mV got %u",
          sensors_battery_mv_from_adc(1000, 3300, BOARD_VBAT_DIVIDER));
    CHECK(sensors_battery_mv_from_adc(4095, 3300, BOARD_VBAT_DIVIDER) == 19800u, "VBAT full scale 19800 mV");
    CHECK(sensors_battery_mv_from_adc(0, 3300, BOARD_VBAT_DIVIDER) == 0u, "VBAT zero");
    /* AOUT = Vadc * 2.5 = 1650.4029 * 2.5 = 4126.0073 mV */
    const float module_mv = sensors_mq2_module_mv(2048, 3300, BOARD_MQ2_DIVIDER);
    CHECK(approx(module_mv, 4126.0073f, 0.01f), "MQ2 module mV %.4f", module_mv);
    const float rs = sensors_mq2_rs_ohm(module_mv, BOARD_MQ2_VCC_MV, BOARD_MQ2_RL_OHM);
    CHECK(approx(rs, 2076.7185f, 0.1f), "MQ2 Rs %.3f ohm", rs);
    const float ppm = sensors_mq2_ppm_from_rs(rs, BOARD_MQ2_R0_OHM);
    CHECK(approx(ppm, 6956.103f, 0.5f), "MQ2 ppm %.3f", ppm);
    CHECK(approx(sensors_mq2_ppm_from_rs(10000.0f, 10000.0f), 300.0f, 1e-4f), "MQ2 ratio 1 -> 300 ppm");
    CHECK(approx(sensors_mq2_ppm_from_rs(20000.0f, 10000.0f), 75.0f, 1e-4f), "MQ2 ratio 2 -> 75 ppm");
    CHECK(sensors_mq2_rs_ohm(5000.0f, 5000.0f, 10000.0f) == 0.0f, "MQ2 Vout=Vcc -> Rs 0");
    CHECK(sensors_mq2_rs_ohm(0.0f, 5000.0f, 10000.0f) >= 1.0e9f, "MQ2 Vout=0 -> Rs large");
}

static void test_math_utils(void)
{
    CHECK(approx(pb_sqrtf(2.0f), 1.41421356f, 1e-5f), "sqrt(2)=%.7f", pb_sqrtf(2.0f));
    CHECK(approx(pb_sqrtf(9.0f), 3.0f, 1e-5f), "sqrt(9)=%.7f", pb_sqrtf(9.0f));
    CHECK(pb_sqrtf(0.0f) == 0.0f && pb_sqrtf(-1.0f) == 0.0f, "sqrt(0/-1)=0");
    CHECK(approx(pb_atan2f(1.0f, 1.0f), PI_F / 4.0f, 1e-4f), "atan2(1,1)=%.6f", pb_atan2f(1.0f, 1.0f));
    CHECK(approx(pb_atan2f(0.0f, -1.0f), PI_F, 1e-4f), "atan2(0,-1)=%.6f", pb_atan2f(0.0f, -1.0f));
    CHECK(approx(pb_atan2f(-1.0f, 0.0f), -PI_F / 2.0f, 1e-4f), "atan2(-1,0)=%.6f", pb_atan2f(-1.0f, 0.0f));
    CHECK(pb_atan2f(0.0f, 0.0f) == 0.0f, "atan2(0,0)=0");
    CHECK(approx(pb_atan2f(0.17364818f, 0.98480775f) * 57.29577951f, 10.0f, 0.01f), "atan2 -> 10 deg");
    CHECK(approx(pb_atan2f(-0.17364818f, -0.98480775f) * 57.29577951f, -170.0f, 0.05f), "atan2 Q3 -> -170 deg");
    CHECK(approx(pb_fabsf(-3.5f), 3.5f, 1e-6f), "fabsf");
}

static void test_motor_can_frames(void)
{
    motor_can_frame_t f;
    motor_can_build_wheel_frame(1, -250, true, &f);
    CHECK(f.std_id == 0x201u, "wheel 1 ID=0x%03X", f.std_id);
    CHECK(f.dlc == 8u, "DLC=8");
    const uint8_t exp1[8] = {0x06, 0xFF, 0x01, 0x00, 0xB8, 0x0B, 0x00, 0x00};
    CHECK(memcmp(f.data, exp1, 8) == 0, "wheel1 rpm=-250 enable bytes");

    motor_can_build_wheel_frame(0, 147, true, &f);
    const uint8_t exp0[8] = {0x93, 0x00, 0x01, 0x00, 0xB8, 0x0B, 0x00, 0x00};
    CHECK(f.std_id == 0x200u && memcmp(f.data, exp0, 8) == 0, "wheel0 rpm=147 bytes");

    for (uint8_t i = 0; i < 4; ++i) {
        motor_can_build_wheel_frame(i, (int16_t)(100 * (int)i - 150), true, &f);
        CHECK(f.std_id == (uint16_t)(0x200u + i), "wheel %u ID 0x%03X", i, f.std_id);
    }
    motor_can_build_stop_frame(3, &f);
    const uint8_t exp_stop[8] = {0x00, 0x00, 0x00, 0x00, 0xB8, 0x0B, 0x00, 0x00};
    CHECK(f.std_id == 0x203u && f.data[2] == 0 && memcmp(f.data, exp_stop, 8) == 0, "stop frame wheel 3");
    motor_can_build_wheel_frame(0, 0, true, &f);
    CHECK(f.data[0] == 0 && f.data[1] == 0 && f.data[2] == 1, "zero rpm enabled frame");
}

typedef struct {
    const char *signal;
    char port;
    uint8_t pin;
} pin_req_t;

static void test_board_pinout_table(void)
{
    static const pin_req_t req[] = {
        {"SWD_SWDIO", 'A', 13}, {"SWD_SWCLK", 'A', 14},
        {"USB_DM", 'A', 11}, {"USB_DP", 'A', 12},
        {"ESTOP_N", 'E', 0}, {"READY_N", 'E', 1},
        {"CAN1_TX", 'B', 9}, {"CAN1_RX", 'B', 8},
        {"I2C1_SCL", 'B', 6}, {"I2C1_SDA", 'B', 7},
        {"I2C2_SCL", 'B', 10}, {"I2C2_SDA", 'B', 11},
        {"USART1_TX", 'A', 9}, {"USART1_RX", 'A', 10},
        {"USART2_TX", 'A', 2}, {"USART2_RX", 'A', 3},
        {"LCD_SCK", 'A', 5}, {"LCD_MOSI", 'A', 7}, {"LCD_CS", 'A', 4},
        {"LCD_DC", 'B', 0}, {"LCD_RST", 'B', 1}, {"LCD_BL", 'B', 5},
        {"MQ2_ADC", 'A', 0}, {"VBAT_ADC", 'A', 1},
        {"SUSP_FL_PWM", 'C', 6}, {"SUSP_FR_PWM", 'C', 7},
        {"SUSP_RL_PWM", 'C', 8}, {"SUSP_RR_PWM", 'C', 9},
        {"KEY1", 'B', 12}, {"KEY2", 'B', 13}, {"LED_STAT", 'C', 13},
    };
    CHECK(g_board_pinout_count == sizeof(req) / sizeof(req[0]), "pinout count=%u", (unsigned)g_board_pinout_count);
    for (size_t i = 0; i < sizeof(req) / sizeof(req[0]); ++i) {
        const char *found = "NOT_FOUND";
        char port = '?';
        int pin = -1;
        for (uint32_t j = 0; j < g_board_pinout_count; ++j) {
            if (strcmp(g_board_pinout[j].signal, req[i].signal) == 0) {
                found = g_board_pinout[j].signal;
                port = g_board_pinout[j].port;
                pin = g_board_pinout[j].pin;
                break;
            }
        }
        CHECK(strcmp(found, req[i].signal) == 0 && port == req[i].port && pin == (int)req[i].pin,
              "pin %s -> P%c%u (got P%c%d)", req[i].signal, req[i].port, (unsigned)req[i].pin, port, pin);
    }
    /* No physical pin assigned twice. */
    for (uint32_t a = 0; a < g_board_pinout_count; ++a) {
        for (uint32_t b = a + 1; b < g_board_pinout_count; ++b) {
            if (g_board_pinout[a].port == g_board_pinout[b].port && g_board_pinout[a].pin == g_board_pinout[b].pin) {
                CHECK(false, "duplicate pin P%c%u (%s / %s)", g_board_pinout[a].port,
                      (unsigned)g_board_pinout[a].pin, g_board_pinout[a].signal, g_board_pinout[b].signal);
            }
        }
    }
    CHECK(g_board_pinout[0].port == 'A' && BOARD_PIN_SWDIO == 13 && BOARD_PIN_SWCLK == 14, "header constants");
    CHECK(BOARD_PIN_CAN1_TX == 9 && BOARD_PIN_CAN1_RX == 8 && BOARD_PIN_SUSP_RR == 9, "header CAN/PWM constants");
}

/* ---- deterministic frame emission for the Python cross-check --------------- */
static int emit_reference_frames(const char *path)
{
    FILE *fp = fopen(path, "w");
    if (fp == NULL) {
        fprintf(stderr, "cannot open %s\n", path);
        return 2;
    }
    uint8_t out[PB_MAX_FRAME_LEN];
    char hex[600];
    size_t n;

    const pb_hello_t h = {1, 1, 0, 3, 0, 0x1F, 128};
    n = pb_encode_hello(0, &h, out, sizeof(out));
    fprintf(fp, "HELLO %s\n", to_hex(out, n, hex));

    const pb_heartbeat_t hb = {300};
    n = pb_encode_heartbeat(1, &hb, out, sizeof(out));
    fprintf(fp, "HEARTBEAT %s\n", to_hex(out, n, hex));

    const pb_telemetry_t tm = golden_telemetry();
    n = pb_encode_telemetry(2, &tm, out, sizeof(out));
    fprintf(fp, "TELEMETRY %s\n", to_hex(out, n, hex));

    const pb_command_t cmd = golden_command();
    n = pb_encode_command(3, &cmd, out, sizeof(out));
    fprintf(fp, "COMMAND %s\n", to_hex(out, n, hex));

    const pb_ack_t ack = {3, 2, 0};
    n = pb_encode_ack(4, &ack, out, sizeof(out));
    fprintf(fp, "ACK %s\n", to_hex(out, n, hex));

    const pb_event_t ev = {2, 0x0004, -5000};
    n = pb_encode_event(5, &ev, out, sizeof(out));
    fprintf(fp, "EVENT %s\n", to_hex(out, n, hex));

    fclose(fp);
    return 0;
}

static void test_pwm_clock_config_table(void)
{
    const board_pwm_config_t nom = board_pwm_config(72000000u);
    CHECK(nom.arr == 1199u && nom.neutral == 600u && nom.span == 480u && nom.psc == 2u,
          "72MHz PWM config arr=%u neutral=%u span=%u psc=%u", nom.arr, nom.neutral, nom.span, nom.psc);
    CHECK(72000000u / (nom.psc + 1u) / (nom.arr + 1u) == BOARD_SUSP_PWM_HZ, "72MHz TIM3 = 20kHz");
    CHECK(nom.neutral - nom.span == 120u && nom.neutral + nom.span == 1080u, "72MHz 10..90%% compare bounds");

    const board_pwm_config_t hsi = board_pwm_config(8000000u);
    CHECK(hsi.arr == 399u && hsi.neutral == 200u && hsi.span == 160u && hsi.psc == 0u,
          "8MHz fallback PWM config arr=%u neutral=%u span=%u psc=%u", hsi.arr, hsi.neutral, hsi.span, hsi.psc);
    CHECK(8000000u / (hsi.psc + 1u) / (hsi.arr + 1u) == BOARD_SUSP_PWM_HZ, "8MHz fallback TIM3 = 20kHz");
    CHECK(hsi.neutral - hsi.span == 40u && hsi.neutral + hsi.span == 360u, "8MHz fallback 10..90%% compare bounds");

    const board_pwm_config_t gen = board_pwm_config(16000000u);
    CHECK(gen.arr == 799u && gen.neutral == 400u && gen.span == 320u && gen.psc == 0u,
          "16MHz generic PWM config arr=%u neutral=%u span=%u psc=%u", gen.arr, gen.neutral, gen.span, gen.psc);
    CHECK(16000000u / (gen.arr + 1u) == BOARD_SUSP_PWM_HZ, "16MHz generic TIM3 = 20kHz");
}

int main(int argc, char **argv)
{
    setvbuf(stdout, NULL, _IONBF, 0); /* keep partial output if a later check crashes */
    if (argc >= 3 && strcmp(argv[1], "--emit-frames") == 0) {
        return emit_reference_frames(argv[2]);
    }

    printf("PIG-BEAR firmware host tests (protocol/control/sensors/motor_can)\n");
    RUN_CASE(test_crc_vectors);
    RUN_CASE(test_encode_golden_hello_heartbeat);
    RUN_CASE(test_encode_golden_telemetry);
    RUN_CASE(test_encode_golden_command_ack_event);
    RUN_CASE(test_decode_rejects_malformed);
    RUN_CASE(test_host_canonical_vectors);
    RUN_CASE(test_parser_byte_by_byte);
    RUN_CASE(test_parser_coalesced_and_noisy);
    RUN_CASE(test_parser_rejects_bad_candidates);
    RUN_CASE(test_boot_defaults);
    RUN_CASE(test_unarmed_restrictions);
    RUN_CASE(test_arm_clamps_kinematics_and_suspension);
    RUN_CASE(test_contact_trip);
    RUN_CASE(test_rev_g_height_interlock);
    RUN_CASE(test_estop_priority);
    RUN_CASE(test_link_timeout_and_rearm);
    RUN_CASE(test_environment_and_tilt_faults);
    RUN_CASE(test_watchdog_timeout_recovery);
    RUN_CASE(test_suspension_feedback_invalid);
    RUN_CASE(test_suspension_fault_latch_gates_actuator);
    RUN_CASE(test_clear_faults_validation_and_relatch);
    RUN_CASE(test_combined_allocation);
    RUN_CASE(test_attitude_loop_default_off);
    RUN_CASE(test_attitude_loop_mixing_limit_and_reset);
    RUN_CASE(test_complementary_filter);
    RUN_CASE(test_pid_clamp_antiwindup_convergence);
    RUN_CASE(test_telemetry_conversion);
    RUN_CASE(test_sensor_conversions);
    RUN_CASE(test_math_utils);
    RUN_CASE(test_motor_can_frames);
    RUN_CASE(test_board_pinout_table);
    RUN_CASE(test_pwm_clock_config_table);

    printf("\nSummary: %d/%d test cases passed, %d/%d checks passed, %d checks failed\n",
           g_cases - g_cases_failed, g_cases, g_checks - g_checks_failed, g_checks, g_checks_failed);
    return (g_checks_failed == 0 && g_cases_failed == 0) ? 0 : 1;
}
