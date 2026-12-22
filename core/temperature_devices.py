"""通用 Modbus RTU 测温设备、配置、检测与角色映射。

设备类型由 ``temperature_profiles/*.json`` 描述；软件另外内置当前随附的
PT1000 四通道模块。每个物理设备只识别前四路（超出四路的部分在软件里忽略），
但设备自身的总通道数由配置中的 ``channel_count`` 给出。

测量系统只使用全局唯一的加热端、冷端和（可选）环境端；实时监测另外可以
显示一个全局唯一的自定义通道。各通道由用户在设备页指定。
"""
from __future__ import annotations

import json
import math
import os
import pathlib
import re
import struct
import sys
import tempfile
from dataclasses import dataclass, field

from core import i18n
from core.runtime import app_root

MAX_CHANNELS = 4
ROLE_ORDER = ("hot", "cold", "ambient", "custom")
MEASUREMENT_ROLES = ("hot", "cold", "ambient")
MONITOR_ROLES = ("hot", "cold", "ambient", "custom")
ALL_ROLE_KEYS = ("hot", "cold", "ambient", "custom", "unused")
ROLE_LABELS = {
    "hot": i18n.t("加热端"),
    "cold": i18n.t("冷端"),
    "ambient": i18n.t("环境"),
    "custom": i18n.t("自定义"),
    "unused": i18n.t("未使用"),
}
ROLE_KEYS = {label: key for key, label in ROLE_LABELS.items()}
ROLE_COLOR_TOKENS = {
    "hot": "BRICK",
    "cold": "INK",
    "ambient": "GOLD",
    "custom": "SILVER",
    "unused": "MUTED",
}
ROLE_LIMITS = {"hot": 1, "cold": 1, "ambient": 1, "custom": 1}
DEFAULT_ROLE_BY_INDEX = {0: "hot", 1: "cold", 2: "unused", 3: "ambient"}

PROFILE_FOLDER_NAME = "temperature_profiles"
DEVICE_FILE_NAME = "temperature_devices.json"

# data_type -> (register count, struct format without endian marker)
DATA_TYPES = {
    "int16": (1, "h"),
    "uint16": (1, "H"),
    "int32": (2, "i"),
    "uint32": (2, "I"),
    "float32": (2, "f"),
}


class TemperatureError(RuntimeError):
    """温度设备配置、通信或数据错误。"""


def normalize_port(port):
    text = str(port or "").strip()
    if re.fullmatch(r"(?i)com\d+", text):
        return text.upper()
    return text


def role_label(role):
    return ROLE_LABELS.get(role, str(role))


def role_color_token(role):
    return ROLE_COLOR_TOKENS.get(role, "MUTED")


@dataclass(frozen=True)
class SerialSettings:
    baudrate: int = 9600
    bytesize: int = 8
    parity: str = "N"
    stopbits: float = 1.0
    timeout: float = 0.3


@dataclass(frozen=True)
class ChannelDecoder:
    offset: int
    data_type: str
    word_order: str = "big"
    byte_order: str = "big"
    scale: float = 1.0
    bias: float = 0.0

    @property
    def register_count(self):
        return DATA_TYPES[self.data_type][0]


@dataclass(frozen=True)
class IdentifySpec:
    function: int
    address: int
    registers: int
    expected: tuple[int, ...]


@dataclass(frozen=True)
class TemperatureProfile:
    id: str
    label: str
    description: str
    channel_count: int
    serial: SerialSettings
    default_unit_id: int
    read_function: int
    read_address: int
    read_channels: tuple[ChannelDecoder, ...]
    fault_values: tuple[float, ...] = ()
    fault_bytes: tuple[bytes, ...] = ()
    identify: IdentifySpec | None = None
    plausible_range: tuple[float, float] = (-200.0, 850.0)
    builtin: bool = False

    @property
    def recognized_count(self):
        return min(int(self.channel_count), MAX_CHANNELS)

    @property
    def channels(self):
        return self.read_channels[:self.recognized_count]

    @property
    def register_count(self):
        return max(ch.offset + ch.register_count for ch in self.channels)


@dataclass
class ChannelSetting:
    role: str = "unused"
    name: str = ""


@dataclass
class DeviceConfig:
    port: str
    profile_id: str
    unit_id: int = 1
    channels: list[ChannelSetting] = field(default_factory=list)


@dataclass(frozen=True)
class RoleBinding:
    role: str
    port: str
    profile_id: str
    profile_label: str
    unit_id: int
    channel_index: int
    channel_count: int
    recognized_count: int
    custom_name: str = ""
    profile: TemperatureProfile | None = None

    @property
    def channel_label(self):
        return f"CH{self.channel_index + 1}"

    @property
    def device_label(self):
        return f"{self.port}·{self.channel_label}"

    @property
    def display_name(self):
        if self.role == "custom":
            return self.custom_name or ROLE_LABELS["custom"]
        return role_label(self.role)


