from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[1]
FW = REPO / "firmware"
INC = FW / "include"
SENSORS_C = FW / "src" / "sensors.c"
MAIN_C = FW / "src" / "main.c"

MOCK_C = r"""
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "drivers.h"
#include "sensors.h"

void *memset(void *dst, int value, size_t len)
{
    uint8_t *p = (uint8_t *)dst;
    for (size_t i = 0u; i < len; ++i) {
        p[i] = (uint8_t)value;
    }
    return dst;
}

static const uint16_t RAWS[4] = {2640u, 8976u, 15312u, 21648u};
static const float EXPECTED[4] = {20.0f, 50.0f, 80.0f, 110.0f};

static uint32_t g_now;
static bool g_connected;
static bool g_fail_write;
static bool g_fail_cfg_read;
static bool g_fail_conv_read;
static uint32_t g_ready_latency_ms;
static uint32_t g_conv_start_ms;
static uint16_t g_cfg_reg;
static uint16_t g_conv_reg;
static uint8_t g_cur_ch;
static uint32_t g_start_ms[4];
static uint32_t g_read_count[4];
static bool g_override;
static uint16_t g_override_raw;
static uint32_t g_tx_total;
static uint32_t g_tx_in_call;
static uint32_t g_tx_max_in_call;
static uint32_t g_violations;
static uint32_t g_cfg_writes;
static uint32_t g_os_reads;
static uint32_t g_conv_reads;

static void mock_reset(void)
{
    g_now = 0u;
    g_connected = true;
    g_fail_write = false;
    g_fail_cfg_read = false;
    g_fail_conv_read = false;
    g_ready_latency_ms = 1u;
    g_conv_start_ms = 0u;
    g_cfg_reg = 0u;
    g_conv_reg = 0u;
    g_cur_ch = 0u;
    memset(g_start_ms, 0, sizeof(g_start_ms));
    memset(g_read_count, 0, sizeof(g_read_count));
    g_override = false;
    g_override_raw = 0u;
    g_tx_total = 0u;
    g_tx_in_call = 0u;
    g_tx_max_in_call = 0u;
    g_violations = 0u;
    g_cfg_writes = 0u;
    g_os_reads = 0u;
    g_conv_reads = 0u;
}

static uint16_t mock_raw(uint8_t ch)
{
    return g_override ? g_override_raw : RAWS[ch];
}

bool hw_i2c_write(uint8_t bus, uint8_t addr7, const uint8_t *data, uint8_t len)
{
    g_tx_total++;
    g_tx_in_call++;
    if (bus != SENSORS_ADS1015_BUS || addr7 != SENSORS_ADS1015_I2C_ADDR7 ||
        data == NULL || len != 3u || data[0] != SENSORS_ADS1015_REG_CFG) {
        g_violations++;
        return false;
    }
    const uint16_t cfg = (uint16_t)(((uint16_t)data[1] << 8) | data[2]);
    const uint8_t mux = (uint8_t)((cfg >> 12) & 7u);
    if (mux < 4u || mux > 7u) {
        g_violations++;
        return false;
    }
    const uint8_t ch = (uint8_t)(mux - 4u);
    if (cfg != sensors_ads1015_config_word(ch, PIGBEAR_ADS1015_1600SPS != 0)) {
        g_violations++;
        return false;
    }
    g_cfg_writes++;
    if (!g_connected || g_fail_write) {
        return false;
    }
    g_cur_ch = ch;
    g_cfg_reg = (uint16_t)(cfg & 0x7FFFu);
    g_conv_reg = mock_raw(ch);
    g_conv_start_ms = g_now;
    g_start_ms[ch] = g_now;
    return true;
}

bool hw_i2c_write_read(uint8_t bus, uint8_t addr7, const uint8_t *tx, uint8_t tx_len,
                       uint8_t *rx, uint8_t rx_len)
{
    g_tx_total++;
    g_tx_in_call++;
    if (bus != SENSORS_ADS1015_BUS || addr7 != SENSORS_ADS1015_I2C_ADDR7 ||
        tx == NULL || tx_len != 1u || rx == NULL || rx_len != 2u) {
        g_violations++;
        return false;
    }
    if (!g_connected) {
        return false;
    }
    if (tx[0] == SENSORS_ADS1015_REG_CFG) {
        if (g_fail_cfg_read) {
            return false;
        }
        if ((uint32_t)(g_now - g_start_ms[g_cur_ch]) < SENSORS_ADS1015_CONV_WAIT_MS) {
            g_violations++;
        }
        g_os_reads++;
        uint16_t val = g_cfg_reg;
        if ((uint32_t)(g_now - g_conv_start_ms) >= g_ready_latency_ms) {
            val |= 0x8000u;
        }
        rx[0] = (uint8_t)(val >> 8);
        rx[1] = (uint8_t)val;
        return true;
    }
    if (tx[0] == SENSORS_ADS1015_REG_CONV) {
        if (g_fail_conv_read) {
            return false;
        }
        if ((uint32_t)(g_now - g_start_ms[g_cur_ch]) < SENSORS_ADS1015_CONV_WAIT_MS) {
            g_violations++;
        }
        if ((uint32_t)(g_now - g_conv_start_ms) < g_ready_latency_ms) {
            g_violations++;
        }
        g_conv_reads++;
        g_read_count[g_cur_ch]++;
        rx[0] = (uint8_t)(g_conv_reg >> 8);
        rx[1] = (uint8_t)g_conv_reg;
        return true;
    }
    g_violations++;
    return false;
}

bool hw_i2c_read(uint8_t bus, uint8_t addr7, uint8_t *data, uint8_t len)
{
    (void)bus;
    (void)addr7;
    (void)data;
    (void)len;
    return false;
}

void hw_delay_ms(uint32_t ms)
{
    (void)ms;
}

bool hw_adc_read(uint8_t channel, uint16_t *raw)
{
    (void)channel;
    (void)raw;
    return false;
}

static bool poll_once(sensors_ads1015_t *d, uint32_t now_ms)
{
    g_now = now_ms;
    g_tx_in_call = 0u;
    const bool r = sensors_ads1015_poll(d, now_ms);
    if (g_tx_in_call > g_tx_max_in_call) {
        g_tx_max_in_call = g_tx_in_call;
    }
    return r;
}

#define CHECK(cond, msg) do { if (!(cond)) return __LINE__; } while (0)

static bool heights_match(const float h[4])
{
    for (unsigned i = 0u; i < 4u; ++i) {
        float diff = h[i] - EXPECTED[i];
        if (diff < 0.0f) {
            diff = -diff;
        }
        if (diff > 0.01f) {
            return false;
        }
    }
    return true;
}

static int run_rate(void)
{
    sensors_ads1015_t d;
    float h[4];
    uint32_t frames1 = 0u;
    mock_reset();
    g_ready_latency_ms = 0u;
    sensors_ads1015_init(&d);
    for (uint32_t t = 0u; t < 1000u; ++t) {
        if (poll_once(&d, t)) {
            frames1++;
            CHECK(sensors_ads1015_get(&d, t, h), "get after frame");
            CHECK(heights_match(h), "frame heights");
        }
    }
    CHECK(g_violations == 0u, "bus or wait violations in rate1");
    CHECK(g_tx_max_in_call <= 2u, "transaction bound in rate1");
    CHECK(g_read_count[0] > 0u && g_read_count[1] > 0u &&
          g_read_count[2] > 0u && g_read_count[3] > 0u, "all channels sampled");
    CHECK(frames1 >= 100u, "one poll per ms rate below 100");

    uint32_t frames2 = 0u;
    mock_reset();
    g_ready_latency_ms = 0u;
    sensors_ads1015_init(&d);
    for (uint32_t t = 0u; t < 1000u; ++t) {
        for (unsigned k = 0u; k < 2u; ++k) {
            if (poll_once(&d, t)) {
                frames2++;
                CHECK(sensors_ads1015_get(&d, t, h), "get after frame2");
                CHECK(heights_match(h), "frame heights2");
            }
        }
    }
    CHECK(g_violations == 0u, "bus or wait violations in rate2");
    CHECK(g_tx_max_in_call <= 2u, "transaction bound in rate2");
    CHECK(frames2 >= 200u, "idle polling rate below 200");
    return 0;
}

static int run_errors(void)
{
    sensors_ads1015_t d;
    float h[4];
    mock_reset();
    sensors_ads1015_init(&d);
    g_connected = false;
    uint32_t tx = g_tx_total;
    CHECK(!poll_once(&d, 0u), "disconnected poll must fail");
    CHECK(d.state == 0u && d.channel == 0u && !d.valid, "disconnected state");
    CHECK(d.retry_at_ms == SENSORS_ADS1015_RETRY_DELAY_MS, "disconnected retry delay");
    CHECK(g_tx_total == tx + 1u, "single cfg write attempt");
    for (uint32_t t = 1u; t < SENSORS_ADS1015_RETRY_DELAY_MS; ++t) {
        tx = g_tx_total;
        CHECK(!poll_once(&d, t), "retry pending disconnect");
        CHECK(g_tx_total == tx, "i2c during retry delay");
    }
    g_connected = true;
    bool got = false;
    uint32_t t = 10u;
    for (; t <= 40u; ++t) {
        if (poll_once(&d, t)) {
            got = true;
            break;
        }
    }
    CHECK(got, "no frame after reconnect");
    CHECK(sensors_ads1015_get(&d, t, h), "get after reconnect");
    CHECK(heights_match(h), "heights after reconnect");

    g_fail_cfg_read = true;
    CHECK(!poll_once(&d, t), "start frame before cfg read failure");
    CHECK(!poll_once(&d, t + 1u), "cfg read failure poll");
    g_fail_cfg_read = false;
    CHECK(d.state == 0u && d.channel == 0u && !d.valid, "cfg read failure state");
    CHECK(d.retry_at_ms == t + 1u + SENSORS_ADS1015_RETRY_DELAY_MS, "cfg read retry");
    CHECK(!sensors_ads1015_get(&d, t + 1u, h), "get must fail after cfg read failure");
    const uint32_t r1 = d.retry_at_ms;
    tx = g_tx_total;
    CHECK(!poll_once(&d, r1 - 1u), "retry pending cfg read");
    CHECK(g_tx_total == tx, "i2c before cfg read retry");

    g_fail_conv_read = true;
    CHECK(!poll_once(&d, r1), "restart after cfg retry");
    CHECK(!poll_once(&d, r1 + 1u), "conv read failure poll");
    g_fail_conv_read = false;
    CHECK(d.state == 0u && d.channel == 0u && !d.valid, "conv read failure state");
    CHECK(d.retry_at_ms == r1 + 1u + SENSORS_ADS1015_RETRY_DELAY_MS, "conv read retry");
    const uint32_t r2 = d.retry_at_ms;

    g_override = true;
    g_override_raw = 0x8000u;
    CHECK(!poll_once(&d, r2), "start invalid decode frame");
    CHECK(!poll_once(&d, r2 + 1u), "invalid decode poll");
    g_override = false;
    CHECK(d.state == 0u && d.channel == 0u && !d.valid, "decode failure state");
    CHECK(d.retry_at_ms == r2 + 1u + SENSORS_ADS1015_RETRY_DELAY_MS, "decode failure retry");
    const uint32_t r3 = d.retry_at_ms;

    got = false;
    for (t = r3; t <= r3 + 30u; ++t) {
        if (poll_once(&d, t)) {
            got = true;
            break;
        }
    }
    CHECK(got, "no frame after error recovery");
    CHECK(sensors_ads1015_get(&d, t, h), "get after error recovery");
    CHECK(heights_match(h), "heights after error recovery");
    CHECK(g_tx_max_in_call <= 2u, "transaction bound in errors");
    CHECK(g_violations == 0u, "bus or wait violations in errors");
    return 0;
}

static int run_timeout(void)
{
    sensors_ads1015_t d;
    float h[4];
    mock_reset();
    sensors_ads1015_init(&d);
    g_ready_latency_ms = 100u;
    CHECK(!poll_once(&d, 0u), "timeout start poll");
    CHECK(d.state == 1u, "state WAIT after start");
    for (uint32_t t = 1u; t <= SENSORS_ADS1015_CONV_TIMEOUT_MS; ++t) {
        CHECK(!poll_once(&d, t), "poll while OS clear");
        CHECK(d.state == 1u, "state must stay WAIT while OS clear");
        CHECK(!d.valid, "must not be valid while OS clear");
        CHECK(g_conv_reads == 0u, "conv read while OS clear");
    }
    uint32_t tx = g_tx_total;
    CHECK(!poll_once(&d, SENSORS_ADS1015_CONV_TIMEOUT_MS + 1u), "timeout poll");
    CHECK(d.state == 0u && d.channel == 0u && !d.valid, "timeout state reset");
    CHECK(d.retry_at_ms == SENSORS_ADS1015_CONV_TIMEOUT_MS + 1u + SENSORS_ADS1015_RETRY_DELAY_MS,
          "timeout retry delay");
    CHECK(g_conv_reads == 0u, "conv read after timeout");
    CHECK(g_tx_total == tx, "i2c on timeout poll");
    const uint32_t r = d.retry_at_ms;
    for (uint32_t t = SENSORS_ADS1015_CONV_TIMEOUT_MS + 2u; t < r; ++t) {
        tx = g_tx_total;
        CHECK(!poll_once(&d, t), "retry pending timeout");
        CHECK(g_tx_total == tx, "i2c during timeout retry delay");
    }
    g_ready_latency_ms = 1u;
    bool got = false;
    uint32_t t = r;
    for (; t <= r + 30u; ++t) {
        if (poll_once(&d, t)) {
            got = true;
            break;
        }
    }
    CHECK(got, "no frame after timeout recovery");
    CHECK(sensors_ads1015_get(&d, t, h), "get after timeout");
    CHECK(heights_match(h), "heights after timeout");
    CHECK(sensors_ads1015_get(&d, t + SENSORS_ADS1015_FRAME_MAX_AGE_MS, h),
          "frame max age boundary");
    CHECK(!sensors_ads1015_get(&d, t + SENSORS_ADS1015_FRAME_MAX_AGE_MS + 1u, h),
          "stale frame rejection");
    CHECK(g_tx_max_in_call <= 2u, "transaction bound in timeout");
    CHECK(g_violations == 0u, "bus or wait violations in timeout");
    return 0;
}

static bool eq_str(const char *a, const char *b)
{
    while (*a != '\0' && *b != '\0') {
        if (*a != *b) {
            return false;
        }
        a++;
        b++;
    }
    return *a == '\0' && *b == '\0';
}

static int run_mode(const char *mode)
{
    if (eq_str(mode, "rate")) {
        return run_rate();
    }
    if (eq_str(mode, "errors")) {
        return run_errors();
    }
    if (eq_str(mode, "timeout")) {
        return run_timeout();
    }
    return 200;
}

#ifdef ADS1015_WIN_ENTRY
extern char *__stdcall GetCommandLineA(void);
extern void __stdcall ExitProcess(unsigned int code);

void entry(void)
{
    const char *cmd = GetCommandLineA();
    if (cmd != NULL && *cmd == '"') {
        cmd++;
        while (*cmd != '\0' && *cmd != '"') {
            cmd++;
        }
        if (*cmd == '"') {
            cmd++;
        }
    } else if (cmd != NULL) {
        while (*cmd != '\0' && *cmd != ' ') {
            cmd++;
        }
    }
    while (cmd != NULL && *cmd == ' ') {
        cmd++;
    }
    ExitProcess((unsigned int)run_mode(cmd != NULL ? cmd : ""));
}
#else
int main(int argc, char **argv)
{
    if (argc < 2) {
        return 200;
    }
    return run_mode(argv[1]);
}
#endif
"""


