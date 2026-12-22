#!/usr/bin/env python3
"""PT1000 四路模块（Modbus RTU）-> 三测点 CSV

物理模块仍读取全部四个寄存器组：
  模块通道1 -> T_hot（加热端）
  模块通道2 或通道3 -> T_cold（冷端，自动检测当前接入的一路）
  模块通道4 -> T_amb（环境）

冷端只接一路：CH2 有效时优先 CH2，否则使用 CH3；两路同时接入时使用 CH2
并标记 ambiguous。两路都无有效读数时 T_cold 为 None。

断线策略：加热端或冷端任一断线（模块返回 65535 = 传感器未接入/线路开路）时
**不运行**——启动前预检不通过就直接报错退出；运行中断线立即停止，不写残缺数据。

安装：pip install pyserial
运行：python pt1000_logger.py COM3 data.csv  （Ctrl+C 停止）
默认串口参数：9600 baud；Modbus RTU，功能码04，起始地址0，读取8个寄存器。
"""
import math
import struct
import sys
import time

try:                                  # pyserial 随目录自带的 vendor/ 一起分发
    import serial  # noqa: F401
except ImportError:
    import pathlib

    _vendor = pathlib.Path(__file__).resolve().parent / "vendor"
    if _vendor.is_dir():
        sys.path.insert(0, str(_vendor))

# 模块对未接入/开路的通道返回 32 位浮点 65535.0（实测字节 47 7F FF 00）
FAULT = 65535.0
FAULT_BYTES = (b"\x47\x7f\xff\x00",   # 实测
               b"\x00\x00\xff\xff")   # 手册表述里的另一种可能写法
LABELS = ("T_hot", "T_cold", "T_amb")
REQUIRED = (0, 1)                     # 加热端、冷端必须有效
COLD_CHANNELS = ("CH2", "CH3")        # 冷端候选
COLD_INDEX = {"CH2": 1, "CH3": 2}     # 四通道解析结果中的下标


def crc16(data: bytes) -> bytes:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return struct.pack("<H", crc)


def request(addr: int = 1) -> bytes:
    frame = struct.pack(">BBHH", addr, 4, 0, 8)
    return frame + crc16(frame)


def _fault(raw: bytes) -> bool:
    """该通道是否为断线/开路（模块返回 65535.0，实测字节 47 7F FF 00）。"""
    if raw in FAULT_BYTES:
        return True
    value = struct.unpack(">f", raw)[0]
    return not math.isfinite(value) or value == FAULT


def parse_channels(response: bytes, addr: int = 1):
    """返回四个原始通道 [CH1, CH2, CH3, CH4]；断线为 None，整帧无效返回 None。"""
    if (len(response) != 21
            or response[:3] != bytes([addr, 4, 16])
            or crc16(response[:-2]) != response[-2:]):
        return None

    channels = []
    for i in range(4):
        raw = response[3 + 4 * i: 7 + 4 * i]
        channels.append(None if _fault(raw) else struct.unpack(">f", raw)[0])
    return channels


def choose_cold(channels):
    """选择冷端通道。

    返回 (channel_name, value, ambiguous)。CH2 和 CH3 同时有效时优先 CH2，
    ambiguous=True；只有 CH3 有效时使用 CH3；两路都无效时返回
    (None, None, False)。
    """
    if channels is None:
        return None, None, False
    ch2 = channels[1] if len(channels) > 1 else None
    ch3 = channels[2] if len(channels) > 2 else None
    if ch2 is not None and ch3 is not None:
        return "CH2", ch2, True
    if ch2 is not None:
        return "CH2", ch2, False
    if ch3 is not None:
        return "CH3", ch3, False
    return None, None, False


def parse(response: bytes, addr: int = 1):
    """返回 [T_hot, T_cold, T_amb]；冷端自动在 CH2/CH3 中选择。

    断线通道为 None，整帧无效时返回 None。需要四路原始值时用 parse_channels。
    """
    channels = parse_channels(response, addr)
    if channels is None:
        return None
    _name, cold, _ambiguous = choose_cold(channels)
    return [channels[0], cold, channels[3]]


def missing(values):
    """返回缺失（断线或整帧无效）的必检测点名列表，空列表表示可以运行。"""
    if values is None:
        return ["通信"]
    return [LABELS[i] for i in REQUIRED if values[i] is None]


def read_channels(ser, addr: int = 1):
    """读一帧并返回四个原始通道（不选择冷端）。"""
    ser.reset_input_buffer()
    ser.write(request(addr))
    return parse_channels(ser.read(21), addr)


def read_once(ser, addr: int = 1):
    channels = read_channels(ser, addr)
    if channels is None:
        return None
    _name, cold, _ambiguous = choose_cold(channels)
    return [channels[0], cold, channels[3]]


def preflight(ser, addr: int = 1, tries: int = 3):
    """连续读几帧确认加热端、冷端都在，返回 (ok, 说明)。"""
    absent = None
    for _ in range(tries):
        values = read_once(ser, addr)
        absent = missing(values)
        if not absent:
            return True, ""
        if absent == ["通信"]:
            time.sleep(0.1)
            continue
        return False, "、".join(absent) + " 断线（模块返回 65535 = 传感器未接入/开路）"
    return False, "通信失败：检查 A/B 接线、串口号及模块供电"


def describe(values):
    return "    ".join(
        f"{LABELS[i]}={'断线' if values[i] is None else f'{values[i]:.2f}'}"
        for i in range(len(LABELS)))


def main(port: str, path: str, interval: float = 0.2):
    import serial

    with serial.Serial(port, 9600, timeout=0.3) as ser:
        ok, why = preflight(ser)
        if not ok:
            raise SystemExit(f"未运行：{why}\n接好加热端与冷端传感器后重试。")

        with open(path, "x", encoding="utf-8") as out:
            out.write("time,T_hot,T_cold,T_amb\n")
            t0 = nxt = time.monotonic()
            while True:
                before = time.monotonic()
                values = read_once(ser)
                timestamp = (before + time.monotonic()) / 2 - t0

                if missing(values):
                    out.flush()
                    raise SystemExit(
                        f"\n已停止：{describe(values) if values else '通信中断'}\n"
                        "断线期间不记录数据，已保存此前的有效数据。")

                fields = ["" if value is None else f"{value:.2f}" for value in values]
                out.write(f"{timestamp:.3f}," + ",".join(fields) + "\n")
                out.flush()
                print(f"\r{timestamp:8.1f}s   " + "    ".join(
                    field or "断线" for field in fields), end="")

                nxt = max(nxt + interval, time.monotonic())
                time.sleep(max(0.0, nxt - time.monotonic()))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    try:
        main(*sys.argv[1:])
    except KeyboardInterrupt:
        print("\n已停止")
