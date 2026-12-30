#ifndef PIGBEAR_BRIDGE_CORE_H
#define PIGBEAR_BRIDGE_CORE_H

#include <stddef.h>
#include <stdint.h>

#define PB_PREAMBLE0 0xAAu
#define PB_PREAMBLE1 0x55u
#define PB_PROTOCOL_VERSION 0x01u
#define PB_MAX_PAYLOAD 128u
#define PB_HEADER_SIZE 6u
#define PB_MAX_FRAME (PB_HEADER_SIZE + PB_MAX_PAYLOAD + 2u)

#define PB_MSG_HELLO 0x01u
#define PB_MSG_TELEMETRY 0x02u
#define PB_MSG_HEARTBEAT 0x03u
#define PB_MSG_COMMAND 0x04u
#define PB_MSG_ACK 0x05u
#define PB_MSG_EVENT 0x06u

#define PB_GATE_TELEMETRY_ONLY 0u
#define PB_GATE_ALLOW_CONTROL 1u

#ifndef PB_TX_CAPACITY
#define PB_TX_CAPACITY 2048u
#endif

typedef void (*pb_emit_fn)(void *ctx, const uint8_t *data, size_t len);

static inline uint16_t pb_crc16_ccitt_false(const uint8_t *data, size_t len) {
    uint16_t crc = 0xFFFFu;
    for (size_t i = 0; i < len; ++i) {
        crc ^= (uint16_t)((uint16_t)data[i] << 8);
        for (int b = 0; b < 8; ++b) {
            if (crc & 0x8000u) {
                crc = (uint16_t)((crc << 1) ^ 0x1021u);
            } else {
                crc = (uint16_t)(crc << 1);
            }
        }
    }
    return crc;
}

static inline int pb_expected_payload_len(uint8_t type) {
    switch (type) {
        case PB_MSG_HELLO:     return 8;
        case PB_MSG_TELEMETRY: return 38;
        case PB_MSG_HEARTBEAT: return 4;
        case PB_MSG_COMMAND:   return 18;
        case PB_MSG_ACK:       return 3;
        case PB_MSG_EVENT:     return 7;
        default:               return -1;
    }
}

typedef struct {
    uint8_t mode;
    uint8_t buf[PB_MAX_FRAME];
    size_t len;
    uint32_t frames_forwarded;
    uint32_t commands_blocked;
    uint32_t resets;
} pb_gate_t;

static inline void pb_gate_init(pb_gate_t *g, uint8_t mode) {
    g->mode = mode;
    g->len = 0;
    g->frames_forwarded = 0;
    g->commands_blocked = 0;
    g->resets = 0;
}

static inline void pb_gate_reset(pb_gate_t *g) {
    g->len = 0;
    g->resets++;
}

static inline void pb_gate_shift(pb_gate_t *g, size_t n) {
    if (n >= g->len) {
        g->len = 0;
        return;
    }
    for (size_t i = n; i < g->len; ++i) {
        g->buf[i - n] = g->buf[i];
    }
    g->len -= n;
}