def _probe(cmd: list[str], env: dict[str, str]) -> bool:
    try:
        r = subprocess.run(cmd + ["--version"], capture_output=True, text=True, env=env)
    except OSError:
        return False
    return r.returncode == 0


@pytest.fixture(scope="module")
def toolchain() -> SimpleNamespace:
    build_root = FW / "build"
    build_root.mkdir(parents=True, exist_ok=True)
    tmp = build_root / f"ads1015_test_{os.getpid()}"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    env = os.environ.copy()
    env["ZIG_GLOBAL_CACHE_DIR"] = str(tmp / "zig-global")
    env["ZIG_LOCAL_CACHE_DIR"] = str(tmp / "zig-local")
    candidates: list[list[str]] = []
    for name in ("zig", "zig.exe"):
        found = shutil.which(name)
        if found:
            candidates.append([found, "cc"])
    candidates.append([r"C:/ProgramData/anaconda3/Lib/site-packages/ziglang/zig.exe", "cc"])
    for base in (Path(sys.executable).resolve().parent, Path(sys.prefix)):
        candidates.append([str(base / "Lib" / "site-packages" / "ziglang" / "zig.exe"), "cc"])
        candidates.append([str(base / "lib" / "site-packages" / "ziglang" / "zig.exe"), "cc"])
    candidates.append([sys.executable, "-m", "ziglang", "cc"])
    configured = os.environ.get("CC", "").strip()
    if configured:
        candidates.append(shlex.split(configured))
    for name in ("cc", "gcc", "clang"):
        found = shutil.which(name)
        if found:
            candidates.append([found])
    seen: set[tuple[str, ...]] = set()
    for cmd in candidates:
        key = tuple(cmd)
        if not cmd or key in seen:
            continue
        seen.add(key)
        if cmd[0].endswith("zig.exe") or cmd[0] == "zig":
            if not Path(cmd[0]).is_file() and shutil.which(cmd[0]) is None:
                continue
        if _probe(cmd, env):
            yield SimpleNamespace(cc=cmd, env=env, tmp=tmp)
            shutil.rmtree(tmp, ignore_errors=True)
            return
    shutil.rmtree(tmp, ignore_errors=True)
    pytest.fail("no host C compiler found (zig or CC/cc/gcc/clang)")


