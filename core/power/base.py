"""Shared contracts for programmable power sources.

The power subsystem in this repository is deliberately independent of a
particular instrument model.  A *profile* describes the physical interface,
the protocol, the command or register mapping, and the source capabilities.
Controllers implement the small interface below; the rest of the application
only talks to :class:`PowerSession`.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from core import i18n

MIN_FREQUENCY = 1e-3              # Hz; period up to 1000 s
MAX_FREQUENCY = 0.5               # Hz; period down to 2 s
MAX_DURATION = 999999.999         # s
MIN_COMPLIANCE = 0.1              # V
MAX_COMPLIANCE = 30.0             # V
WAVEFORM_NAMES = {
    "square": i18n.t("方波 50%"),
    "sine": i18n.t("正弦"),
}
WAVEFORM_KEYS = {name: key for key, name in WAVEFORM_NAMES.items()}


class PowerError(RuntimeError):
    """Power-source parameter, communication, or output error."""


class PowerLinkError(PowerError):
    """A retryable link/connection failure (network, serial, VISA)."""


@dataclass(frozen=True)
class PowerCapabilities:
    """Capabilities declared by a power backend."""

    backend_id: str
    display_name: str
    short_name: str
    max_current: float
    min_current: float | None = None
    min_compliance: float = MIN_COMPLIANCE
    max_compliance: float = MAX_COMPLIANCE
    waveforms: tuple[str, ...] = ("square",)
    min_frequency: float = MIN_FREQUENCY
    max_frequency: float = MAX_FREQUENCY
    max_duration: float = MAX_DURATION
    simulated: bool = False
    requires_network: bool = False
    control_mode: str = "current"       # current or switch (relay/contact)

    def __post_init__(self):
        if self.control_mode not in ("current", "switch"):
            raise ValueError("control_mode must be current or switch")
        if self.min_current is None:
            object.__setattr__(self, "min_current",
                               -float(self.max_current)
                               if self.control_mode == "current" else 0.0)
        if self.control_mode == "current":
            if not (math.isfinite(self.max_current) and self.max_current > 0):
                raise ValueError("max_current must be a positive finite value")
            if not math.isfinite(self.min_current):
                raise ValueError("min_current must be finite")
            if self.min_current >= self.max_current:
                raise ValueError("min_current must be less than max_current")
            if not (0 < self.min_compliance <= self.max_compliance):
                raise ValueError("invalid compliance range")
        else:
            if not (math.isfinite(self.max_current)
                    and math.isfinite(self.min_current)):
                raise ValueError("switch limits must be finite")
            if self.min_current > self.max_current:
                raise ValueError("min_current must not exceed max_current")
        if not self.waveforms:
            raise ValueError("at least one waveform is required")
        unknown = set(self.waveforms) - set(WAVEFORM_NAMES)
        if unknown:
            raise ValueError(f"unknown waveform(s): {sorted(unknown)}")
        if "square" not in self.waveforms:
            raise ValueError("all power backends must support square waveform")
        for value, name in ((self.min_frequency, "min_frequency"),
                            (self.max_frequency, "max_frequency"),
                            (self.max_duration, "max_duration")):
            if not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be a positive finite value")
        if self.min_frequency > self.max_frequency:
            raise ValueError("min_frequency must not exceed max_frequency")

    @property
    def is_switch(self):
        return self.control_mode == "switch"

    def supports(self, waveform):
        return waveform in self.waveforms


@dataclass
class PowerConfig:
    """User-editable settings shared by the power page and measurements."""

    backend_id: str = "sim"
    waveform: str = "square"
    manual_amplitude: float = 0.100       # A, peak
    offset: float = 0.0                   # A
    compliance: float = 20.0              # V
    test_period: float = 30.0             # s, manual test period
    target_amplitude: float = 5.0         # °C
    tec_coeff: float = 10.0               # W/A

    def waveform_factor(self, waveform=None):
        """Peak current to fundamental heat-flow factor."""
        name = waveform or self.waveform
        if name == "square":
            return 4.0 / math.pi
        if name == "sine":
            return 1.0
        raise PowerError(f"未知波形：{name}")


@dataclass
class PowerState:
    connected: bool = False
    output: bool = False
    idn: str = ""
    waveform: str = "square"
    amplitude: float = 0.0
    offset: float = 0.0
    compliance: float = 0.0
    period: float = 0.0
    duration: float = 0.0
    continuous: bool = False
    source: str = ""
    link: bool = True
    in_compliance: bool = False
    message: str = ""
    updated: float = 0.0


# Used only when a caller validates a waveform without a selected profile.
DEFAULT_CAPABILITIES = PowerCapabilities(
    "default", "默认电流源", "电源", 1.0, min_current=-1.0,
    waveforms=("square", "sine"))


def _format_current(value):
    if abs(value) >= 1.0:
        return f"{value:g} A"
    return f"{value * 1000:g} mA"


def validate_wave(waveform, amplitude, offset, compliance, period, duration,
                  capabilities=None):
    """Validate one waveform request against the selected backend."""

    caps = capabilities or DEFAULT_CAPABILITIES
    if waveform not in WAVEFORM_NAMES:
        raise PowerError(f"未知波形：{waveform}")
    if not caps.supports(waveform):
        raise PowerError(
            f"{caps.short_name} 不支持{WAVEFORM_NAMES.get(waveform, waveform)}")
    amplitude = float(amplitude)
    offset = float(offset)
    compliance = float(compliance)
    period = float(period)
    duration = float(duration)
    if caps.is_switch:
        if waveform != "square":
            raise PowerError(f"{caps.short_name} 只支持开关量方波")
        if abs(amplitude) > 1e-12 or abs(offset) > 1e-12:
            raise PowerError("开关量模式不使用电流幅值或偏置")
        amplitude = offset = compliance = 0.0
    else:
        if not math.isfinite(amplitude) or amplitude <= 0:
            raise PowerError("电流幅值必须为正的有限数")
        if not math.isfinite(offset):
            raise PowerError("偏置不是有限数")
        high = offset + amplitude
        low = offset - amplitude
        if high > caps.max_current + 1e-12 or low < caps.min_current - 1e-12:
            raise PowerError(
                f"{caps.short_name} 的电流范围是 "
                f"{_format_current(caps.min_current)}–"
                f"{_format_current(caps.max_current)}；当前幅值与偏置会产生 "
                f"{_format_current(low)}–{_format_current(high)}")
        if not math.isfinite(compliance) or not (
                caps.min_compliance <= compliance <= caps.max_compliance):
            raise PowerError(
                f"合规电压必须在 {caps.min_compliance:g}–"
                f"{caps.max_compliance:g} V 内")
    if not math.isfinite(period) or period <= 0:
        raise PowerError("周期必须为正数")
    frequency = 1.0 / period
    if not (caps.min_frequency <= frequency <= caps.max_frequency):
        max_period = 1.0 / caps.min_frequency
        min_period = 1.0 / caps.max_frequency
        raise PowerError(
            f"周期超出 {caps.short_name} 的 "
            f"{min_period:g}–{max_period:g} s 范围")
    if not math.isfinite(duration) or not (
            1e-6 <= duration <= caps.max_duration):
        raise PowerError(
            f"输出时长必须在 1 µs–{caps.max_duration:g} s 内")
    return float(amplitude), float(offset), float(compliance), period, duration


class PowerController:
    """Minimal interface implemented by all real and simulated sources."""

    name = "abstract"
    implemented = True

    def connect(self):
        raise NotImplementedError

    def close(self):
        raise NotImplementedError

    def query_output(self):
        raise NotImplementedError

    def query_health(self):
        raise NotImplementedError

    def start_wave(self, waveform, amplitude, offset, compliance, period, duration):
        raise NotImplementedError

    def stop(self):
        raise NotImplementedError