static inline void pb_gate_feed_byte(pb_gate_t *g, uint8_t byte,
                                     pb_emit_fn emit, void *ctx) {
    if (g->len >= PB_MAX_FRAME) {

        pb_gate_shift(g, 1);
    }
    g->buf[g->len++] = byte;

    for (;;) {
        if (g->len == 0) {
            return;
        }
        if (g->buf[0] != PB_PREAMBLE0) {
            emit(ctx, g->buf, 1);
            pb_gate_shift(g, 1);
            continue;
        }
        if (g->len < 2) {
            return;
        }
        if (g->buf[1] != PB_PREAMBLE1) {
            emit(ctx, g->buf, 1);
            pb_gate_shift(g, 1);
            continue;
        }
        if (g->len < PB_HEADER_SIZE) {
            return;
        }

        const uint8_t version = g->buf[2];
        const uint8_t type = g->buf[3];
        const uint8_t payload_len = g->buf[5];
        const int expected = pb_expected_payload_len(type);
        if (version != PB_PROTOCOL_VERSION || expected < 0 ||
            payload_len > PB_MAX_PAYLOAD ||
            payload_len != (uint8_t)expected) {

            emit(ctx, g->buf, 1);
            pb_gate_shift(g, 1);
            continue;
        }

        const size_t total = PB_HEADER_SIZE + (size_t)payload_len + 2u;
        if (g->len < total) {
            return;
        }

        const uint16_t calc = pb_crc16_ccitt_false(g->buf + 2,
                                                   4u + (size_t)payload_len);
        const uint16_t wire = (uint16_t)((uint16_t)g->buf[6u + payload_len] |
                                         ((uint16_t)g->buf[7u + payload_len] << 8));
        if (calc != wire) {
            emit(ctx, g->buf, 1);
            pb_gate_shift(g, 1);
            continue;
        }

        if (type == PB_MSG_COMMAND && g->mode == PB_GATE_TELEMETRY_ONLY) {

            g->commands_blocked++;
            g->len = 0;
            return;
        }

        emit(ctx, g->buf, total);
        g->frames_forwarded++;
        pb_gate_shift(g, total);
    }
}

static inline void pb_gate_feed(pb_gate_t *g, const uint8_t *data, size_t len,
                                pb_emit_fn emit, void *ctx) {
    for (size_t i = 0; i < len; ++i) {
        pb_gate_feed_byte(g, data[i], emit, ctx);
    }
}

typedef struct {
    uint8_t buf[PB_TX_CAPACITY];
    size_t head;
    size_t count;
    uint32_t dropped_bytes;
} pb_txbuf_t;

static inline void pb_txbuf_clear(pb_txbuf_t *b) {
    b->head = 0;
    b->count = 0;
}

static inline void pb_txbuf_init(pb_txbuf_t *b) {
    b->head = 0;
    b->count = 0;
    b->dropped_bytes = 0;
}

static inline size_t pb_txbuf_push(pb_txbuf_t *b, const uint8_t *data, size_t len) {
    size_t accepted = 0;
    while (accepted < len && b->count < PB_TX_CAPACITY) {
        const size_t tail = (b->head + b->count) % PB_TX_CAPACITY;
        b->buf[tail] = data[accepted++];
        b->count++;
    }
    b->dropped_bytes += (uint32_t)(len - accepted);
    return accepted;
}

static inline size_t pb_txbuf_peek(const pb_txbuf_t *b, const uint8_t **out) {
    if (b->count == 0) {
        *out = NULL;
        return 0;
    }
    size_t contig = PB_TX_CAPACITY - b->head;
    if (contig > b->count) {
        contig = b->count;
    }
    *out = &b->buf[b->head];
    return contig;
}

static inline void pb_txbuf_consume(pb_txbuf_t *b, size_t n) {
    if (n > b->count) {
        n = b->count;
    }
    b->head = (b->head + n) % PB_TX_CAPACITY;
    b->count -= n;
}

typedef struct {
    uint8_t active;
    uint32_t epoch;
    pb_gate_t gate;
    pb_txbuf_t tx;
} pb_bridge_session_t;

static inline void pb_bridge_init(pb_bridge_session_t *s, uint8_t gate_mode) {
    s->active = 0;
    s->epoch = 0;
    pb_gate_init(&s->gate, gate_mode);
    pb_txbuf_init(&s->tx);
}

static inline int pb_bridge_begin_client(pb_bridge_session_t *s) {
    if (s->active) {
        return 0;
    }
    s->active = 1;
    s->epoch++;
    pb_gate_reset(&s->gate);
    pb_txbuf_clear(&s->tx);
    return 1;
}

static inline void pb_bridge_end_client(pb_bridge_session_t *s) {
    if (!s->active) {
        return;
    }
    s->active = 0;
    s->epoch++;
    pb_gate_reset(&s->gate);
    pb_txbuf_clear(&s->tx);
}

#endif
