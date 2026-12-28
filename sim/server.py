"""Threaded TCP server exposing :class:`sim.robot_sim.RobotSimulator` over PigBear Link v1.

One background thread owns the fixed-step simulation loop and a ``select``
based socket loop (no per-client threads).  The simulation advances on a wall
clock matched to ``RobotConfig.dt`` in fixed increments, so timing is
deterministic in simulated time while the server stays real-time.

Per-client behaviour
--------------------
* on accept: one HELLO frame (seq 0), then periodic HEARTBEAT and TELEMETRY;
* incoming bytes go through ``StreamParser``; each CRC-valid COMMAND is passed
  to the robot safety supervisor and answered with an ACK carrying the same
  seq; EVENT frames are broadcast to every connected client;
* when the last client disconnects the robot is immediately made safe
  (disarmed, zero velocity targets, link-timeout fault latched if it was
  armed) in addition to the 500 ms watchdog that always runs in the model.
"""

from __future__ import annotations

import select
import socket
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Dict, List, Optional, Tuple, Union

import pigbear_protocol as proto

from .robot_sim import RobotConfig, RobotSimulator
from .scenarios import Scenario


class _Client:
    __slots__ = ("sock", "addr", "parser", "next_seq", "next_heartbeat", "next_telemetry", "last_rx", "connected_at")

    def __init__(self, sock: socket.socket, addr: Tuple[str, int]) -> None:
        self.sock = sock
        self.addr = addr
        self.parser = proto.StreamParser()
        self.next_seq = 0
        self.next_heartbeat = 0.0
        self.next_telemetry = 0.0
        self.last_rx = time.monotonic()
        self.connected_at = time.monotonic()


