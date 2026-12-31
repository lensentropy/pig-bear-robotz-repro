"""Byte-stream transports for the host: non-blocking TCP socket and pyserial port.

Both transports expose the same tiny interface (``open``/``read``/``write``/
``close``/``is_open``/``description``) so the upper layers use one encoder and
one decoder regardless of the physical link.
"""

from __future__ import annotations

import select
import socket
import time
from typing import Optional, Tuple, Union
from urllib.parse import parse_qs, urlparse


class TransportError(ConnectionError):
    """Raised when the underlying link fails or is closed by the peer."""


class TcpTransport:
    """Non-blocking TCP client transport (e.g. ``tcp://127.0.0.1:8765``)."""

    kind = "tcp"

    def __init__(self, host: str = "127.0.0.1", port: int = 8765, connect_timeout: float = 2.0, write_timeout: float = 1.0) -> None:
        self.host = str(host)
        self.port = int(port)
        self.connect_timeout = float(connect_timeout)
        self.write_timeout = float(write_timeout)
        self._sock: Optional[socket.socket] = None

    @property
    def description(self) -> str:
        return f"tcp://{self.host}:{self.port}"

    @property
    def is_open(self) -> bool:
        return self._sock is not None

    def open(self) -> None:
        if self._sock is not None:
            return
        try:
            sock = socket.create_connection((self.host, self.port), timeout=self.connect_timeout)
        except OSError as exc:
            raise TransportError(f"无法连接 {self.description}: {exc}") from exc
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        sock.setblocking(False)
        self._sock = sock

    def read(self, max_bytes: int = 4096) -> bytes:
        sock = self._sock
        if sock is None:
            raise TransportError("transport is closed")
        try:
            data = sock.recv(max_bytes)
        except (BlockingIOError, InterruptedError):
            return b""
        except OSError as exc:
            raise TransportError(f"TCP 读取失败: {exc}") from exc
        if data == b"":
            raise TransportError("对端关闭了 TCP 连接")
        return data

    def write(self, data: bytes) -> None:
        sock = self._sock
        if sock is None:
            raise TransportError("transport is closed")
        view = memoryview(data)
        deadline = time.monotonic() + self.write_timeout
        while len(view) > 0:
            try:
                sent = sock.send(view)
                if sent <= 0:
                    raise TransportError("TCP 发送返回 0")
                view = view[sent:]
            except (BlockingIOError, InterruptedError):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TransportError("TCP 发送超时")
                try:
                    select.select([], [sock], [], min(remaining, 0.05))
                except (OSError, ValueError) as exc:
                    raise TransportError(f"TCP 发送等待失败: {exc}") from exc
            except OSError as exc:
                raise TransportError(f"TCP 发送失败: {exc}") from exc

    def close(self) -> None:
        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


class SerialTransport:
    """pyserial transport (115200 8N1 by default), non-blocking reads.

    pyserial is imported lazily so importing the host package never requires a
    serial port or the package unless a serial connection is actually opened.
    """

    kind = "serial"

    def __init__(self, port: str = "COM3", baudrate: int = 115200, read_timeout: float = 0.0, write_timeout: float = 1.0) -> None:
        self.port = str(port)
        self.baudrate = int(baudrate)
        self.read_timeout = float(read_timeout)
        self.write_timeout = float(write_timeout)
        self._ser = None

    @property
    def description(self) -> str:
        return f"serial://{self.port}@{self.baudrate}"

    @property
    def is_open(self) -> bool:
        return bool(self._ser is not None and getattr(self._ser, "is_open", False))

    def open(self) -> None:
        if self._ser is not None:
            return
        try:
            import serial  # type: ignore
        except ImportError as exc:  # pragma: no cover - environment has pyserial
            raise TransportError(f"未安装 pyserial，无法打开串口: {exc}") from exc
        try:
            ser = serial.Serial()
            ser.port = self.port
            ser.baudrate = self.baudrate
            ser.bytesize = serial.EIGHTBITS
            ser.parity = serial.PARITY_NONE
            ser.stopbits = serial.STOPBITS_ONE
            ser.timeout = self.read_timeout
            ser.write_timeout = self.write_timeout
            ser.open()
        except Exception as exc:  # serial.SerialException / OSError
            raise TransportError(f"无法打开串口 {self.port}: {exc}") from exc
        self._ser = ser

    def read(self, max_bytes: int = 4096) -> bytes:
        ser = self._ser
        if ser is None:
            raise TransportError("serial transport is closed")
        try:
            waiting = int(getattr(ser, "in_waiting", 0) or 0)
            if waiting <= 0:
                return b""
            data = ser.read(min(max_bytes, waiting))
        except Exception as exc:
            raise TransportError(f"串口读取失败: {exc}") from exc
        return bytes(data or b"")

    def write(self, data: bytes) -> None:
        ser = self._ser
        if ser is None:
            raise TransportError("serial transport is closed")
        try:
            if ser.write(data) != len(data):
                raise OSError("串口帧写入不完整")
            ser.flush()
        except Exception as exc:
            raise TransportError(f"串口写入失败: {exc}") from exc

    def close(self) -> None:
        ser = self._ser
        self._ser = None
        if ser is not None:
            try:
                ser.close()
            except Exception:
                pass


def parse_endpoint(url: str, connect_timeout: float = 2.0):
    """Create a transport from ``tcp://host:port``, ``serial://COM3?baud=115200``,
    ``serial:///dev/ttyUSB0`` or a bare serial port name like ``COM3``."""
    text = str(url).strip()
    if text.lower().startswith("tcp://"):
        parsed = urlparse(text)
        host = parsed.hostname or "127.0.0.1"
        try:
            port = parsed.port or 8765
        except ValueError as exc:
            raise TransportError(f"无效的 TCP 端点: {text}") from exc
        return TcpTransport(host, port, connect_timeout=connect_timeout)
    if text.lower().startswith("serial://"):
        parsed = urlparse(text)
        if parsed.netloc:
            port = parsed.netloc
        else:
            raw_path = parsed.path or ""
            # ``serial:///dev/ttyUSB0`` keeps its absolute POSIX path, while
            # ``serial:///COM3`` is really ``COM3``.
            if raw_path.startswith("/") and raw_path.count("/") == 1:
                port = raw_path.lstrip("/")
            else:
                port = raw_path
        if ":" in port and not port.startswith("COM"):
            port = port.split(":")[0]
        query = parse_qs(parsed.query)
        try:
            baud = int(query.get("baud", ["115200"])[0])
        except ValueError:
            baud = 115200
        if not port:
            raise TransportError(f"串口端点缺少端口名: {text}")
        return SerialTransport(port, baud)
    if text:
        return SerialTransport(text)
    raise TransportError("空的连接端点")


Transport = Union[TcpTransport, SerialTransport]

__all__ = ["TransportError", "TcpTransport", "SerialTransport", "Transport", "parse_endpoint"]
