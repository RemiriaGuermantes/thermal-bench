"""Transport implementations: SCPI over TCP/serial/VISA and Modbus RTU."""
from __future__ import annotations

import socket
import threading
import time

from .base import PowerError, PowerLinkError


def _import_serial():
    try:
        import serial
    except ImportError as exc:  # pragma: no cover - exercised on bare installs
        raise PowerError(
            "未安装 pyserial。请执行 `pip install pyserial` 后重试。") from exc
    return serial


def _import_pyvisa():
    try:
        import pyvisa
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise PowerError(
            "该配置使用 VISA 接口。请安装 `pyvisa` 及一个 VISA 后端"
            "（例如 NI-VISA 或 `pyvisa-py`）后重试。") from exc
    return pyvisa


class ScpiTransport:
    """Write/query SCPI commands over raw TCP, serial, or VISA."""

    def __init__(self, config):
        self.config = dict(config)
        self.kind = self.config["type"]
        self.terminator = self.config.get("terminator", "\n")
        self._lock = threading.RLock()
        self._sock = None
        self._serial = None
        self._visa = None
        self._rm = None
        self._rx = bytearray()

    # ---------------------------------------------------------- lifecycle
    def open(self):
        with self._lock:
            if self.kind == "tcp":
                try:
                    self._sock = socket.create_connection(
                        (self.config["host"], int(self.config["port"])),
                        timeout=float(self.config.get("timeout", 2.0)))
                    self._sock.settimeout(float(self.config.get("timeout", 2.0)))
                    self._sock.setsockopt(socket.IPPROTO_TCP,
                                          socket.TCP_NODELAY, 1)
                except OSError as exc:
                    self._sock = None
                    raise PowerLinkError(
                        f"无法连接 {self.config['host']}:{self.config['port']}："
                        f"{exc}") from exc
                self._rx.clear()
                return
            if self.kind == "serial":
                serial = _import_serial()
                try:
                    self._serial = serial.Serial(
                        port=self.config["port"],
                        baudrate=int(self.config.get("baudrate", 115200)),
                        bytesize=int(self.config.get("bytesize", 8)),
                        parity=self.config.get("parity", "N"),
                        stopbits=float(self.config.get("stopbits", 1)),
                        timeout=float(self.config.get("timeout", 1.0)),
                        write_timeout=float(self.config.get("timeout", 1.0)))
                    self._serial.reset_input_buffer()
                    self._serial.reset_output_buffer()
                except Exception as exc:
                    self._serial = None
                    raise PowerLinkError(
                        f"无法打开串口 {self.config['port']}：{exc}") from exc
                self._rx.clear()
                return
            if self.kind == "visa":
                pyvisa = _import_pyvisa()
                try:
                    self._rm = pyvisa.ResourceManager()
                    self._visa = self._rm.open_resource(
                        self.config["resource"])
                    self._visa.timeout = int(
                        self.config.get("timeout_ms", 2000))
                    if self.terminator:
                        for attribute in ("write_termination",
                                          "read_termination"):
                            try:
                                setattr(self._visa, attribute,
                                        self.terminator)
                            except Exception:
                                pass
                except Exception as exc:
                    self._close_visa()
                    raise PowerLinkError(
                        f"无法打开 VISA 资源 {self.config['resource']}：{exc}"
                    ) from exc
                self._rx.clear()
                return
            raise PowerError(f"不支持的 SCPI 传输类型：{self.kind}")

    def close(self):
        with self._lock:
            if self._sock is not None:
                try:
                    self._sock.close()
                except OSError:
                    pass
                self._sock = None
            if self._serial is not None:
                try:
                    self._serial.close()
                except Exception:
                    pass
                self._serial = None
            self._close_visa()
            self._rx.clear()

    def _close_visa(self):
        if self._visa is not None:
            try:
                self._visa.close()
            except Exception:
                pass
            self._visa = None
        if self._rm is not None:
            try:
                self._rm.close()
            except Exception:
                pass
            self._rm = None

    @property
    def is_open(self):
        return bool(self._sock is not None or self._serial is not None
                    or self._visa is not None)

    def _require_open(self):
        if not self.is_open:
            raise PowerLinkError("SCPI 通信尚未连接")

    def write(self, command):
        """Write one command without waiting for a response."""
        with self._lock:
            self._require_open()
            command = str(command)
            if self.kind == "visa":
                try:
                    self._visa.write(command)
                except Exception as exc:
                    raise PowerLinkError(
                        f"VISA 发送失败：{exc}") from exc
                return
            data = (command + self.terminator).encode("ascii",
                                                       errors="replace")
            if self.kind == "tcp":
                try:
                    self._sock.sendall(data)
                except OSError as exc:
                    raise PowerLinkError(
                        f"网络发送失败：{exc}") from exc
            else:
                try:
                    self._serial.write(data)
                    self._serial.flush()
                except Exception as exc:
                    raise PowerLinkError(
                        f"串口发送失败：{exc}") from exc

    def query(self, command):
        """Send one command and return one response line."""
        with self._lock:
            self._require_open()
            command = str(command)
            if self.kind == "visa":
                try:
                    return str(self._visa.query(command)).strip()
                except Exception as exc:
                    raise PowerLinkError(
                        f"VISA 查询失败：{exc}") from exc

            if self.kind == "tcp":
                try:
                    self._sock.sendall(
                        (command + self.terminator).encode(
                            "ascii", errors="replace"))
                except OSError as exc:
                    raise PowerLinkError(
                        f"网络发送失败：{exc}") from exc
                return self._read_line_tcp()

            if self.kind == "serial":
                try:
                    self._serial.reset_input_buffer()
                    self._serial.write(
                        (command + self.terminator).encode(
                            "ascii", errors="replace"))
                    self._serial.flush()
                    data = self._serial.read_until(b"\n")
                except Exception as exc:
                    raise PowerLinkError(
                        f"串口查询失败：{exc}") from exc
                if not data:
                    raise PowerLinkError("等待仪器响应超时")
                return data.decode("ascii", errors="replace").strip()

            raise PowerError(f"不支持的 SCPI 传输类型：{self.kind}")

    def _read_line_tcp(self):
        timeout = float(self.config.get("timeout", 2.0))
        deadline = time.monotonic() + max(0.05, timeout)
        while b"\n" not in self._rx:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise PowerLinkError("等待仪器响应超时")
            try:
                self._sock.settimeout(remaining)
                chunk = self._sock.recv(4096)
            except OSError as exc:
                raise PowerLinkError(f"网络接收失败：{exc}") from exc
            if not chunk:
                raise PowerLinkError("仪器关闭了连接")
            self._rx.extend(chunk)
        index = self._rx.find(b"\n")
        line = bytes(self._rx[:index + 1])
        del self._rx[:index + 1]
        return line.decode("ascii", errors="replace").strip()


