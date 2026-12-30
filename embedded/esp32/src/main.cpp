#include <Arduino.h>
#include <WiFi.h>

#if defined(__has_include)
#  if __has_include("bridge_config.h")
#    include "bridge_config.h"
#  else
#    error "Missing include/bridge_config.h: copy bridge_config.example.h locally (gitignored)"
#  endif
#else
#  include "bridge_config.h"
#endif

#include "bridge_core.h"

#if defined(PIGBEAR_BOARD_BLUE) && defined(PIGBEAR_BOARD_GREEN)
#  error "PIGBEAR_BOARD_BLUE and PIGBEAR_BOARD_GREEN are mutually exclusive: select the board actually wired to UART1"
#endif
#if !defined(PIGBEAR_BOARD_BLUE) && !defined(PIGBEAR_BOARD_GREEN)
#  error "Select exactly one board in include/bridge_config.h: PIGBEAR_BOARD_BLUE or PIGBEAR_BOARD_GREEN"
#endif

#ifndef PIGBEAR_ALLOW_CONTROL
#  define PIGBEAR_ALLOW_CONTROL 0
#endif
#if (PIGBEAR_ALLOW_CONTROL != 0) && (PIGBEAR_ALLOW_CONTROL != 1)
#  error "PIGBEAR_ALLOW_CONTROL must be 0 (telemetry-only) or 1 (lab control forwarding)"
#endif
#if PIGBEAR_ALLOW_CONTROL != 0
#  warning "PIGBEAR_ALLOW_CONTROL=1: UART1/TCP is UNENCRYPTED and UNAUTHENTICATED; unencrypted laboratory use only, never auto-arm"
#endif

static_assert(PIGBEAR_UART1_RX_PIN != PIGBEAR_UART1_TX_PIN,
              "ESP32 UART1 RX and TX pins must differ");
static_assert(PIGBEAR_UART1_RX_PIN != 1 && PIGBEAR_UART1_RX_PIN != 3 &&
              PIGBEAR_UART1_TX_PIN != 1 && PIGBEAR_UART1_TX_PIN != 3,
              "Avoid ESP32 USB UART pins GPIO1/3");
static_assert(PIGBEAR_TCP_PORT > 0 && PIGBEAR_TCP_PORT <= 65535,
              "Invalid TCP port");

HardwareSerial &robotUart = Serial1;
WiFiServer tcpServer(PIGBEAR_TCP_PORT);
WiFiClient tcpClient;
pb_bridge_session_t g_session;

static uint32_t g_lastWifiAttemptMs = 0;
static bool g_wifiAttempted = false;

struct UartSink {
    HardwareSerial *port;
};

static void uartEmit(void *ctx, const uint8_t *data, size_t len) {
    UartSink *sink = static_cast<UartSink *>(ctx);
    if (sink != nullptr && sink->port != nullptr && len > 0) {

        sink->port->write(data, len);
    }
}

static void dropClient(uint32_t nowMs) {
    tcpClient.stop();
    if (g_session.active) {

        pb_bridge_end_client(&g_session);
    }
    (void)nowMs;
}

static void serviceWifi(uint32_t nowMs) {
    if (WiFi.status() == WL_CONNECTED) {
        return;
    }
    if (g_session.active) {
        dropClient(nowMs);
    }
    if (!g_wifiAttempted || (nowMs - g_lastWifiAttemptMs) >= 5000u) {
        g_wifiAttempted = true;
        g_lastWifiAttemptMs = nowMs;
        WiFi.disconnect();
        WiFi.begin(PIGBEAR_WIFI_SSID, PIGBEAR_WIFI_PASS);
    }
}

static void serviceAccept() {
    WiFiClient incoming = tcpServer.available();
    if (!incoming) {
        return;
    }
    if (g_session.active || !pb_bridge_begin_client(&g_session)) {

        incoming.stop();
        return;
    }
    tcpClient = incoming;
    tcpClient.setNoDelay(true);
    pb_txbuf_clear(&g_session.tx);
}

static void serviceRobotToTcp(uint32_t nowMs) {

    size_t budget = 256;
    while (budget-- > 0 && robotUart.available() > 0) {
        int value = robotUart.read();
        if (value < 0) {
            break;
        }
        if (!g_session.active) {
            continue;
        }
        uint8_t byte = static_cast<uint8_t>(value);
        if (pb_txbuf_push(&g_session.tx, &byte, 1) == 0) {
            dropClient(nowMs);
            return;
        }
    }

    if (!g_session.active) {
        return;
    }
    const uint8_t *ptr = nullptr;
    size_t n = pb_txbuf_peek(&g_session.tx, &ptr);
    if (n > 0) {

        size_t sent = tcpClient.write(ptr, n);
        if (sent > 0) {
            pb_txbuf_consume(&g_session.tx, sent);
        }
        if (!tcpClient.connected() && (sent == 0)) {
            dropClient(nowMs);
            return;
        }
    }
    if (!tcpClient.connected()) {
        dropClient(nowMs);
    }
}

static void serviceTcpToRobot(uint32_t nowMs) {
    if (!g_session.active) {
        return;
    }
    UartSink sink = {&robotUart};
    uint8_t chunk[64];
    size_t got = 0;
    while (got < sizeof(chunk)) {
        int value = tcpClient.read();
        if (value < 0) {
            break;
        }
        chunk[got++] = static_cast<uint8_t>(value);
    }
    if (PIGBEAR_ALLOW_CONTROL && got > 0) {
        pb_gate_feed(&g_session.gate, chunk, got, uartEmit, &sink);
    }
    if (!tcpClient.connected() && tcpClient.available() == 0) {
        dropClient(nowMs);
    }
}

void setup() {
    robotUart.begin(PIGBEAR_UART_BAUD, SERIAL_8N1,
                    PIGBEAR_UART1_RX_PIN, PIGBEAR_UART1_TX_PIN);
    pb_bridge_init(&g_session,
                   PIGBEAR_ALLOW_CONTROL ? PB_GATE_ALLOW_CONTROL
                                         : PB_GATE_TELEMETRY_ONLY);

    WiFi.mode(WIFI_STA);
    WiFi.setAutoReconnect(true);
    WiFi.begin(PIGBEAR_WIFI_SSID, PIGBEAR_WIFI_PASS);
    g_wifiAttempted = true;
    g_lastWifiAttemptMs = millis();

    tcpServer.begin();
    tcpServer.setNoDelay(true);
}

void loop() {
    uint32_t nowMs = millis();
    serviceWifi(nowMs);
    if (WiFi.status() == WL_CONNECTED) {
        serviceAccept();
        serviceRobotToTcp(nowMs);
        serviceTcpToRobot(nowMs);
    } else if (g_session.active) {
        dropClient(nowMs);
    }
    delay(1);
}
