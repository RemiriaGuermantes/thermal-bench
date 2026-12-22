"""采集层：温度源抽象 + 采集运行器。

与 GUI 解耦：运行器在自己的线程里按固定节拍取数、写原始 CSV，
GUI 只负责轮询缓冲区画图和收尾。

温度源接口 read(t, period) -> [T_hot, T_cold, T_amb]；
断线时对应元素为 None（由调用方决定是否中止）。
"""
from __future__ import annotations

import contextlib
import threading
import time

import numpy as np


def missing(values):
    """Return required measurement roles that are missing."""
    if values is None:
        return ["通信"]
    return [label for index, label in enumerate(("加热端", "冷端"))
            if index >= len(values) or values[index] is None]


class Source:
    """温度源基类。"""

    name = "abstract"
    cold_channel = None
    cold_ambiguous = False

    def open(self):
        raise NotImplementedError

    def close(self):
        raise NotImplementedError

    def read(self, t, period):
        raise NotImplementedError


class SimSource(Source):
    """模拟源：按 1/cosh(qL) 的一维模型生成加热端/冷端波形。

    只用于跑通流程与自检界面链路；它用的是自己设定的 α，
    不代表任何真实样品，不能当测量结果。
    """

    name = "SIM"
    cold_channel = "CH2"
    cold_ambiguous = False

    def __init__(self, alpha, length, tau=0.0, loss=0.0,
                 amplitude=5.0, noise=0.006, ambient=25.0):
        self.alpha, self.length = alpha, length
        self.tau, self.loss = tau, loss
        self.amplitude, self.noise = amplitude, noise
        self.ambient = ambient
        self.rng = np.random.default_rng(1)

    def open(self):
        pass

    def close(self):
        pass

    def read(self, t, period):
        import thermal_inversion as ti
        transfer = ti.model_ratio(period, self.alpha, self.length, self.tau, self.loss)
        omega = 2 * np.pi / period
        hot = self.ambient + self.amplitude * np.cos(omega * t)
        cold = self.ambient + self.amplitude * np.real(
            transfer * np.exp(1j * omega * t))
        hot += self.rng.normal(0, self.noise)
        cold += self.rng.normal(0, self.noise)
        return [round(hot / 0.01) * 0.01, round(cold / 0.01) * 0.01, self.ambient]


class ConductanceSimSource(Source):
    """模拟模式 B 的两端集中热导（只用于跑通界面链路）。"""

    name = "SIM"
    cold_channel = "CH2"
    cold_ambiguous = False

    def __init__(self, c_ref, conductance=1.5, leak=0.02, tau=0.0,
                 amplitude=5.0, noise=0.006, ambient=25.0):
        from core import conductance as model
        self.c_ref = float(c_ref)
        self.conductance = float(conductance)
        self.leak = float(leak)
        self.tau = float(tau)
        self.amplitude = float(amplitude)
        self.noise = float(noise)
        self.ambient = float(ambient)
        self.rng = np.random.default_rng(2)
        self._model = model

    def open(self):
        pass

    def close(self):
        pass

    def read(self, t, period):
        omega = 2 * np.pi / float(period)
        transfer = self._model.model_transfer(
            period, {"G": self.conductance, "K": self.leak,
                     "tau": self.tau}, self.c_ref)
        hot = self.ambient + self.amplitude * np.cos(omega * t)
        cold = self.ambient + self.amplitude * np.real(
            transfer * np.exp(1j * omega * t))
        hot += self.rng.normal(0, self.noise)
        cold += self.rng.normal(0, self.noise)
        return [round(hot / 0.01) * 0.01, round(cold / 0.01) * 0.01,
                self.ambient]


