#!/usr/bin/env python3
"""Target build for the PIG-BEAR STM32F103VET6 firmware.

Uses the pip-installed zig toolchain only (no vendor HAL, no libc, no libm):
    python -m ziglang cc      (compile C11 to thumb-freestanding-eabi objects)
    python -m ziglang ld.lld  (link with ldscripts/STM32F103VET6.ld, emit .map)
    bundled libcompiler_rt.a  (soft-float / ARM EABI helpers)

Outputs in firmware/build/:
    pigbear_firmware.elf / .bin / .hex / .map / size.txt
Run with the Anaconda interpreter that has ziglang installed:
    C:\\ProgramData\\anaconda3\\python.exe firmware/build.py
"""
from __future__ import annotations

import os
import struct
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
INC = ROOT / "include"
LDSCRIPT = ROOT / "ldscripts" / "STM32F103VET6.ld"
REV_G = "--rev-g" in sys.argv[1:]
BUILD = ROOT / "build" / "rev-g" if REV_G else ROOT / "build"
OBJ = BUILD / "obj"

TARGET_FLAGS = [
    "-target", "thumb-freestanding-eabi",
    "-mcpu=cortex_m3",
    "-mthumb",
    "-std=c11",
    "-Os",
    "-ffreestanding",
    "-fno-builtin",
    "-fno-common",
    "-ffunction-sections",
    "-fdata-sections",
    "-fno-unwind-tables",
    "-fno-asynchronous-unwind-tables",
    "-Wall",
    "-Wextra",
    "-I", str(INC),
]

if REV_G:
    TARGET_FLAGS.extend(["-DPIGBEAR_ADS1015_ENABLE=1", "-DPIGBEAR_CONTACTS=1"])

SOURCES = [
    "startup_stm32f103vet6.c",
    "string_compat.c",
    "board.c",
    "drivers.c",
    "protocol.c",
    "math_utils.c",
    "control.c",
    "sensors.c",
    "motor_can.c",
    "main.c",
]

FLASH_ORIGIN = 0x08000000
FLASH_LENGTH = 512 * 1024
RAM_ORIGIN = 0x20000000
RAM_LENGTH = 64 * 1024


def zig(*args: str, capture: bool = True) -> subprocess.CompletedProcess:
    cmd = [sys.executable, "-m", "ziglang", *args]
    return subprocess.run(cmd, capture_output=capture, text=True)


def find_zig_cache_dirs() -> list[Path]:
    dirs: list[Path] = []
    local = os.environ.get("LOCALAPPDATA")
    if local:
        dirs.append(Path(local) / "zig")
    xdg = os.environ.get("XDG_CACHE_HOME")
    if xdg:
        dirs.append(Path(xdg) / "zig")
    dirs.append(Path.home() / ".cache" / "zig")
    dirs.append(Path.home() / "AppData" / "Local" / "zig")
    return [d for d in dict.fromkeys(dirs) if d.exists()]


def find_compiler_rt() -> Path:
    """Return the newest thumb libcompiler_rt.a built by zig, building it first."""
    caches = find_zig_cache_dirs()
    archives: list[Path] = []
    for c in caches:
        archives.extend(c.rglob("libcompiler_rt.a"))
    # Trigger/reuse zig's compiler-rt build for this exact target.
    trigger = BUILD / "_compiler_rt_trigger.c"
    trigger.write_text(
        "volatile float a = 1.5f, b = 2.25f; volatile float r;\n"
        "void _start(void) { float x = a; x = x * b + 0.5f; x = x / 3.0f; r = x; for (;;) {} }\n",
        encoding="ascii",
    )
    trig_out = BUILD / "_compiler_rt_trigger.elf"
    r = zig("cc", "-target", "thumb-freestanding-eabi", "-mcpu=cortex_m3", "-mthumb",
            "-ffreestanding", "-fno-builtin", "-Os", "-nostdlib",
            "-Wl,-e,_start", "-rtlib=compiler-rt", str(trigger), "-o", str(trig_out))
    if r.returncode != 0:
        raise RuntimeError(f"compiler-rt trigger failed:\n{r.stderr}")
    archives = []
    for c in caches:
        archives.extend(c.rglob("libcompiler_rt.a"))
    if not archives:
        raise RuntimeError("zig libcompiler_rt.a not found in zig cache")
    return max(archives, key=lambda p: p.stat().st_mtime)