def crc16_modbus(data):
    """Modbus RTU CRC-16 (little-endian on the wire)."""
    crc = 0xFFFF
    for value in data:
        crc ^= value
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc & 0xFFFF


class ModbusRtuClient:
    """Minimal Modbus RTU serial master (03/04 reads, 05/06 writes)."""

    def __init__(self, config, unit_id=1):
        self.config = dict(config)
        self.unit_id = int(unit_id)
        self._lock = threading.RLock()
        self._serial = None

    def open(self):
        with self._lock:
            serial = _import_serial()
            try:
                self._serial = serial.Serial(
                    port=self.config["port"],
                    baudrate=int(self.config.get("baudrate", 115200)),
                    bytesize=int(self.config.get("bytesize", 8)),
                    parity=self.config.get("parity", "N"),
                    stopbits=float(self.config.get("stopbits", 1)),
                    timeout=float(self.config.get("timeout", 0.5)),
                    write_timeout=float(self.config.get("timeout", 0.5)))
                self._serial.reset_input_buffer()
                self._serial.reset_output_buffer()
            except Exception as exc:
                self._serial = None
                raise PowerLinkError(
                    f"无法打开串口 {self.config['port']}：{exc}") from exc

    def close(self):
        with self._lock:
            if self._serial is not None:
                try:
                    self._serial.close()
                except Exception:
                    pass
                self._serial = None

    @property
    def is_open(self):
        return self._serial is not None

    def _require_open(self):
        if self._serial is None:
            raise PowerLinkError("Modbus 通信尚未连接")

    @staticmethod
    def _frame(payload):
        crc = crc16_modbus(payload)
        return payload + bytes((crc & 0xFF, (crc >> 8) & 0xFF))

    @staticmethod
    def _check_response(response, expected_length, unit_id, function):
        if len(response) < 5:
            raise PowerError("Modbus 响应过短")
        if response[0] != unit_id:
            raise PowerError(
                f"Modbus 从站地址不匹配：{response[0]} != {unit_id}")
        if response[1] & 0x80:
            raise PowerError(
                f"Modbus 异常响应：功能码 {response[1] & 0x7F:#04x}，"
                f"异常码 {response[2]}")
        if response[1] != function:
            raise PowerError("Modbus 响应功能码不匹配")
        if len(response) != expected_length:
            raise PowerError("Modbus 响应长度不匹配")
        expected_crc = crc16_modbus(response[:-2])
        actual_crc = response[-2] | (response[-1] << 8)
        if expected_crc != actual_crc:
            raise PowerError("Modbus CRC 校验失败")

    def _read_two_then_rest(self):
        self._serial.reset_input_buffer()
        data = self._serial.read(2)
        if len(data) < 2:
            raise PowerLinkError("等待 Modbus 响应超时")
        if data[1] & 0x80:
            data += self._serial.read(3)
            self._check_response(data, 5, self.unit_id, data[1] & 0x7F)
        elif data[1] in (5, 6):
            data += self._serial.read(6)
            self._check_response(data, 8, self.unit_id, data[1])
        elif data[1] in (1, 3, 4):
            count = self._serial.read(1)
            data += count
            if len(count) != 1:
                raise PowerLinkError("等待 Modbus 响应超时")
            body = self._serial.read(count[0] + 2)
            data += body
            self._check_response(data, 5 + count[0], self.unit_id, data[1])
        else:
            raise PowerError(f"不支持的 Modbus 功能码：{data[1]:#04x}")
        return data

    def read_registers(self, address, count=1, function=3):
        with self._lock:
            self._require_open()
            if function not in (3, 4):
                raise PowerError("Modbus 读取只支持功能码 03/04")
            if not (1 <= count <= 125):
                raise PowerError("Modbus 读取数量超出范围")
            payload = bytes((self.unit_id, function,
                             (address >> 8) & 0xFF, address & 0xFF,
                             (count >> 8) & 0xFF, count & 0xFF))
            try:
                self._serial.write(self._frame(payload))
                self._serial.flush()
                response = self._read_two_then_rest()
            except PowerError:
                raise
            except Exception as exc:
                raise PowerLinkError(f"Modbus 通信失败：{exc}") from exc
            data = response[3:3 + response[2]]
            if response[2] != count * 2:
                raise PowerError("Modbus 读取字节数不匹配")
            return [(data[2 * i] << 8) | data[2 * i + 1]
                    for i in range(count)]

    def read_coils(self, address, count=1):
        with self._lock:
            self._require_open()
            if not (1 <= count <= 2000):
                raise PowerError("Modbus 线圈读取数量超出范围")
            payload = bytes((self.unit_id, 1,
                             (address >> 8) & 0xFF, address & 0xFF,
                             (count >> 8) & 0xFF, count & 0xFF))
            try:
                self._serial.write(self._frame(payload))
                self._serial.flush()
                response = self._read_two_then_rest()
            except PowerError:
                raise
            except Exception as exc:
                raise PowerLinkError(f"Modbus 通信失败：{exc}") from exc
            byte_count = response[2]
            expected = (count + 7) // 8
            if byte_count != expected:
                raise PowerError("Modbus 线圈读取字节数不匹配")
            data = response[3:3 + byte_count]
            return [(data[index // 8] >> (index % 8)) & 1
                    for index in range(count)]

    def write_register(self, address, value, function=6):
        with self._lock:
            self._require_open()
            if function not in (5, 6):
                raise PowerError("Modbus 写入只支持功能码 05/06")
            if not (0 <= address <= 0xFFFF):
                raise PowerError("Modbus 地址超出范围")
            if function == 5:
                if value in (1, 0xFF00):
                    value = 0xFF00
                elif value in (0, 0x0000):
                    value = 0x0000
                else:
                    raise PowerError("线圈写入值必须为 0/1")
            elif not (0 <= value <= 0xFFFF):
                raise PowerError("Modbus 寄存器值超出 0–65535")
            payload = bytes((self.unit_id, function,
                             (address >> 8) & 0xFF, address & 0xFF,
                             (value >> 8) & 0xFF, value & 0xFF))
            try:
                self._serial.write(self._frame(payload))
                self._serial.flush()
                response = self._read_two_then_rest()
            except PowerError:
                raise
            except Exception as exc:
                raise PowerLinkError(f"Modbus 通信失败：{exc}") from exc
            if response[:6] != payload:
                raise PowerError("Modbus 写入回显不匹配")
