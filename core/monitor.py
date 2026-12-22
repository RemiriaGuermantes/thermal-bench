"""临时三通道监测的只读数据源包装。

本模块只复用 core.acquisition.Source（真实串口 / SIM）的 read() 能力，
不创建 session、不写 CSV、不调用 storage；数据只保存在内存里，页面关闭
即随线程一起丢弃。
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import math
import threading
import time

POLL_INTERVAL = 0.25       # 秒；实时页面刷新节拍
STALE_AFTER = 2.0          # 超过这个时间没有有效数据帧，判为停止刷新
VALID_RANGE = (-200.0, 850.0)  # 支持模块的通用温度量程 °C
CHANNEL_LABELS = ("T_hot", "T_cold", "T_amb", "T_custom")


@dataclass
class MonitorSnapshot:
    running: bool
    source_open: bool
    source_name: str
    values: tuple
    sample_time: float | None
    last_error: str | None
    frames: int
    seq: int
    history: list
    cold_channel: str | None = None
    cold_ambiguous: bool = False


def channel_health(value, sample_time, now, *, stale_after=STALE_AFTER,
                   valid_range=VALID_RANGE):
    """把单通道读数归为 ok / waiting / stale / open / abnormal。"""
    if sample_time is None:
        return "waiting"
    if now - sample_time > stale_after:
        return "stale"
    if value is None:
        return "open"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "abnormal"
    low, high = valid_range
    if not math.isfinite(number) or number < low or number > high:
        return "abnormal"
    return "ok"


class MonitorRunner:
    """后台轮询一个 Source；只提供内存快照。"""

    def __init__(self, source, interval=POLL_INTERVAL, period=30.0,
                 history_size=720):
        self.source = source
        self.interval = interval
        self.period = period
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._running = False
        self._source_open = False
        self._source_name = str(getattr(source, "name", "SOURCE"))
        self._values = (None, None, None, None)
        self._sample_time = None
        self._last_error = None
        self._frames = 0
        self._seq = 0
        self._history = deque(maxlen=history_size)
        self._t0 = 0.0
        self._cold_channel = getattr(source, "cold_channel", None)
        self._cold_ambiguous = bool(getattr(source, "cold_ambiguous", False))

    def start(self):
        with self._lock:
            if self._running:
                return
        # open() 出错时由调用方界面显示，不在后台吞掉。
        try:
            self.source.open()
        except Exception as exc:
            with self._lock:
                self._last_error = f"{type(exc).__name__}: {exc}"
                self._source_open = False
                self._running = False
            raise
        with self._lock:
            self._source_open = True
            self._running = True
            self._last_error = None
            self._t0 = time.monotonic()
            self._cold_channel = getattr(self.source, "cold_channel", None)
            self._cold_ambiguous = bool(
                getattr(self.source, "cold_ambiguous", False))
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name="pt1000-monitor", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.0)
        try:
            if self._source_open:
                self.source.close()
        except Exception:
            pass
        with self._lock:
            self._running = False
            self._source_open = False
            self._thread = None

    def close(self):
        self.stop()

    def _loop(self):
        while not self._stop.is_set():
            try:
                values = self.source.read(time.monotonic() - self._t0, self.period)
                if values is None:
                    raise ValueError("通信帧无效或 CRC 错误")
                values = list(values)
                if len(values) < 3:
                    raise ValueError("数据帧不足三通道")
                while len(values) < 4:
                    values.append(None)
                current = tuple(
                    None if value is None else float(value)
                    for value in values[:4])
                stamp = time.monotonic()
                with self._lock:
                    self._values = current
                    self._sample_time = stamp
                    self._frames += 1
                    self._seq += 1
                    self._last_error = None
                    self._cold_channel = getattr(
                        self.source, "cold_channel", None)
                    self._cold_ambiguous = bool(
                        getattr(self.source, "cold_ambiguous", False))
                    self._history.append((stamp, current))
            except Exception as exc:
                with self._lock:
                    self._last_error = f"{type(exc).__name__}: {exc}"
            self._stop.wait(self.interval)

    def snapshot(self):
        with self._lock:
            return MonitorSnapshot(
                running=self._running,
                source_open=self._source_open,
                source_name=self._source_name,
                values=tuple(self._values),
                sample_time=self._sample_time,
                last_error=self._last_error,
                frames=self._frames,
                seq=self._seq,
                history=list(self._history),
                cold_channel=self._cold_channel,
                cold_ambiguous=self._cold_ambiguous,
            )