def parse_elf(path: Path) -> dict:
    data = path.read_bytes()
    if data[:4] != b"\x7fELF" or data[4] != 1 or data[5] != 1:
        raise RuntimeError("not an ELF32 little-endian file")
    (e_type, e_machine, e_version, e_entry, e_phoff, e_shoff, e_flags,
     e_ehsize, e_phentsize, e_phnum, e_shentsize, e_shnum, e_shstrndx) = struct.unpack_from(
        "<HHIIIIIHHHHHH", data, 16)
    phdrs = []
    for i in range(e_phnum):
        p_type, p_offset, p_vaddr, p_paddr, p_filesz, p_memsz, p_flags, p_align = struct.unpack_from(
            "<IIIIIIII", data, e_phoff + i * e_phentsize)
        phdrs.append(dict(type=p_type, offset=p_offset, vaddr=p_vaddr, paddr=p_paddr,
                          filesz=p_filesz, memsz=p_memsz, flags=p_flags, align=p_align))
    shdrs = []
    for i in range(e_shnum):
        fields = struct.unpack_from("<IIIIIIIIII", data, e_shoff + i * e_shentsize)
        shdrs.append(dict(name_off=fields[0], type=fields[1], flags=fields[2], addr=fields[3],
                          offset=fields[4], size=fields[5], link=fields[6], info=fields[7],
                          addralign=fields[8], entsize=fields[9]))
    shstr = shdrs[e_shstrndx]
    def cstr(off: int) -> str:
        start = shstr["offset"] + off
        end = data.index(b"\x00", start)
        return data[start:end].decode("ascii", "replace")
    for s in shdrs:
        s["name"] = cstr(s["name_off"])
    return dict(data=data, entry=e_entry, machine=e_machine, phdrs=phdrs, shdrs=shdrs)


def elf_to_bin(elf: dict) -> bytes:
    loads = [p for p in elf["phdrs"] if p["type"] == 1 and p["filesz"] > 0]
    if not loads:
        raise RuntimeError("ELF has no loadable segments")
    base = min(p["paddr"] for p in loads)
    end = max(p["paddr"] + p["filesz"] for p in loads)
    if base != FLASH_ORIGIN or end > FLASH_ORIGIN + FLASH_LENGTH:
        raise RuntimeError(f"loadable range 0x{base:08X}..0x{end:08X} outside flash")
    out = bytearray(end - base)
    for p in loads:
        off = p["paddr"] - base
        out[off:off + p["filesz"]] = elf["data"][p["offset"]:p["offset"] + p["filesz"]]
    return bytes(out)


def to_ihex(image: bytes, base: int = FLASH_ORIGIN, width: int = 16) -> str:
    lines = []
    for addr in range(0, len(image), width):
        chunk = image[addr:addr + width]
        extended = (base + addr) >> 16
        if not lines or getattr(to_ihex, "_last_hi", None) != extended:
            to_ihex._last_hi = extended  # type: ignore[attr-defined]
            rec = bytes([0x02, 0x00, 0x00, 0x04, (extended >> 8) & 0xFF, extended & 0xFF])
            chk = (-sum(rec)) & 0xFF
            lines.append(":" + rec.hex().upper() + f"{chk:02X}")
        low = (base + addr) & 0xFFFF
        rec = bytes([len(chunk), (low >> 8) & 0xFF, low & 0xFF, 0x00]) + chunk
        chk = (-sum(rec)) & 0xFF
        lines.append(":" + rec.hex().upper() + f"{chk:02X}")
    lines.append(":00000001FF")
    to_ihex._last_hi = None  # type: ignore[attr-defined]
    return "\n".join(lines) + "\n"