class SerialSource(Source):
    """真机：PT1000 四通道模块。

    冷端自动在 CH2 与 CH3 中选择；一次 open 期间锁定检测到的通道，
    中途该通道断线不会静默切换到另一路。
    """

    name = "COM"

    def __init__(self, port):
        self.port, self.ser = port, None
        self.cold_channel = None
        self.cold_ambiguous = False
        self._locked_cold = None

    def open(self):
        import serial
        import pt1000_logger as dev
        self.ser = serial.Serial(self.port, 9600, timeout=0.3)
        self.cold_channel = None
        self.cold_ambiguous = False
        self._locked_cold = None
        # 预先读一两帧，尽量在建立 raw 文件头之前确定冷端通道。
        for _ in range(2):
            try:
                channels = dev.read_channels(self.ser)
            except Exception:
                break
            if channels is None:
                continue
            name, _value, ambiguous = dev.choose_cold(channels)
            if name:
                self._locked_cold = name
                self.cold_channel = name
                self.cold_ambiguous = ambiguous
            break

    def close(self):
        if self.ser:
            with contextlib.suppress(Exception):
                self.ser.close()
            self.ser = None
        self._locked_cold = None

    def read(self, t, period):
        import pt1000_logger as dev
        channels = dev.read_channels(self.ser)
        if channels is None:
            return None
        if self._locked_cold is None:
            name, cold, ambiguous = dev.choose_cold(channels)
            if name:
                self._locked_cold = name
                self.cold_channel = name
                self.cold_ambiguous = ambiguous
        else:
            cold = channels[dev.COLD_INDEX[self._locked_cold]]
            self.cold_ambiguous = (channels[1] is not None
                                   and channels[2] is not None)
        return [channels[0], cold, channels[3]]


class AcquisitionRunner:
    """按固定节拍采集，边采边写原始 CSV。

    线程安全访问方式：with runner.lock: runner.samples
    """

    def __init__(self, source, period, interval, total, raw_path=None,
                 header_lines=(), extra=None, extra_names=()):
        self.source = source
        self.period = period
        self.interval = interval
        self.total = total
        self.raw_path = raw_path
        self.samples = []
        self.lock = threading.Lock()
        self.running = False
        self.done = False
        self.error = None
        self.t0 = None
        self._file = None
        self._thread = None
        self._header = tuple(header_lines)
        self.extra = extra                 # 每次采样附加数据的回调
        self.extra_names = tuple(extra_names)

    # -- 文件 ----------------------------------------------------------
    def _open_file(self):
        if not self.raw_path:
            return
        # 独占创建：同名文件已存在就报错，绝不覆盖
        self._file = open(self.raw_path, "x", encoding="utf-8", newline="")
        for line in self._header:
            self._file.write(f"# {line}\n")
        columns = "time,T_hot,T_cold,T_amb"
        if self.extra_names:
            columns += "," + ",".join(self.extra_names)
        self._file.write(columns + "\n")
        self._file.flush()

    def _close_file(self):
        if self._file is not None:
            with contextlib.suppress(OSError):
                self._file.flush()
                self._file.close()
            self._file = None

    # -- 生命周期 ------------------------------------------------------
    def start(self):
        self.source.open()
        self._open_file()
        self.samples = []
        self.done = False
        self.error = None
        self.running = True
        self.t0 = time.monotonic()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self):
        self.running = False
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        with contextlib.suppress(Exception):
            self.source.close()
        self._close_file()

    def elapsed(self):
        return 0.0 if self.t0 is None else time.monotonic() - self.t0

    def snapshot(self):
        with self.lock:
            return list(self.samples)

    # -- 采集循环 ------------------------------------------------------
    def _loop(self):
        next_tick = time.monotonic()
        while self.running:
            elapsed = time.monotonic() - self.t0
            if elapsed >= self.total:
                self.done = True
                break
            try:
                values = self.source.read(elapsed, self.period)
            except Exception as exc:            # 适配器拔出、串口异常
                self.error = f"采集异常：{exc}"
                self.done = True
                break
            missing_roles = missing(values)
            if missing_roles:
                self.error = "、".join(missing_roles) + " 断线"
                self.done = True
                break
            with self.lock:
                self.samples.append((elapsed, values[0], values[1], values[2]))
            extras = ()
            if self.extra is not None:
                try:
                    extras = tuple(self.extra())
                except Exception:
                    extras = tuple(0.0 for _ in self.extra_names)
            if self._file is not None:
                # 缺测（如 T_amb 断线）写空列，不丢整行
                def fmt(value, spec):
                    return "" if value is None else format(value, spec)
                row = (f"{elapsed:.3f},{fmt(values[0], '.3f')},"
                       f"{fmt(values[1], '.3f')},{fmt(values[2], '.3f')}")
                if extras:
                    row += "," + ",".join(fmt(x, ".4f") for x in extras)
                try:
                    self._file.write(row + "\n")
                    self._file.flush()
                except OSError as exc:       # 写不进去要报出来，不能静默丢
                    self.error = f"写原始数据失败：{exc}"
                    self.done = True
                    break
            next_tick += self.interval
            delay = next_tick - time.monotonic()
            if delay > 0:
                time.sleep(delay)
        self.running = False
        if self.done:
            with contextlib.suppress(Exception):
                self.source.close()
            self._close_file()
