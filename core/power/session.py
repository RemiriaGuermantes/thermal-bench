"""Power-session state machine shared by the GUI and measurements."""
from __future__ import annotations

import contextlib
import threading
import time
from dataclasses import replace

from .base import (WAVEFORM_NAMES, PowerConfig, PowerLinkError, PowerError,
                   PowerState, validate_wave)


class PowerSession:
    """Single entry point between the UI/measurement pages and a controller."""

    def __init__(self, config=None):
        self.config = config or PowerConfig()
        self.controller = None
        self.state = PowerState()
        self.events = []
        self.event_sequence = 0
        self.lock = threading.RLock()
        self._t0 = None
        self._run_token = 0
        self._timer = None
        self._run_started_at = None
        self._last_health_check = 0.0

    # ---------------------------------------------------------- state
    @property
    def connected(self):
        return self.controller is not None and self.state.connected

    @property
    def capabilities(self):
        if self.controller is not None:
            caps = getattr(self.controller, "capabilities", None)
            if caps is not None:
                return caps
        from .profiles import backend_capabilities
        return backend_capabilities(self.config.backend_id)

    @property
    def source_name(self):
        return self.capabilities.short_name

    def _append_event(self, level, message):
        stamp = (time.monotonic() - self._t0) if self._t0 else 0.0
        with self.lock:
            self.events.append((stamp, level, message))
            self.event_sequence += 1
            if len(self.events) > 2000:
                del self.events[:500]

    def _log(self, message, level="info"):
        self._append_event(level, message)

    def recent_events(self, count=200):
        with self.lock:
            return list(self.events[-count:])

    def _clear_timer(self):
        if self._timer is not None:
            with contextlib.suppress(Exception):
                self._timer.cancel()
            self._timer = None

    # ---------------------------------------------------------- connection
    def connect(self, controller):
        self.disconnect()
        self.controller = controller
        self._t0 = time.monotonic()
        try:
            idn = controller.connect()
        except Exception:
            self.controller = None
            self._t0 = None
            raise
        output = False
        compliance = False
        try:
            health = controller.query_health()
            output = bool(health.get("output"))
            compliance = bool(health.get("in_compliance"))
        except Exception:
            pass
        with self.lock:
            self.state = PowerState(
                connected=True, output=output, idn=idn,
                link=True, in_compliance=compliance,
                message="已连接", updated=time.monotonic())
        self._log(f"已连接：{idn}")
        if output:
            self._log(f"检测到 {self.source_name} 输出当前处于开启状态", "warn")
        return idn

    def disconnect(self):
        self._run_token += 1
        self._clear_timer()
        had_controller = self.controller is not None
        if self.controller is not None:
            with contextlib.suppress(Exception):
                self.controller.stop()
                self._log("断开前已关闭输出", "cmd")
            with contextlib.suppress(Exception):
                self.controller.close()
        self.controller = None
        self._t0 = None
        self._run_started_at = None
        self._last_health_check = 0.0
        with self.lock:
            self.state = PowerState(connected=False)
        if had_controller:
            self._log("已断开")

    # ---------------------------------------------------------- output
    def health(self):
        with self.lock:
            return {
                "output": bool(self.state.output),
                "in_compliance": bool(self.state.in_compliance),
            }

    def _mark_output_lost(self, reason):
        with self.lock:
            if not self.state.output:
                return
            self._run_token += 1
            self._clear_timer()
            self._run_started_at = None
            self.state = replace(
                self.state, output=False, source="", in_compliance=False,
                continuous=False, message=reason, updated=time.monotonic())
            self._append_event("fault", reason)

    def refresh_health(self, force=False):
        """Poll the controller; stop the point if output disappears."""
        with self.lock:
            if not self.connected or not self.state.output:
                return self.health()
            now = time.monotonic()
            if not force and now - self._last_health_check < 0.5:
                return self.health()
            self._last_health_check = now
        try:
            health = self.controller.query_health()
        except Exception as exc:
            self._mark_output_lost(f"{self.source_name} 状态查询失败：{exc}")
            return self.health()
        output = bool(health.get("output"))
        compliance = bool(health.get("in_compliance"))
        if not output:
            started = self._run_started_at
            duration = self.state.duration
            near_end = (
                not self.state.continuous
                and started is not None
                and time.monotonic() - started >= max(0.0, duration - 0.25))
            if near_end:
                self.stop_wave("波形时长结束")
                return self.health()
            self._mark_output_lost(f"{self.source_name} 输出已关闭（非正常结束）")
            return self.health()
        with self.lock:
            previous = self.state.in_compliance
            self.state = replace(
                self.state, in_compliance=compliance,
                updated=time.monotonic())
            if compliance and not previous:
                self._append_event(
                    "warn",
                    f"{self.source_name} 进入合规（COMPLIANCE），"
                    "实际电流可能低于设定")
            elif previous and not compliance:
                self._append_event(
                    "info", f"{self.source_name} 已退出合规（COMPLIANCE）")
        return self.health()

    def _expire(self, token):
        with self.lock:
            if token != self._run_token or not self.state.output:
                return
        self.stop_wave("波形时长结束")

    @staticmethod
    def _is_connection_error(exc):
        if isinstance(exc, PowerLinkError):
            return True
        if isinstance(exc, OSError):
            return True
        cause = getattr(exc, "__cause__", None)
        return isinstance(cause, OSError)

    def _recover_connection(self):
        """Reconnect once after a link failure; always disable output first."""
        controller = self.controller
        if controller is None:
            return False
        with contextlib.suppress(Exception):
            controller.close()
        try:
            idn = controller.connect()
        except Exception as exc:
            with contextlib.suppress(Exception):
                controller.close()
            self.controller = None
            self._clear_timer()
            self._run_token += 1
            with self.lock:
                self.state = PowerState(
                    connected=False, message=f"连接已断开：{exc}",
                    updated=time.monotonic())
            self._log(f"{self.source_name} 连接已断开，自动重连失败", "fault")
            return False
        # The old connection may have failed during output.
        with contextlib.suppress(Exception):
            controller.stop()
        self._clear_timer()
        self._run_token += 1
        with self.lock:
            self.state = replace(
                self.state, connected=True, output=False, idn=idn,
                source="", link=True, in_compliance=False, continuous=False,
                message="已重新连接", updated=time.monotonic())
        self._log(f"检测到 {self.source_name} 连接断开，已自动重连", "warn")
        return True

    def start_wave(self, waveform, amplitude, offset, compliance,
                   period, duration=None, source="手动测试", continuous=False):
        if not self.connected:
            raise PowerError(f"{self.source_name} 尚未连接")
        if continuous or duration is None:
            continuous = True
            run_duration = self.capabilities.max_duration
        else:
            run_duration = float(duration)
        amplitude, offset, compliance, period, run_duration = validate_wave(
            waveform, amplitude, offset, compliance, period, run_duration,
            capabilities=self.capabilities)
        for attempt in range(2):
            try:
                self.controller.start_wave(
                    waveform, amplitude, offset, compliance, period, run_duration)
                break
            except Exception as exc:
                if attempt == 0 and self._is_connection_error(exc):
                    if self._recover_connection():
                        continue
                    raise PowerError(
                        f"{self.source_name} 连接已断开，自动重连失败；"
                        "请检查连接、地址和设备电源后重新连接。") from exc
                raise
        try:
            health = self.controller.query_health()
        except Exception as exc:
            self.stop_wave(f"{self.source_name} 启动后状态查询失败")
            raise PowerError(
                f"{self.source_name} 启动后状态查询失败：{exc}") from exc
        if not health.get("output"):
            self.stop_wave(f"{self.source_name} 启动后输出未使能")
            raise PowerError(
                f"{self.source_name} 输出未使能（可能输出保护或输出被禁止）")
        self._clear_timer()
        token = self._run_token + 1
        self._run_token = token
        now = time.monotonic()
        self._run_started_at = now
        self._last_health_check = now
        with self.lock:
            self.state = PowerState(
                connected=True, output=True, idn=self.state.idn,
                waveform=waveform, amplitude=amplitude, offset=offset,
                compliance=compliance, period=period,
                duration=0.0 if continuous else run_duration,
                continuous=continuous, source=source, link=True,
                in_compliance=bool(health.get("in_compliance")),
                message="持续输出中" if continuous else "输出中",
                updated=now)
        label = WAVEFORM_NAMES[waveform]
        mode = "持续输出" if continuous else f"输出 {run_duration:g} s"
        lead = mode if source == mode else f"{source}：{mode}"
        if self.capabilities.is_switch:
            self._log(f"{lead}，开关量，周期 {period:g} s", "cmd")
        else:
            self._log(f"{lead}，{label}，"
                      f"±{amplitude * 1000:.2f} mA，周期 {period:g} s，"
                      f"偏置 {offset * 1000:.2f} mA，合规 {compliance:g} V", "cmd")
        if health.get("in_compliance"):
            self._log(
                f"{self.source_name} 进入合规（COMPLIANCE），实际电流可能低于设定",
                "warn")
        if not continuous:
            timer = threading.Timer(max(0.1, run_duration + 0.5),
                                    self._expire, args=(token,))
            timer.daemon = True
            timer.start()
            self._timer = timer
        return self.state

    def stop_wave(self, reason="手动关断"):
        self._run_token += 1
        self._clear_timer()
        self._run_started_at = None
        self._last_health_check = 0.0
        if self.controller is not None:
            with contextlib.suppress(Exception):
                self.controller.stop()
        with self.lock:
            if self.state.connected:
                self.state = replace(
                    self.state, output=False, source="", in_compliance=False,
                    continuous=False, duration=0.0,
                    message="已关断", updated=time.monotonic())
        self._log(reason, "cmd")

    def close(self):
        self.stop_wave("关闭软件")
        self.disconnect()

    def set_config(self, **changes):
        for key, value in changes.items():
            if not hasattr(self.config, key):
                raise AttributeError(key)
            setattr(self.config, key, value)
