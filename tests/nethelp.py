"""Helpers for real-TCP end-to-end tests (not a test module)."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, List, Optional, Tuple

REPO = Path(__file__).resolve().parents[1]
for _p in (str(REPO), str(REPO / "protocol")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pigbear_protocol as proto  # noqa: E402


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_until(predicate: Callable[[], bool], timeout: float = 5.0, interval: float = 0.02) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return bool(predicate())


def wait_port_open(host: str, port: int, timeout: float = 8.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.25):
                return True
        except OSError:
            time.sleep(0.05)
    return False


class SimProcess:
    """Run ``python -m sim.robot_sim`` as a real child process on an ephemeral port."""

    def __init__(self, scenario: str = "normal", seed: int = 42, extra_args: Optional[List[str]] = None) -> None:
        self.scenario = scenario
        self.seed = seed
        self.extra_args = list(extra_args or [])
        self.port = free_port()
        self.proc: Optional[subprocess.Popen] = None

    def __enter__(self) -> "SimProcess":
        cmd = [
            sys.executable,
            "-m",
            "sim.robot_sim",
            "--host",
            "127.0.0.1",
            "--port",
            str(self.port),
            "--scenario",
            self.scenario,
            "--seed",
            str(self.seed),
            "--quiet",
        ] + self.extra_args
        env = dict(os.environ)
        env.setdefault("PYTHONIOENCODING", "utf-8")
        self.proc = subprocess.Popen(
            cmd,
            cwd=str(REPO),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
        if not wait_port_open("127.0.0.1", self.port, timeout=10.0):
            out, err = self._finish()
            raise AssertionError(f"simulator subprocess did not open port {self.port}\nstdout:\n{out}\nstderr:\n{err}")
        return self

    def _finish(self) -> Tuple[str, str]:
        if self.proc is None:
            return "", ""
        try:
            out, err = self.proc.communicate(timeout=2.0)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            out, err = self.proc.communicate(timeout=3.0)
        return out or "", err or ""

    def __exit__(self, exc_type, exc, tb) -> None:
        if self.proc is None:
            return
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=3.0)
        self.proc = None


class RawRobotLink:
    """Blocking socket + StreamParser raw protocol client for tests."""

    def __init__(self, host: str, port: int, timeout: float = 3.0) -> None:
        self.host = host
        self.port = port
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.setblocking(False)
        self.parser = proto.StreamParser()
        self.seq = 0
        self.frames: List[proto.Frame] = []
        self._pending = bytearray()

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass

    def send(self, message: proto.Message) -> int:
        frame = proto.encode_message(message, self.seq & 0xFF)
        seq = self.seq & 0xFF
        self.seq = (self.seq + 1) & 0xFF
        view = memoryview(frame)
        deadline = time.monotonic() + 2.0
        while len(view) > 0:
            try:
                sent = self.sock.send(view)
                view = view[sent:]
            except BlockingIOError:
                if time.monotonic() > deadline:
                    raise TimeoutError("raw link send timeout")
                time.sleep(0.005)
        return seq

    def send_command(self, mode_target: int, flags: int = 0, linear: float = 0.0, angular: float = 0.0,
                     pitch: float = 0.0, roll: float = 0.0, susp: Optional[List[float]] = None) -> int:
        cmd = proto.Command(
            mode_target=mode_target,
            command_flags=flags,
            linear_mps=linear,
            angular_rps=angular,
            pitch_target_deg=pitch,
            roll_target_deg=roll,
            suspension_target_mm=list(susp if susp is not None else [60.0, 60.0, 60.0, 60.0]),
        )
        return self.send(cmd)

    def pump(self, duration: float = 0.05) -> None:
        deadline = time.monotonic() + duration
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            self.sock.settimeout(min(remaining, 0.05))
            try:
                data = self.sock.recv(4096)
            except socket.timeout:
                continue
            except BlockingIOError:
                time.sleep(0.005)
                continue
            finally:
                self.sock.settimeout(3.0)
            if data == b"":
                break
            self.frames.extend(self.parser.feed(data))

    def wait_for(self, predicate: Callable[[proto.Frame], bool], timeout: float = 4.0, start_index: int = 0) -> proto.Frame:
        deadline = time.monotonic() + timeout
        while True:
            for frame in self.frames[start_index:]:
                if predicate(frame):
                    return frame
            if time.monotonic() >= deadline:
                kinds = [int(f.msg_type) for f in self.frames[start_index:]]
                raise AssertionError(f"frame not received within {timeout}s; got msg types {kinds}")
            self.pump(0.02)

    def telemetry_frames(self) -> List[proto.Telemetry]:
        return [f.decode() for f in self.frames if f.msg_type == int(proto.MsgType.TELEMETRY)]

    def ack_frames(self) -> List[proto.Ack]:
        return [f.decode() for f in self.frames if f.msg_type == int(proto.MsgType.ACK)]

    def event_frames(self) -> List[proto.Event]:
        return [f.decode() for f in self.frames if f.msg_type == int(proto.MsgType.EVENT)]
