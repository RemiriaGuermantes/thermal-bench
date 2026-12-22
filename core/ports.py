"""串口设备枚举：把「实测数据源」能选的东西完整列出来。"""
from __future__ import annotations

try:
    from serial.tools import list_ports
except ImportError:                       # 用目录自带的 vendor
    import pathlib
    import sys

    _vendor = pathlib.Path(__file__).resolve().parent.parent / "vendor"
    if _vendor.is_dir():
        sys.path.insert(0, str(_vendor))
    from serial.tools import list_ports


def list_serial_ports():
    """返回本机串口列表，每项含端口名、描述、硬件 ID、厂商。"""
    ports = []
    for info in list_ports.comports():
        ports.append({
            "device": info.device,
            "description": (info.description or "").strip(),
            "hwid": (info.hwid or "").strip(),
            "manufacturer": (getattr(info, "manufacturer", "") or "").strip(),
        })
    ports.sort(key=lambda item: item["device"])
    return ports


def describe(port):
    """给出一条完整、可核对的设备描述。"""
    if not port:
        return ""
    text = port["device"]
    if port.get("description"):
        text += f" — {port['description']}"
    if port.get("hwid"):
        text += f"  [{port['hwid']}]"
    return text


def _is_virtual(info):
    """蓝牙等虚拟串口：不是我们要找的采集设备。"""
    text = (info.get("hwid", "") + " " + info.get("description", "")).lower()
    return "bthenum" in text or "bluetooth" in text


def candidate_ports():
    return [p for p in list_serial_ports() if not _is_virtual(p)]


def probe_module(device, address=1, timeout=0.35):
    """尝试在某个串口上读一次 PT1000 模块；读到有效帧才返回通道信息。

    返回字典：
      values          [T_hot, T_cold, T_amb]（冷端自动在 CH2/CH3 中选择）
      channels        [CH1, CH2, CH3, CH4] 原始四通道
      cold_channel    实际使用的冷端通道（CH2 / CH3 / None）
      cold_ambiguous  CH2 与 CH3 是否同时有效
    不是模块则返回 None。
    """
    try:
        import serial
        import pt1000_logger as dev
    except Exception:
        return None
    try:
        with serial.Serial(device, 9600, timeout=timeout) as ser:
            ser.reset_input_buffer()
            ser.write(dev.request(address))
            ser.flush()
            response = ser.read(21)
    except Exception:
        return None
    channels = dev.parse_channels(response, address)
    if channels is None:
        return None
    name, cold, ambiguous = dev.choose_cold(channels)
    return {
        "values": [channels[0], cold, channels[3]],
        "channels": channels,
        "cold_channel": name,
        "cold_ambiguous": ambiguous,
    }


def detect_module(address=1, timeout=0.35):
    """自动找出模块接在哪个串口上。"""
    for info in candidate_ports():
        reading = probe_module(info["device"], address, timeout)
        if reading is not None:
            return {"port": info, **reading}
    return None