@dataclass
class DetectionResult:
    scanned_ports: list[str]
    online_ports: list[str]
    added_ports: list[str]
    profile_errors: list[str]
    errors: list[str] = field(default_factory=list)


# ------------------------------------------------------------------ 内置配置

def _builtin_pt1000_profile():
    channels = tuple(
        ChannelDecoder(offset=i * 2, data_type="float32",
                       word_order="big", byte_order="big")
        for i in range(4)
    )
    return TemperatureProfile(
        id="pt1000_4ch",
        label=i18n.t("PT1000 四通道模块"),
        description=i18n.t("随附的四通道 PT1000 Modbus RTU 模块（功能码 04、"
                           "起始地址 0、4 个 32 位浮点通道）。"),
        channel_count=4,
        serial=SerialSettings(baudrate=9600, bytesize=8, parity="N",
                              stopbits=1.0, timeout=0.3),
        default_unit_id=1,
        read_function=4,
        read_address=0,
        read_channels=channels,
        fault_values=(65535.0,),
        fault_bytes=(bytes.fromhex("477fff00"), bytes.fromhex("0000ffff")),
        plausible_range=(-200.0, 850.0),
        builtin=True,
    )


BUILTIN_PROFILE = _builtin_pt1000_profile()


def profile_directory():
    return app_root() / PROFILE_FOLDER_NAME


def device_file_path():
    return app_root() / DEVICE_FILE_NAME


def ensure_profile_directory():
    directory = profile_directory()
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return directory


# ------------------------------------------------------------------ JSON 读取

def _text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} 必须是非空字符串")
    return value.strip()


def _integer(value, name, minimum=None, maximum=None):
    if isinstance(value, bool):
        raise ValueError(f"{name} 必须是整数")
    if isinstance(value, float) and not value.is_integer():
        raise ValueError(f"{name} 必须是整数")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} 必须是整数") from None
    if minimum is not None and number < minimum:
        raise ValueError(f"{name} 不能小于 {minimum}")
    if maximum is not None and number > maximum:
        raise ValueError(f"{name} 不能大于 {maximum}")
    return number


def _number(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} 必须是数字")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} 必须是有限数")
    return number


def _serial_settings(data):
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ValueError("serial 必须是对象")
    baudrate = _integer(data.get("baudrate", 9600),
                        "serial.baudrate", minimum=1, maximum=4000000)
    bytesize = _integer(data.get("bytesize", 8),
                        "serial.bytesize", minimum=5, maximum=8)
    parity = str(data.get("parity", "N")).upper()
    if parity not in ("N", "E", "O", "M", "S"):
        raise ValueError("serial.parity 只能是 N/E/O/M/S")
    stopbits = _number(data.get("stopbits", 1), "serial.stopbits")
    if stopbits not in (1.0, 1.5, 2.0):
        raise ValueError("serial.stopbits 只能是 1、1.5 或 2")
    timeout = _number(data.get("timeout", 0.3), "serial.timeout")
    if timeout <= 0:
        raise ValueError("serial.timeout 必须大于 0")
    return SerialSettings(baudrate=baudrate, bytesize=bytesize, parity=parity,
                          stopbits=stopbits, timeout=timeout)


def _channel_decoder(data, index):
    if not isinstance(data, dict):
        raise ValueError(f"read.channels[{index}] 必须是对象")
    offset = _integer(data.get("offset", 0),
                      f"read.channels[{index}].offset",
                      minimum=0, maximum=124)
    data_type = str(data.get("type", "")).strip().lower()
    if data_type not in DATA_TYPES:
        raise ValueError(
            f"read.channels[{index}].type 只支持 {sorted(DATA_TYPES)}")
    word_order = str(data.get("word_order", "big")).lower()
    if word_order not in ("big", "little"):
        raise ValueError(
            f"read.channels[{index}].word_order 只能是 big 或 little")
    byte_order = str(data.get("byte_order", "big")).lower()
    if byte_order not in ("big", "little"):
        raise ValueError(
            f"read.channels[{index}].byte_order 只能是 big 或 little")
    scale = _number(data.get("scale", 1.0),
                    f"read.channels[{index}].scale")
    bias = _number(data.get("bias", 0.0),
                   f"read.channels[{index}].bias")
    return ChannelDecoder(offset=offset, data_type=data_type,
                          word_order=word_order, byte_order=byte_order,
                          scale=scale, bias=bias)


