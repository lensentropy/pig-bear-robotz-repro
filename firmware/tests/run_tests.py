#!/usr/bin/env python3
"""Host-native test runner for the PIG-BEAR firmware C modules.

Steps:
  1. prefer the pip-installed zig toolchain; fall back to a host C compiler
     (CC, cc, gcc, or clang) when Zig is unavailable
  2. compile tests/test_firmware.c + firmware modules into build/host/test_firmware.exe
  2. run the test binary (protocol, parser, safety state machine, kinematics,
     attitude filter, PID, sensors, motor CAN frames, board pinout)
  3. run `test_firmware.exe --emit-frames` and compare the C-encoded frames
     byte-for-byte with tests/reference_protocol.py (independent Python impl
     written from protocol/SPEC.md)
  4. if protocol/test_vectors.json exists (host-eng work), cross-check the
     Python reference CRC vectors and canonical HELLO frame against it.

Run:
    C:\\ProgramData\\anaconda3\\python.exe firmware/tests/run_tests.py
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BUILD = ROOT / "build" / "host"
EXE = BUILD / ("test_firmware.exe" if os.name == "nt" else "test_firmware")
REPORT = BUILD / "test_run_output.txt"

sys.path.insert(0, str(HERE))
import reference_protocol as ref  # noqa: E402

HOST_SOURCES = [
    HERE / "test_firmware.c",
    ROOT / "src" / "protocol.c",
    ROOT / "src" / "math_utils.c",
    ROOT / "src" / "control.c",
    ROOT / "src" / "sensors.c",
    ROOT / "src" / "motor_can.c",
    ROOT / "src" / "drivers.c",
    ROOT / "src" / "board.c",
]


def select_host_compiler() -> tuple[list[str] | None, str]:
    """Prefer Zig for parity with the project toolchain; permit host-only fallback."""
    zig_cmd = [sys.executable, "-m", "ziglang", "cc"]
    zig_probe = subprocess.run(zig_cmd + ["--version"], capture_output=True, text=True)
    if zig_probe.returncode == 0:
        return zig_cmd, f"zig cc ({zig_probe.stdout.strip()})"

    candidates: list[list[str]] = []
    configured = os.environ.get("CC", "").strip()
    if configured:
        candidates.append(shlex.split(configured))
    for name in ("cc", "gcc", "clang"):
        path = shutil.which(name)
        if path:
            candidates.append([path])

    seen: set[tuple[str, ...]] = set()
    for candidate in candidates:
        key = tuple(candidate)
        if not candidate or key in seen:
            continue
        seen.add(key)
        probe = subprocess.run(candidate + ["--version"], capture_output=True, text=True)
        if probe.returncode == 0:
            version = (probe.stdout or probe.stderr).strip().splitlines()
            return candidate, f"{candidate[0]} ({version[0] if version else 'version unknown'})"
    return None, "no supported host C compiler found"


def main() -> int:
    BUILD.mkdir(parents=True, exist_ok=True)
    log_lines: list[str] = []

    def emit(*parts: object) -> None:
        text = " ".join(str(p) for p in parts)
        print(text)
        log_lines.append(text)

    emit("[host-test] python:", sys.executable)
    compiler, compiler_label = select_host_compiler()
    emit("[host-test] compiler:", compiler_label)
    if compiler is None:
        emit("[host-test] install ziglang or provide CC/cc/gcc/clang to run host tests")
        REPORT.write_text("\n".join(log_lines) + "\n", encoding="utf-8")
        return 1
    emit("[host-test] compiling " + " ".join(p.name for p in HOST_SOURCES))

    cmd = [*compiler, "-std=c11", "-O2", "-Wall", "-Wextra",
           "-I", str(ROOT / "include"), *[str(p) for p in HOST_SOURCES], "-o", str(EXE)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.stderr.strip():
        emit(r.stderr.rstrip())
    if r.returncode != 0:
        emit(f"[host-test] COMPILE FAILED rc={r.returncode}")
        REPORT.write_text("\n".join(log_lines) + "\n", encoding="utf-8")
        return 1
    emit(f"[host-test] built {EXE.relative_to(ROOT).as_posix()} ({EXE.stat().st_size} bytes)")
    emit("")

    run = subprocess.run([str(EXE)], capture_output=True, text=True)
    emit(run.stdout.rstrip())
    if run.stderr.strip():
        emit("[stderr] " + run.stderr.rstrip())
    emit(f"[host-test] test binary exit code: {run.returncode}")
    emit("")

    failures = 0
    if run.returncode != 0:
        failures += 1

    # ---- C frames vs independent Python reference ----
    c_frames_path = BUILD / "c_frames.txt"
    emit_frames = subprocess.run([str(EXE), "--emit-frames", str(c_frames_path)], capture_output=True, text=True)
    if emit_frames.returncode != 0:
        emit(f"[cross-check] --emit-frames failed rc={emit_frames.returncode}: {emit_frames.stderr.strip()}")
        failures += 1
    else:
        c_frames = {}
        for line in c_frames_path.read_text(encoding="ascii").splitlines():
            name, hexstr = line.split()
            c_frames[name] = hexstr.lower()
        py_frames = {name: raw.hex() for name, raw in ref.reference_frames()}
        emit("[cross-check] C encoder vs independent Python reference (tests/reference_protocol.py):")
        for name in py_frames:
            c_hex = c_frames.get(name, "<missing>")
            ok = c_hex == py_frames[name]
            emit(f"  {'PASS' if ok else 'FAIL'} {name:<10} len={len(py_frames[name]) // 2:2d} "
                 f"{c_hex if ok else 'C=' + c_hex + ' PY=' + py_frames[name]}")
            if not ok:
                failures += 1
        if set(c_frames) != set(py_frames):
            emit(f"  FAIL frame name sets differ: C={sorted(c_frames)} PY={sorted(py_frames)}")
            failures += 1

    # ---- optional cross-check with protocol/test_vectors.json (host-eng) ----
    tv_path = ROOT.parent / "protocol" / "test_vectors.json"
    if tv_path.exists():
        try:
            tv = json.loads(tv_path.read_text(encoding="utf-8"))
            emit("")
            emit(f"[cross-check] protocol/test_vectors.json ({tv_path.stat().st_size} bytes):")
            ok_all = True
            for vec in tv["crc16"]["vectors"]:
                data = bytes.fromhex(vec["input_hex"]) if vec["input_hex"] else b""
                got = ref.crc16_ccitt_false(data)
                ok = got == vec["crc_int"]
                ok_all &= ok
                emit(f"  {'PASS' if ok else 'FAIL'} crc16({vec['input_hex'] or '<empty>'}) = 0x{got:04X} expect {vec['crc']}")
            hello_py = ref.frame(ref.HELLO, 0, ref.hello_payload()).hex()
            hello_host = tv["frames"]["hello"]["frame_hex"].lower()
            ok = hello_py == hello_host
            ok_all &= ok
            emit(f"  {'PASS' if ok else 'FAIL'} HELLO seq=0 byte-identical to host canonical vector: {hello_py}")
            if not ok_all:
                failures += 1
        except Exception as exc:  # pragma: no cover
            emit(f"  [warn] could not check host vectors: {exc}")

    emit("")
    emit(f"[host-test] RESULT: {'ALL PASS' if failures == 0 else f'{failures} cross-check failure(s)'}")
    REPORT.write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    print(f"[host-test] log saved to {REPORT.relative_to(ROOT).as_posix()}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