def main() -> int:
    print(f"[build] python     : {sys.executable}")
    ver = zig("cc", "--version")
    print(f"[build] zig cc     : {ver.stdout.strip()} (rc={ver.returncode})")
    BUILD.mkdir(parents=True, exist_ok=True)
    OBJ.mkdir(parents=True, exist_ok=True)

    objects: list[Path] = []
    warnings_total = 0
    for name in SOURCES:
        src = SRC / name
        obj = OBJ / (Path(name).stem + ".o")
        r = zig("cc", *TARGET_FLAGS, "-c", str(src), "-o", str(obj))
        if r.stderr.strip():
            warnings_total += r.stderr.count("warning:")
            print(r.stderr.rstrip())
        if r.returncode != 0:
            print(f"[build] FAILED compiling {name} (rc={r.returncode})")
            return 1
        print(f"[build] cc {name:<32} -> {obj.relative_to(ROOT).as_posix()} ({obj.stat().st_size} bytes)")
        objects.append(obj)

    compiler_rt = find_compiler_rt()
    print(f"[build] compiler_rt: {compiler_rt} ({compiler_rt.stat().st_size} bytes)")

    elf_path = BUILD / "pigbear_firmware.elf"
    map_path = BUILD / "pigbear_firmware.map"
    link_cmd = [
        sys.executable, "-m", "ziglang", "ld.lld",
        "-m", "armelf",
        "--entry", "Reset_Handler",
        "-Bstatic",
        "--gc-sections",
        "-T", str(LDSCRIPT),
        f"-Map={map_path}",
        "-o", str(elf_path),
        *[str(o) for o in objects],
        str(compiler_rt),
    ]
    r = subprocess.run(link_cmd, capture_output=True, text=True)
    if r.stderr.strip():
        print(r.stderr.rstrip())
    if r.returncode != 0:
        print(f"[build] FAILED linking (rc={r.returncode})")
        return 1

    elf = parse_elf(elf_path)
    image = elf_to_bin(elf)
    bin_path = BUILD / "pigbear_firmware.bin"
    hex_path = BUILD / "pigbear_firmware.hex"
    bin_path.write_bytes(image)
    hex_path.write_text(to_ihex(image), encoding="ascii")

    # Size report straight from the ELF the linker produced.
    # SHF_ALLOC (0x2) sections: PROGBITS (type 1) and NOBITS/SHT_NOBITS (type 8).
    alloc = [s for s in elf["shdrs"] if (s["flags"] & 0x2) and s["size"] > 0]
    flash_used = len(image)
    ram_data = sum(s["size"] for s in alloc if s["type"] == 1 and RAM_ORIGIN <= s["addr"] < RAM_ORIGIN + RAM_LENGTH)
    ram_bss = sum(s["size"] for s in alloc if s["type"] == 8 and RAM_ORIGIN <= s["addr"] < RAM_ORIGIN + RAM_LENGTH)
    ram_static = ram_data + ram_bss
    lines = []
    lines.append("PIG-BEAR STM32F103VET6 firmware size report")
    lines.append(f"generated            : {time.strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"zig cc               : {ver.stdout.strip()}")
    lines.append(f"target               : thumb-freestanding-eabi -mcpu=cortex_m3 -Os -nostdlib")
    lines.append(f"entry                : 0x{elf['entry']:08X} (Reset_Handler)")
    lines.append(f"ELF machine          : {elf['machine']} (40 = EM_ARM)")
    lines.append("")
    lines.append(f"{'section':<16}{'VMA':>12}{'size(B)':>12}  flags")
    for s in alloc:
        if s["name"] in (".isr_vector", ".text", ".ARM.exidx", ".data", ".bss", ".heap") or s["name"].startswith(".text"):
            lines.append(f"{s['name']:<16}0x{s['addr']:08X}{s['size']:>12}  0x{s['flags']:X}")
    lines.append("")
    lines.append(f"FLASH image (.bin)   : {flash_used} bytes / {FLASH_LENGTH} bytes ({100.0 * flash_used / FLASH_LENGTH:.2f} %)")
    lines.append(f"RAM .data            : {ram_data} bytes")
    lines.append(f"RAM .bss             : {ram_bss} bytes")
    lines.append(f"RAM static total     : {ram_static} bytes / {RAM_LENGTH} bytes ({100.0 * ram_static / RAM_LENGTH:.2f} %), 4 KiB reserved for stack")
    lines.append(f"compiler warnings    : {warnings_total}")
    size_text = "\n".join(lines) + "\n"
    (BUILD / "size.txt").write_text(size_text, encoding="utf-8")
    print(size_text)
    print(f"[build] outputs: {elf_path.name}, {bin_path.name}, {hex_path.name}, {map_path.name} in {BUILD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