@pytest.fixture(scope="module")
def ads_sim(toolchain: SimpleNamespace) -> Path:
    src = toolchain.tmp / "ads1015_mock.c"
    src.write_text(MOCK_C, encoding="utf-8")
    exe = toolchain.tmp / ("ads1015_sim.exe" if os.name == "nt" else "ads1015_sim")
    is_zig = any("zig" in part.lower() for part in toolchain.cc)
    if os.name == "nt" and is_zig:
        cmd = [
            *toolchain.cc,
            "-target",
            "x86_64-windows-gnu",
            "-std=c11",
            "-O2",
            "-Wall",
            "-Wextra",
            "-ffreestanding",
            "-fno-builtin",
            "-nostdlib",
            "-DADS1015_WIN_ENTRY",
            "-Wl,-e,entry",
            "-I",
            str(INC),
            str(src),
            str(SENSORS_C),
            "-lkernel32",
            "-o",
            str(exe),
        ]
    else:
        cmd = [
            *toolchain.cc,
            "-std=c11",
            "-O2",
            "-Wall",
            "-Wextra",
            "-fno-builtin",
            "-I",
            str(INC),
            str(src),
            str(SENSORS_C),
            "-o",
            str(exe),
        ]
    r = subprocess.run(cmd, capture_output=True, text=True, env=toolchain.env)
    if r.returncode != 0:
        pytest.fail(f"compile failed:\n{r.stdout}\n{r.stderr}")
    assert exe.is_file()
    return exe