def _identify_spec(data):
    if data is None:
        return None
    if not isinstance(data, dict):
        raise ValueError("identify 必须是对象")
    function = _integer(data.get("function", 4), "identify.function",
                        minimum=3, maximum=4)
    address = _integer(data.get("address"), "identify.address",
                       minimum=0, maximum=65535)
    registers = _integer(data.get("registers"), "identify.registers",
                         minimum=1, maximum=125)
    expected = data.get("expected")
    if not isinstance(expected, list) or len(expected) != registers:
        raise ValueError("identify.expected 的长度必须等于 identify.registers")
    values = tuple(_integer(value, "identify.expected",
                            minimum=0, maximum=65535) for value in expected)
    return IdentifySpec(function=function, address=address,
                        registers=registers, expected=values)


def _profile_from_json(data):
    if not isinstance(data, dict):
        raise ValueError("顶层必须是 JSON 对象")
    profile_id = _text(data.get("id"), "id")
    if profile_id == BUILTIN_PROFILE.id:
        raise ValueError("id 不能使用内置配置保留值")
    label = _text(data.get("label"), "label")
    channel_count = _integer(data.get("channel_count"), "channel_count",
                             minimum=1, maximum=256)
    recognized = min(channel_count, MAX_CHANNELS)
    serial = _serial_settings(data.get("serial"))
    default_unit_id = _integer(data.get("default_unit_id", 1),
                               "default_unit_id", minimum=1, maximum=247)
    read = data.get("read")
    if not isinstance(read, dict):
        raise ValueError("read 必须是对象")
    function = _integer(read.get("function"), "read.function",
                        minimum=3, maximum=4)
    address = _integer(read.get("address"), "read.address",
                       minimum=0, maximum=65535)
    raw_channels = read.get("channels")
    if not isinstance(raw_channels, list) or len(raw_channels) < recognized:
        raise ValueError(
            f"read.channels 至少需要 {recognized} 项（软件识别前四路）")
    channels = tuple(_channel_decoder(item, index)
                     for index, item in enumerate(raw_channels))
    fault_values = []
    for value in read.get("fault_values", []) or []:
        fault_values.append(_number(value, "read.fault_values"))
    fault_bytes = []
    for value in read.get("fault_bytes", []) or []:
        if not isinstance(value, str) or len(value) < 2 or len(value) % 2:
            raise ValueError("read.fault_bytes 必须是以字节为单位的十六进制字符串")
        try:
            pattern = bytes.fromhex(value)
        except ValueError:
            raise ValueError(f"read.fault_bytes 无效：{value!r}") from None
        fault_bytes.append(pattern)
    plausible = data.get("plausible_range", [-200.0, 850.0])
    if (not isinstance(plausible, (list, tuple)) or len(plausible) != 2
            or not all(isinstance(v, (int, float)) and not isinstance(v, bool)
                       for v in plausible)):
        raise ValueError("plausible_range 必须是 [下限, 上限]")
    low, high = float(plausible[0]), float(plausible[1])
    if not (math.isfinite(low) and math.isfinite(high) and low < high):
        raise ValueError("plausible_range 下限必须小于上限")
    identify = _identify_spec(data.get("identify"))
    profile = TemperatureProfile(
        id=profile_id,
        label=label,
        description=str(data.get("description", "") or "").strip(),
        channel_count=channel_count,
        serial=serial,
        default_unit_id=default_unit_id,
        read_function=function,
        read_address=address,
        read_channels=channels,
        fault_values=tuple(fault_values),
        fault_bytes=tuple(fault_bytes),
        identify=identify,
        plausible_range=(low, high),
        builtin=False,
    )
    if not (1 <= profile.register_count <= 125):
        raise ValueError(
            f"识别通道占用寄存器数 {profile.register_count} 超出 1–125")
    return profile


def validate_profile_data(data):
    """Validate one user profile object without writing a file."""
    return _profile_from_json(data)