class RobotServer:
    """Real TCP server for the robot simulator (port 0 picks an ephemeral port)."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = proto.DEFAULT_TCP_PORT,
        scenario: Union[str, Scenario] = "normal",
        config: Optional[RobotConfig] = None,
        telemetry_hz: float = 20.0,
        heartbeat_hz: float = 5.0,
        seed: Optional[int] = None,
    ) -> None:
        if not 0 <= int(port) <= 65535:
            raise ValueError("port must be in 0..65535")
        if telemetry_hz <= 0 or heartbeat_hz <= 0:
            raise ValueError("telemetry_hz and heartbeat_hz must be positive")
        self.host = host
        self.requested_port = int(port)
        self.port = int(port)
        self.telemetry_hz = float(telemetry_hz)
        self.heartbeat_hz = float(heartbeat_hz)
        self.robot = RobotSimulator(scenario=scenario, seed=seed, config=config)
        self.event_log: Deque[Tuple[float, proto.Event]] = deque(maxlen=2000)
        self._clients: List[_Client] = []
        self._listener: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._fatal_error: Optional[BaseException] = None
        self._error_lock = threading.Lock()
        self._started_at: Optional[float] = None
        self.stats: Dict[str, int] = {
            "clients_connected": 0,
            "clients_disconnected": 0,
            "frames_rx": 0,
            "commands": 0,
            "events_emitted": 0,
            "send_failures": 0,
        }

    # ------------------------------------------------------------------ #
    # Lifecycle
    # ------------------------------------------------------------------ #
    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop_event.is_set()

    @property
    def uptime(self) -> float:
        return 0.0 if self._started_at is None else time.monotonic() - self._started_at

    @property
    def error(self) -> Optional[BaseException]:
        with self._error_lock:
            return self._fatal_error

    def start(self) -> "RobotServer":
        """Bind, listen and start the background loop; returns self."""
        if self._thread is not None and self._thread.is_alive():
            raise RuntimeError("server already running")
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind((self.host, self.requested_port))
            listener.listen(8)
            listener.setblocking(False)
        except Exception:
            listener.close()
            raise
        self._listener = listener
        self.port = int(listener.getsockname()[1])
        self._stop_event.clear()
        self._started_at = time.monotonic()
        self._thread = threading.Thread(target=self._run, name="pigbear-sim-server", daemon=True)
        self._thread.start()
        return self

    def stop(self, timeout: float = 3.0) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        self._thread = None
        # Thread closes sockets in finally; defensively close listener if thread never ran.
        listener = self._listener
        if listener is not None and thread is None:
            try:
                listener.close()
            except OSError:
                pass
            self._listener = None

    def __enter__(self) -> "RobotServer":
        return self.start()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()

    # ------------------------------------------------------------------ #
    # Main loop
    # ------------------------------------------------------------------ #
    def _run(self) -> None:
        assert self._listener is not None
        interval_t = 1.0 / self.telemetry_hz
        interval_hb = 1.0 / self.heartbeat_hz
        next_tick_wall = time.monotonic()
        try:
            while not self._stop_event.is_set():
                now_wall = time.monotonic()
                ticks = 0
                while not self._stop_event.is_set() and now_wall >= next_tick_wall and ticks < 100:
                    self.robot.step()
                    self._flush_events()
                    next_tick_wall += self.robot.config.dt
                    ticks += 1
                if ticks:
                    self._broadcast_periodic(interval_t, interval_hb)
                if next_tick_wall < now_wall - 0.5:
                    # Recover after a long stall without a burst of catch-up ticks.
                    next_tick_wall = now_wall

                timeout = next_tick_wall - time.monotonic()
                timeout = max(0.0, min(0.005, timeout))
                read_socks: List[socket.socket] = [self._listener]
                read_socks.extend(c.sock for c in self._clients)
                try:
                    readable, _, _ = select.select(read_socks, [], [], timeout)
                except (OSError, ValueError):
                    readable = []
                if self._listener in readable:
                    self._accept_clients()
                for client in list(self._clients):
                    if client.sock in readable:
                        self._read_client(client)
                self._flush_events()
        except Exception as exc:  # pragma: no cover - unexpected server failure
            with self._error_lock:
                self._fatal_error = exc
        finally:
            for client in list(self._clients):
                try:
                    client.sock.close()
                except OSError:
                    pass
            self._clients.clear()
            try:
                self._listener.close()
            except OSError:
                pass
            self._listener = None

    # ------------------------------------------------------------------ #
    # Client management
    # ------------------------------------------------------------------ #
    def _accept_clients(self) -> None:
        listener = self._listener
        if listener is None:
            return
        while True:
            try:
                conn, addr = listener.accept()
            except (BlockingIOError, InterruptedError):
                break
            except OSError:
                break
            conn.setblocking(False)
            try:
                conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass
            client = _Client(conn, addr)
            now = self.robot.now
            client.next_heartbeat = now + 1.0 / self.heartbeat_hz
            client.next_telemetry = now + 1.0 / self.telemetry_hz
            self._clients.append(client)
            self.stats["clients_connected"] += 1
            hello = proto.encode_message(self.robot.hello(), client.next_seq)
            client.next_seq = (client.next_seq + 1) & 0xFF
            if not self._send(client, hello):
                self._drop_client(client, "hello_send_failed")

    def _drop_client(self, client: _Client, reason: str = "") -> None:
        if client not in self._clients:
            return
        self._clients.remove(client)
        try:
            client.sock.close()
        except OSError:
            pass
        self.stats["clients_disconnected"] += 1
        if not self._clients:
            # Last client gone: make the robot safe immediately (server-side fallback).
            self.robot.on_link_lost()
            self._flush_events()

    def _send(self, client: _Client, data: bytes) -> bool:
        if client not in self._clients:
            return False
        view = memoryview(data)
        deadline = time.monotonic() + 1.0
        while len(view) > 0:
            try:
                sent = client.sock.send(view)
                if sent <= 0:
                    self.stats["send_failures"] += 1
                    self._drop_client(client, "send_zero")
                    return False
                view = view[sent:]
            except (BlockingIOError, InterruptedError):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self.stats["send_failures"] += 1
                    self._drop_client(client, "send_timeout")
                    return False
                try:
                    select.select([], [client.sock], [], min(remaining, 0.05))
                except (OSError, ValueError):
                    self.stats["send_failures"] += 1
                    self._drop_client(client, "send_select")
                    return False
            except (OSError, ValueError):
                self.stats["send_failures"] += 1
                self._drop_client(client, "send_error")
                return False
        return True

    def _send_message(self, client: _Client, message: proto.Message) -> bool:
        frame = proto.encode_message(message, client.next_seq)
        client.next_seq = (client.next_seq + 1) & 0xFF
        return self._send(client, frame)

    # ------------------------------------------------------------------ #
    # Receive path
    # ------------------------------------------------------------------ #
    def _read_client(self, client: _Client) -> None:
        if client not in self._clients:
            return
        try:
            data = client.sock.recv(4096)
        except (BlockingIOError, InterruptedError):
            return
        except OSError:
            self._drop_client(client, "recv_error")
            return
        if not data:
            self._drop_client(client, "closed")
            return
        client.last_rx = time.monotonic()
        try:
            frames = client.parser.feed(data)
        except Exception:
            self._drop_client(client, "parser_error")
            return
        self.stats["frames_rx"] += len(frames)
        for frame in frames:
            if client not in self._clients:
                break
            if frame.msg_type != int(proto.MsgType.COMMAND):
                continue
            try:
                command = frame.decode()
            except proto.ProtocolError:
                continue
            assert isinstance(command, proto.Command)
            self.stats["commands"] += 1
            status, detail = self.robot.handle_command(command, frame.seq)
            ack = proto.Ack(acked_seq=frame.seq, status=int(status), detail=int(detail))
            self._send_message(client, ack)
        self._flush_events()

    # ------------------------------------------------------------------ #
    # Transmit path
    # ------------------------------------------------------------------ #
    def _broadcast_periodic(self, interval_t: float, interval_hb: float) -> None:
        now = self.robot.now
        for client in list(self._clients):
            if now + 1e-9 >= client.next_telemetry:
                self._send_message(client, self.robot.telemetry())
                client.next_telemetry += interval_t
                if client.next_telemetry <= now:
                    client.next_telemetry = now + interval_t
            if client not in self._clients:
                continue
            if now + 1e-9 >= client.next_heartbeat:
                self._send_message(client, self.robot.heartbeat())
                client.next_heartbeat += interval_hb
                if client.next_heartbeat <= now:
                    client.next_heartbeat = now + interval_hb

    def _flush_events(self) -> None:
        events = self.robot.drain_events()
        if not events:
            return
        now = round(self.robot.now, 3)
        for event in events:
            self.event_log.append((now, event))
            self.stats["events_emitted"] += 1
            for client in list(self._clients):
                self._send_message(client, event)

    # ------------------------------------------------------------------ #
    # Observability
    # ------------------------------------------------------------------ #
    def snapshot(self) -> Dict[str, object]:
        return {
            "host": self.host,
            "port": self.port,
            "scenario": self.robot.scenario.name,
            "seed": self.robot.scenario.seed,
            "sim_time": round(self.robot.now, 3),
            "mode": self.robot.mode,
            "armed": self.robot.armed,
            "estop": self.robot.estop,
            "fault_flags": self.robot.fault_flags,
            "pose": self.robot.pose,
            "speed_mps": self.robot.speed_mps,
            "clients": len(self._clients),
            "stats": dict(self.stats),
        }


__all__ = ["RobotServer"]