def _run_mode(ads_sim: Path, toolchain: SimpleNamespace, mode: str) -> int:
    r = subprocess.run([str(ads_sim), mode], capture_output=True, text=True, env=toolchain.env)
    assert r.returncode == 0, f"{mode} failed: {r.stdout}\n{r.stderr}"
    return r.returncode


def test_transaction_simulation_and_rate(ads_sim: Path, toolchain: SimpleNamespace) -> None:
    assert _run_mode(ads_sim, toolchain, "rate") == 0


def test_disconnect_and_error_recovery(ads_sim: Path, toolchain: SimpleNamespace) -> None:
    assert _run_mode(ads_sim, toolchain, "errors") == 0


def test_timeout_and_stale_frame(ads_sim: Path, toolchain: SimpleNamespace) -> None:
    assert _run_mode(ads_sim, toolchain, "timeout") == 0


def test_main_compiles_enabled_and_disabled(toolchain: SimpleNamespace) -> None:
    for macro in ("0", "1"):
        obj = toolchain.tmp / f"main_ads{macro}.o"
        cmd = [
            *toolchain.cc,
            "-std=c11",
            "-O2",
            "-Wall",
            "-Wextra",
            "-I",
            str(INC),
            f"-DPIGBEAR_ADS1015_ENABLE={macro}",
            "-c",
            str(MAIN_C),
            "-o",
            str(obj),
        ]
        r = subprocess.run(cmd, capture_output=True, text=True, env=toolchain.env)
        assert r.returncode == 0, f"main.c ENABLE={macro}:\n{r.stdout}\n{r.stderr}"