def find_profile_file(profile_id, directory=None):
    """Return the top-level JSON file describing a user profile, if any."""
    folder = pathlib.Path(directory) if directory is not None \
        else profile_directory()
    if not folder.exists():
        return None
    for path in sorted(folder.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception:
            continue
        if isinstance(data, dict) and str(data.get("id", "")) == str(profile_id):
            return path
    return None


def load_profiles(directory=None):
    directory = (pathlib.Path(directory) if directory is not None
                 else profile_directory())
    profiles = [BUILTIN_PROFILE]
    errors = []
    seen_ids = {BUILTIN_PROFILE.id}
    seen_labels = {BUILTIN_PROFILE.label}
    if directory.exists():
        try:
            files = sorted(directory.glob("*.json"))
        except OSError as exc:
            files = []
            errors.append(f"{directory}: {exc}")
        for path in files:
            try:
                data = json.loads(path.read_text(encoding="utf-8-sig"))
                profile = _profile_from_json(data)
            except Exception as exc:
                errors.append(f"{path.name}: {exc}")
                continue
            if profile.id in seen_ids:
                errors.append(f"{path.name}: id 重复：{profile.id}")
                continue
            if profile.label in seen_labels:
                errors.append(f"{path.name}: label 重复：{profile.label}")
                continue
            seen_ids.add(profile.id)
            seen_labels.add(profile.label)
            profiles.append(profile)
    return profiles, errors


# ------------------------------------------------------------------ Modbus 通信

def _serial_module():
    try:
        import serial
        return serial
    except ImportError:
        vendor = pathlib.Path(__file__).resolve().parent.parent / "vendor"
        if vendor.is_dir() and str(vendor) not in sys.path:
            sys.path.insert(0, str(vendor))
        import serial
        return serial


def _open_serial(port, settings):
    serial = _serial_module()
    try:
        ser = serial.Serial(
            port=port,
            baudrate=settings.baudrate,
            bytesize=settings.bytesize,
            parity=settings.parity,
            stopbits=settings.stopbits,
            timeout=settings.timeout,
            write_timeout=settings.timeout,
        )
        ser.reset_input_buffer()
        return ser
    except Exception as exc:
        raise TemperatureError(f"无法打开串口 {port}：{exc}") from exc


def _crc16(data):
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return struct.pack("<H", crc)


def _read_exact(ser, count):
    data = bytearray()
    while len(data) < count:
        chunk = ser.read(count - len(data))
        if not chunk:
            break
        data.extend(chunk)
    return bytes(data)


def _read_registers(ser, unit_id, function, address, count):
    if function not in (3, 4):
        raise TemperatureError("只支持 Modbus 功能码 03/04")
    if not (1 <= count <= 125):
        raise TemperatureError("Modbus 寄存器数量必须在 1–125")
    request = struct.pack(">BBHH", int(unit_id), int(function),
                          int(address), int(count))
    request += _crc16(request)
    try:
        ser.reset_input_buffer()
        ser.write(request)
        ser.flush()
        head = _read_exact(ser, 3)
        if len(head) < 3:
            raise TemperatureError("等待 Modbus 响应超时")
        if head[0] != unit_id:
            raise TemperatureError(
                f"Modbus 从站地址不匹配：{head[0]} != {unit_id}")
        if head[1] & 0x80:
            tail = _read_exact(ser, 2)
            frame = head + tail
            if len(frame) != 5 or _crc16(frame[:-2]) != frame[-2:]:
                raise TemperatureError("Modbus 异常响应 CRC/长度错误")
            raise TemperatureError(
                f"Modbus 异常响应：功能码 {head[1] & 0x7F:#04x}，"
                f"异常码 {head[2]}")
        if head[1] != function:
            raise TemperatureError("Modbus 响应功能码不匹配")
        byte_count = head[2]
        if byte_count != count * 2:
            raise TemperatureError(
                f"Modbus 字节数不匹配：期望 {count * 2}，收到 {byte_count}")
        tail = _read_exact(ser, byte_count + 2)
        frame = head + tail
        if len(frame) != 5 + byte_count or _crc16(frame[:-2]) != frame[-2:]:
            raise TemperatureError("Modbus 响应 CRC/长度错误")
    except TemperatureError:
        raise
    except Exception as exc:
        raise TemperatureError(f"串口通信失败：{exc}") from exc
    payload = frame[3:3 + byte_count]
    return [int.from_bytes(payload[i:i + 2], "big")
            for i in range(0, len(payload), 2)]


def _channel_raw(registers, decoder):
    start = decoder.offset * 2
    size = decoder.register_count * 2
    raw = bytearray()
    for register in registers:
        raw.extend(int(register).to_bytes(2, "big"))
    return bytes(raw[start:start + size])


def _decode_raw(raw, decoder):
    """按字节序/字序解码一个通道，返回 (raw_numeric, scaled_value)。"""
    data = bytearray(raw)
    if decoder.byte_order == "little":
        for index in range(0, len(data), 2):
            data[index], data[index + 1] = data[index + 1], data[index]
    if len(data) == 4 and decoder.word_order == "little":
        data = bytearray(data[2:] + data[:2])
    fmt = DATA_TYPES[decoder.data_type][1]
    try:
        raw_numeric = struct.unpack(">" + fmt, bytes(data))[0]
    except struct.error as exc:
        raise TemperatureError(f"通道数据长度错误：{exc}") from exc
    if isinstance(raw_numeric, float) and not math.isfinite(raw_numeric):
        return raw_numeric, None
    final = raw_numeric * decoder.scale + decoder.bias
    if not math.isfinite(float(final)):
        return raw_numeric, None
    return raw_numeric, float(final)


def decode_channels(registers, profile):
    """从寄存器列表解码识别通道；断线/故障为 None。"""
    result = []
    for decoder in profile.channels:
        raw = _channel_raw(registers, decoder)
        if any(raw == pattern for pattern in profile.fault_bytes):
            result.append(None)
            continue
        raw_numeric, final = _decode_raw(raw, decoder)
        if final is None:
            result.append(None)
            continue
        fault = False
        for value in profile.fault_values:
            if final == value:
                fault = True
                break
            try:
                if raw_numeric == value:
                    fault = True
                    break
            except TypeError:
                pass
        result.append(None if fault else final)
    return result


def read_registers_serial(ser, profile, unit_id):
    count = profile.register_count
    return _read_registers(ser, unit_id, profile.read_function,
                           profile.read_address, count)


def read_channels_from_serial(ser, profile, unit_id):
    registers = read_registers_serial(ser, profile, unit_id)
    return decode_channels(registers, profile)


def read_device_channels(port, profile, unit_id):
    ser = _open_serial(port, profile.serial)
    try:
        return read_channels_from_serial(ser, profile, unit_id)
    finally:
        try:
            ser.close()
        except Exception:
            pass


def _identify_matches(ser, profile, unit_id):
    if profile.identify is None:
        return True
    registers = _read_registers(
        ser, unit_id, profile.identify.function,
        profile.identify.address, profile.identify.registers)
    return tuple(registers) == tuple(profile.identify.expected)


def _probe_device(port, profile, unit_id, *, configured=False):
    """打开设备并读取通道；失败返回 (False, None)。

    新设备检测时，无 identify 的用户配置必须至少有一个可解释的读数；
    内置 PT1000 配置允许四个传感器都开路但仍视为识别成功。已配置设备
    验证只需通信帧有效。
    """
    try:
        ser = _open_serial(port, profile.serial)
    except TemperatureError:
        return False, None
    try:
        if profile.identify is not None:
            if not _identify_matches(ser, profile, unit_id):
                return False, None
            values = read_channels_from_serial(ser, profile, unit_id)
            return True, values
        values = read_channels_from_serial(ser, profile, unit_id)
    except TemperatureError:
        return False, None
    finally:
        try:
            ser.close()
        except Exception:
            pass
    if configured:
        return True, values
    if profile.builtin:
        return True, values
    low, high = profile.plausible_range
    if any(value is not None and low <= value <= high for value in values):
        return True, values
    return False, None


class _DeviceLink:
    def __init__(self, port, profile, unit_id):
        self.port = port
        self.profile = profile
        self.unit_id = unit_id
        self.ser = None

    def open(self):
        self.ser = _open_serial(self.port, self.profile.serial)

    def read_channels(self):
        if self.ser is None:
            raise TemperatureError("设备串口尚未打开")
        return read_channels_from_serial(self.ser, self.profile, self.unit_id)

    def close(self):
        ser, self.ser = self.ser, None
        if ser is not None:
            try:
                ser.close()
            except Exception:
                pass


class TemperatureRoleSource:
    """把多台设备的物理通道映射成固定的全局角色序列。"""

    def __init__(self, bindings, roles):
        self.roles = tuple(roles)
        self._binding_by_role = dict(bindings)
        self._links = {}
        for role in self.roles:
            binding = self._binding_by_role.get(role)
            if binding is None:
                continue
            profile = getattr(binding, "profile", None)
            if profile is None:
                raise TemperatureError(
                    f"{role_label(role)} 的设备配置缺失")
            port = normalize_port(binding.port)
            if port not in self._links:
                self._links[port] = _DeviceLink(
                    port, profile, binding.unit_id)
        self.name = "+".join(sorted(self._links)) or "未配置"
        self.role_count = len(self.roles)

    def open(self):
        """打开所有参与本次采集的设备串口。"""
        opened = []
        try:
            for link in self._links.values():
                link.open()
                opened.append(link)
        except Exception:
            for link in opened:
                link.close()
            raise

    def close(self):
        for link in self._links.values():
            link.close()

    def read(self, _t, _period):
        values = []
        per_port = {}
        for port, link in self._links.items():
            try:
                per_port[port] = link.read_channels()
            except Exception as exc:
                raise TemperatureError(
                    f"{port}（{link.profile.label}）读取失败：{exc}") from exc
        for role in self.roles:
            binding = self._binding_by_role.get(role)
            if binding is None:
                values.append(None)
                continue
            port = normalize_port(binding.port)
            channels = per_port.get(port)
            if channels is None or binding.channel_index >= len(channels):
                values.append(None)
            else:
                values.append(channels[binding.channel_index])
        return values


# ------------------------------------------------------------------ 设备注册表

class TemperatureDeviceRegistry:
    def __init__(self, profile_dir=None, config_path=None):
        self.profile_dir = (pathlib.Path(profile_dir)
                            if profile_dir is not None else profile_directory())
        self.config_path = (pathlib.Path(config_path)
                            if config_path is not None else device_file_path())
        self.profiles = []
        self.profile_errors = []
        self.devices = []
        self.config_errors = []
        self.online = set()
        self.last_values = {}
        self._load_profiles()
        self._load_devices()

    # ---------------------------------------------------------- 配置读取
    def _load_profiles(self):
        self.profiles, self.profile_errors = load_profiles(self.profile_dir)
        for device in self.devices:
            self._normalize_channels(device)

    def reload_profiles(self):
        self._load_profiles()
        return list(self.profile_errors)

    def profile(self, profile_id):
        for profile in self.profiles:
            if profile.id == profile_id:
                return profile
        return None

    def _load_devices(self):
        self.devices = []
        self.config_errors = []
        path = self.config_path
        if not path.exists():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception as exc:
            self.config_errors.append(f"无法读取设备配置 {path.name}：{exc}")
            return
        raw_devices = data.get("devices", []) if isinstance(data, dict) else []
        if not isinstance(raw_devices, list):
            self.config_errors.append("设备配置中的 devices 必须是列表")
            return
        seen_ports = set()
        for item in raw_devices:
            if not isinstance(item, dict):
                self.config_errors.append("设备配置中存在非对象项，已跳过")
                continue
            try:
                port = normalize_port(item.get("port"))
                if not port:
                    raise ValueError("port 不能为空")
                profile_id = str(item.get("profile_id", "") or "").strip()
                if not profile_id:
                    raise ValueError("profile_id 不能为空")
                unit_id = _integer(item.get("unit_id", 1), "unit_id",
                                   minimum=1, maximum=247)
                raw_channels = item.get("channels", [])
                if not isinstance(raw_channels, list):
                    raise ValueError("channels 必须是列表")
                channels = []
                for raw_channel in raw_channels:
                    if not isinstance(raw_channel, dict):
                        raise ValueError("channels 项必须是对象")
                    role = str(raw_channel.get("role", "unused") or "unused")
                    if role not in ALL_ROLE_KEYS:
                        role = "unused"
                    name = str(raw_channel.get("name", "") or "").strip()
                    channels.append(ChannelSetting(role=role, name=name))
            except Exception as exc:
                self.config_errors.append(f"设备配置项无效：{exc}")
                continue
            if port in seen_ports:
                self.config_errors.append(f"设备配置端口重复：{port}，已跳过后项")
                continue
            seen_ports.add(port)
            device = DeviceConfig(port=port, profile_id=profile_id,
                                  unit_id=unit_id, channels=channels)
            self._normalize_channels(device)
            self.devices.append(device)
        self._clean_custom_names()

    def _normalize_channels(self, device):
        profile = self.profile(device.profile_id)
        if profile is None:
            return
        count = profile.recognized_count
        if not isinstance(device.channels, list):
            device.channels = []
        while len(device.channels) < count:
            device.channels.append(ChannelSetting())
        if len(device.channels) > count:
            device.channels = device.channels[:count]

    def _clean_custom_names(self):
        for device in self.devices:
            for channel in device.channels:
                if channel.role != "custom":
                    channel.name = ""
                elif not channel.name:
                    channel.name = ROLE_LABELS["custom"]

    def _save(self):
        path = self.config_path
        data = {
            "version": 1,
            "devices": [
                {
                    "port": device.port,
                    "profile_id": device.profile_id,
                    "unit_id": int(device.unit_id),
                    "channels": [
                        {"role": channel.role, "name": channel.name}
                        for channel in device.channels
                    ],
                }
                for device in sorted(self.devices, key=lambda d: d.port)
            ],
        }
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, temp_name = tempfile.mkstemp(
                prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(data, handle, ensure_ascii=False, indent=2)
                    handle.write("\n")
                os.replace(temp_name, path)
            except Exception:
                try:
                    os.unlink(temp_name)
                except OSError:
                    pass
                raise
        except OSError as exc:
            self.config_errors.append(f"保存设备配置失败：{exc}")

    # ---------------------------------------------------------- 角色
    def _role_counts(self, exclude_port=None, exclude_index=None):
        counts = {}
        for device in self.devices:
            for index, channel in enumerate(device.channels):
                if device.port == exclude_port and index == exclude_index:
                    continue
                if channel.role in ROLE_ORDER:
                    counts[channel.role] = counts.get(channel.role, 0) + 1
        return counts

    def _roles_in_use(self):
        return set(self._role_counts())

    def role_counts_excluding_device(self, port):
        port = normalize_port(port)
        counts = {}
        for device in self.devices:
            if device.port == port:
                continue
            for channel in device.channels:
                if channel.role in ROLE_ORDER:
                    counts[channel.role] = counts.get(channel.role, 0) + 1
        return counts

    def device_mapping_text(self, device):
        parts = []
        for index, channel in enumerate(device.channels):
            if channel.role == "unused":
                continue
            label = (channel.name if channel.role == "custom"
                     and channel.name else role_label(channel.role))
            parts.append(f"CH{index + 1} {label}")
        return "、".join(parts) if parts else "未分配"

    def available_roles(self, port, index):
        device = self.device(port)
        if device is None or index >= len(device.channels):
            return list(ALL_ROLE_KEYS)
        counts = self._role_counts(exclude_port=device.port,
                                   exclude_index=index)
        result = []
        for role in ALL_ROLE_KEYS:
            limit = ROLE_LIMITS.get(role)
            if limit is None or counts.get(role, 0) < limit:
                result.append(role)
        current = device.channels[index].role
        if current not in result:
            result.append(current)
        return result

    def _default_channels(self, profile):
        channels = []
        for index in range(profile.recognized_count):
            channels.append(ChannelSetting(
                role=DEFAULT_ROLE_BY_INDEX.get(index, "unused")))
        return channels

    def _prepare_new_channels(self, profile):
        if not self._roles_in_use():
            return self._default_channels(profile)
        return [ChannelSetting() for _ in range(profile.recognized_count)]

    def device(self, port):
        port = normalize_port(port)
        for device in self.devices:
            if device.port == port:
                return device
        return None

    def add_device(self, port, profile_id, unit_id=None):
        port = normalize_port(port)
        if not port:
            raise TemperatureError("串口不能为空")
        if self.device(port) is not None:
            raise TemperatureError(f"串口 {port} 已经添加了测温设备")
        profile = self.profile(profile_id)
        if profile is None:
            raise TemperatureError(f"未知测温配置：{profile_id}")
        if unit_id is None:
            unit_id = profile.default_unit_id
        unit_id = _integer(unit_id, "从站地址", minimum=1, maximum=247)
        device = DeviceConfig(port=port, profile_id=profile_id,
                              unit_id=unit_id,
                              channels=self._prepare_new_channels(profile))
        self.devices.append(device)
        self._save()
        return device

    def remove_device(self, port):
        port = normalize_port(port)
        before = len(self.devices)
        self.devices = [d for d in self.devices if d.port != port]
        self.online.discard(port)
        self.last_values.pop(port, None)
        if len(self.devices) != before:
            self._save()
            return True
        return False

    def apply_channel_settings(self, port, settings):
        device = self.device(port)
        if device is None:
            raise TemperatureError("设备不存在")
        profile = self.profile(device.profile_id)
        if profile is None:
            raise TemperatureError(
                f"设备配置缺失：{device.profile_id}")
        if len(settings) != profile.recognized_count:
            raise TemperatureError("通道数量与设备配置不一致")
        cleaned = []
        for index, setting in enumerate(settings):
            if isinstance(setting, dict):
                role = setting.get("role", "unused")
                name = setting.get("name", "")
            else:
                role = getattr(setting, "role", "unused")
                name = getattr(setting, "name", "")
            if role not in ALL_ROLE_KEYS:
                raise TemperatureError(f"CH{index + 1} 的角色无效")
            name = str(name or "").strip()
            if role == "custom" and not name:
                name = ROLE_LABELS["custom"]
            if role not in ROLE_LIMITS:
                name = ""
            cleaned.append(ChannelSetting(role=role, name=name))
        counts = {}
        for other in self.devices:
            if other.port == device.port:
                continue
            for channel in other.channels:
                if channel.role in ROLE_ORDER:
                    counts[channel.role] = counts.get(channel.role, 0) + 1
        for channel in cleaned:
            if channel.role in ROLE_ORDER:
                counts[channel.role] = counts.get(channel.role, 0) + 1
        for role, limit in ROLE_LIMITS.items():
            if counts.get(role, 0) > limit:
                raise TemperatureError(
                    f"{ROLE_LABELS[role]} 只能指定一个通道")
        device.channels = cleaned
        self._save()

    # ---------------------------------------------------------- 映射
    def role_map(self, roles=MEASUREMENT_ROLES):
        result = {}
        for device in self.devices:
            profile = self.profile(device.profile_id)
            if profile is None:
                continue
            for index, channel in enumerate(device.channels):
                if channel.role in roles:
                    result[channel.role] = RoleBinding(
                        role=channel.role,
                        port=device.port,
                        profile_id=device.profile_id,
                        profile_label=profile.label,
                        unit_id=device.unit_id,
                        channel_index=index,
                        channel_count=profile.channel_count,
                        recognized_count=profile.recognized_count,
                        custom_name=channel.name,
                        profile=profile,
                    )
        return result

    def mapping_entries(self, roles=MEASUREMENT_ROLES):
        mapping = self.role_map(roles)
        entries = []
        for role in roles:
            binding = mapping.get(role)
            if binding is None:
                continue
            entries.append({
                "role": role,
                "label": binding.display_name,
                "port": binding.port,
                "channel": binding.channel_index + 1,
                "channel_count": binding.channel_count,
                "profile_id": binding.profile_id,
                "profile_label": binding.profile_label,
                "unit_id": binding.unit_id,
            })
        return entries

    def mapping_text(self, roles=MEASUREMENT_ROLES):
        mapping = self.role_map(roles)
        parts = []
        for role in roles:
            binding = mapping.get(role)
            if binding is None:
                parts.append(f"{role_label(role)} 未指定")
            else:
                parts.append(
                    f"{binding.display_name} {binding.port}·{binding.channel_label}")
        return "；".join(parts)

    def measurement_error(self):
        error = self._validate_role_limits()
        if error:
            return error
        mapping = self.role_map(MEASUREMENT_ROLES)
        missing = [role_label(role) for role in ("hot", "cold")
                   if role not in mapping]
        if missing:
            return "未指定 " + "、".join(missing) + "；请先在「设备」页配置通道角色"
        for device in self.devices:
            if self.profile(device.profile_id) is None:
                if any(channel.role in MEASUREMENT_ROLES
                       for channel in device.channels):
                    return f"{device.port} 的测温配置不存在：{device.profile_id}"
        return None

    def _validate_role_limits(self):
        counts = self._role_counts()
        for role, limit in ROLE_LIMITS.items():
            if counts.get(role, 0) > limit:
                return f"{ROLE_LABELS[role]} 只能指定一个通道"
        return None

    # ---------------------------------------------------------- 检测
    def detection_profiles(self):
        return sorted(
            self.profiles,
            key=lambda profile: (
                0 if profile.identify is not None and not profile.builtin
                else 1 if profile.builtin else 2,
                profile.label.casefold(),
            ),
        )

    def verify_device(self, port):
        """重新验证一台已配置设备，并更新在线状态/最近读数。"""
        device = self.device(port)
        if device is None:
            return False
        profile = self.profile(device.profile_id)
        ok, values = self._verify_configured(device, profile)
        port = device.port
        if ok:
            self.online.add(port)
            self.last_values[port] = values
        else:
            self.online.discard(port)
            self.last_values.pop(port, None)
        return ok

    def _verify_configured(self, device, profile):
        if profile is None:
            return False, None
        try:
            ser = _open_serial(device.port, profile.serial)
        except TemperatureError:
            return False, None
        try:
            if not _identify_matches(ser, profile, device.unit_id):
                return False, None
            values = read_channels_from_serial(ser, profile, device.unit_id)
        except TemperatureError:
            return False, None
        finally:
            try:
                ser.close()
            except Exception:
                pass
        return True, values

    def detect(self):
        scanned = []
        added = []
        online = set()
        last_values = {}
        errors = []
        try:
            from core import ports as serial_ports
            available = serial_ports.list_serial_ports()
            candidates = serial_ports.candidate_ports()
        except Exception as exc:
            available = []
            candidates = []
            errors.append(f"无法枚举串口：{exc}")
        available_names = [normalize_port(info.get("device", ""))
                           for info in available]
        candidate_names = [normalize_port(info.get("device", ""))
                           for info in candidates]
        configured_ports = {device.port for device in self.devices}
        scanned_set = set(configured_ports) | set(available_names)
        scanned = sorted(p for p in scanned_set if p)

        for device in self.devices:
            profile = self.profile(device.profile_id)
            if profile is None:
                continue
            ok, values = self._verify_configured(device, profile)
            if ok:
                online.add(device.port)
                last_values[device.port] = values

        for port in candidate_names:
            if not port or port in configured_ports:
                continue
            if self.device(port) is not None:
                continue
            for profile in self.detection_profiles():
                matched, values = _probe_device(
                    port, profile, profile.default_unit_id)
                if not matched:
                    continue
                try:
                    new_device = self.add_device(
                        port, profile.id, profile.default_unit_id)
                except TemperatureError as exc:
                    errors.append(str(exc))
                    break
                added.append(port)
                online.add(port)
                last_values[port] = values
                break
        self.online = online
        self.last_values = last_values
        return DetectionResult(
            scanned_ports=scanned,
            online_ports=sorted(online),
            added_ports=added,
            profile_errors=list(self.profile_errors),
            errors=errors,
        )

    # ---------------------------------------------------------- 采集
    def make_source(self, roles=MEASUREMENT_ROLES):
        for device in self.devices:
            if self.profile(device.profile_id) is None and any(
                    channel.role in roles for channel in device.channels):
                raise TemperatureError(
                    f"{device.port} 的测温配置不存在：{device.profile_id}")
        return TemperatureRoleSource(self.role_map(roles), roles)

    def source_name(self, roles=MEASUREMENT_ROLES):
        mapping = self.role_map(roles)
        ports = sorted({normalize_port(binding.port)
                        for binding in mapping.values()})
        return "+".join(ports) if ports else "未配置"

    def online_ports(self):
        return sorted(self.online)

    def port_values(self, port):
        return self.last_values.get(normalize_port(port))
