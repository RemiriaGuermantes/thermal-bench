"""Power controller implementations for simulation, SCPI, and Modbus RTU.

Real SCPI and Modbus sources use a software-generated square wave: the current
setpoint is changed at every half-period.  This keeps the protocol layer small
and works with common programmable current sources, but it is not a substitute
for a dedicated high-bandwidth waveform source.  See docs/power-interface.md.
"""
from __future__ import annotations

import contextlib
import threading
import time

from .base import (PowerCapabilities, PowerController, PowerError,
                   validate_wave)
from .transports import ModbusRtuClient, ScpiTransport


class SimulatedPowerController(PowerController):
    """In-process source used without hardware and in automated tests."""

    implemented = True

    def __init__(self, spec):
        self.capabilities: PowerCapabilities = spec.capabilities
        self.name = spec.label
        self.backend_id = spec.id
        self.output = False
        self.in_compliance = False
        self.idn = f"SIMULATED CURRENT SOURCE,{spec.id},0001"

    def connect(self):
        self.output = False
        self.in_compliance = False
        return self.idn

    def close(self):
        self.output = False
        self.in_compliance = False

    def query_output(self):
        return bool(self.output)

    def query_health(self):
        return {"output": bool(self.output),
                "in_compliance": bool(self.in_compliance)}

    def start_wave(self, waveform, amplitude, offset, compliance, period, duration):
        validate_wave(waveform, amplitude, offset, compliance, period, duration,
                      capabilities=self.capabilities)
        if self.capabilities.is_switch:
            self.in_compliance = False
        self.output = True

    def stop(self):
        self.output = False


class SoftwareSquareController(PowerController):
    """Common software-timed square-wave implementation.

    Subclasses provide the protocol-specific current/output operations.  The
    first half-period uses ``offset + amplitude``; later half-periods alternate
    between that level and ``offset - amplitude``.  The session is responsible
    for stopping the output at the requested duration.
    """

    implemented = True

    def __init__(self, spec):
        self.spec = spec
        self.capabilities: PowerCapabilities = spec.capabilities
        self.name = spec.label
        self.backend_id = spec.id
        self._connected = False
        self._output = False
        self._failure = None
        self._engine_lock = threading.RLock()
        self._wave_thread = None
        self._wave_stop = None

    # Subclasses implement these four primitives.
    def _write_current(self, amps):
        raise NotImplementedError

    def _write_output(self, on):
        raise NotImplementedError

    def _read_output(self):
        raise NotImplementedError

    def _write_compliance(self, volts):
        return None

    def _read_compliance(self):
        return False

    def _abort_wave(self):
        return None

    # ---------------------------------------------------------- lifecycle
    def connect(self):
        raise NotImplementedError

    def close(self):
        raise NotImplementedError

    def _switch_engine_active(self):
        return (self.capabilities.is_switch and self._wave_thread is not None
                and self._wave_thread.is_alive())

    def query_output(self):
        if self._failure is not None:
            return False
        if self._switch_engine_active():
            return True
        return bool(self._read_output())

    def query_health(self):
        if self._failure is not None:
            return {"output": False, "in_compliance": False}
        if self._switch_engine_active():
            # A relay/contact toggles off during one half-period. The waveform
            # session is still active; report the session, not the instant coil.
            try:
                self._read_output()
            except Exception as exc:
                self._failure = exc
                self._output = False
                return {"output": False, "in_compliance": False}
            compliance = bool(self._read_compliance())
            self._output = True
            return {"output": True, "in_compliance": compliance}
        output = bool(self._read_output())
        self._output = output
        compliance = bool(self._read_compliance())
        return {"output": output, "in_compliance": compliance}

    def _stop_engine(self):
        event, self._wave_stop = self._wave_stop, None
        thread, self._wave_thread = self._wave_thread, None
        if event is not None:
            event.set()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)

    @staticmethod
    def _run_edges(controller, levels, half_period, stop_event):
        index = 1
        next_toggle = time.monotonic() + half_period
        while True:
            wait = max(0.0, next_toggle - time.monotonic())
            if stop_event.wait(wait):
                return
            try:
                controller._write_current(levels[index])
            except Exception as exc:        # recorded for the next health poll
                controller._failure = exc
                controller._output = False
                with contextlib.suppress(Exception):
                    controller._write_output(False)
                return
            index = 1 - index
            next_toggle += half_period
            now = time.monotonic()
            if next_toggle < now:
                # A slow command must not cause a burst of catch-up edges.
                next_toggle = now + half_period

    @staticmethod
    def _run_switch_edges(controller, half_period, stop_event):
        state = False
        next_toggle = time.monotonic() + half_period
        while True:
            wait = max(0.0, next_toggle - time.monotonic())
            if stop_event.wait(wait):
                return
            try:
                controller._write_output(state)
            except Exception as exc:
                controller._failure = exc
                controller._output = False
                with contextlib.suppress(Exception):
                    controller._write_output(False)
                return
            state = not state
            next_toggle += half_period
            now = time.monotonic()
            if next_toggle < now:
                next_toggle = now + half_period

    def start_wave(self, waveform, amplitude, offset, compliance, period, duration):
        if not self._connected:
            raise PowerError(f"{self.name} 尚未连接")
        amplitude, offset, compliance, period, duration = validate_wave(
            waveform, amplitude, offset, compliance, period, duration,
            capabilities=self.capabilities)
        if waveform != "square":
            raise PowerError(
                f"{self.name} 的通用适配器只支持方波；"
                "正弦波需要设备专用驱动")
        with self._engine_lock:
            self._stop_engine()
            self._failure = None
            try:
                self._abort_wave()
                self._write_output(False)
                if self.capabilities.is_switch:
                    self._write_output(True)
                else:
                    levels = (offset + amplitude, offset - amplitude)
                    self._write_compliance(compliance)
                    self._write_current(levels[0])
                    self._write_output(True)
            except Exception:
                with contextlib.suppress(Exception):
                    self._write_output(False)
                raise
            self._output = True
            stop_event = threading.Event()
            if self.capabilities.is_switch:
                thread = threading.Thread(
                    target=self._run_switch_edges,
                    args=(self, period / 2.0, stop_event),
                    name="power-switch-wave", daemon=True)
            else:
                thread = threading.Thread(
                    target=self._run_edges,
                    args=(self, levels, period / 2.0, stop_event),
                    name="power-square-wave", daemon=True)
            self._wave_stop = stop_event
            self._wave_thread = thread
            thread.start()

    def stop(self):
        with self._engine_lock:
            self._stop_engine()
            if self._connected:
                with contextlib.suppress(Exception):
                    self._abort_wave()
                with contextlib.suppress(Exception):
                    self._write_output(False)
            self._output = False

    def _mark_disconnected(self):
        self._connected = False
        self._failure = None
        self._output = False


class ScpiPowerController(SoftwareSquareController):
    """Profile-driven SCPI source over TCP, serial, or VISA.

    Instrument-specific commands remain in the profile.  This class uses
    common SCPI concepts but does not carry a vendor-specific waveform
    sequence.
    """

    def __init__(self, spec, transport=None):
        super().__init__(spec)
        self._transport = transport or ScpiTransport(spec.transport)
        self._protocol = spec.protocol_config

    # ---------------------------------------------------------- commands
    def _literal_commands(self, key):
        for command in self._protocol.get(key, []):
            self._transport.write(command)

    def _format_commands(self, key, **context):
        for template in self._protocol.get(key, []):
            self._transport.write(template.format(**context))

    def _write_current(self, amps):
        self._format_commands(
            "set_current", current=f"{amps:.9g}",
            current_mA=f"{amps * 1000:.9g}")

    def _write_compliance(self, volts):
        if self._protocol.get("set_compliance"):
            self._format_commands("set_compliance", compliance=f"{volts:.9g}")

    def _write_output(self, on):
        self._literal_commands("output_on" if on else "output_off")

    def _query_values(self, query, on_values):
        if not query:
            return False
        response = self._transport.query(query).strip()
        upper = response.upper()
        if upper in {str(value).upper() for value in on_values}:
            return True
        try:
            return float(response) != 0.0
        except ValueError:
            return False

    def _read_output(self):
        return self._query_values(self._protocol["output_query"],
                                  self._protocol["output_on_values"])

    def _read_compliance(self):
        return self._query_values(self._protocol.get("compliance_query"),
                                  self._protocol.get("compliance_on_values", []))

    def _abort_wave(self):
        self._literal_commands("abort")

    # ---------------------------------------------------------- lifecycle
    def connect(self):
        if self._connected:
            return self._transport_idn()
        try:
            self._transport.open()
            self._literal_commands("clear")
            idn = self._transport_idn()
            # One-time profile setup (source mode, range, remote state, ...).
            self._literal_commands("setup")
            # Verify that the port and the output-status mapping both work.
            self._read_output()
        except Exception:
            with contextlib.suppress(Exception):
                self._transport.close()
            self._mark_disconnected()
            raise
        self._connected = True
        self._failure = None
        return idn

    def _transport_idn(self):
        query = self._protocol.get("idn_query")
        if not query:
            return f"{self.name} (SCPI)"
        response = self._transport.query(query).strip()
        return response or f"{self.name} (SCPI)"

    def close(self):
        try:
            self.stop()
        finally:
            with contextlib.suppress(Exception):
                self._transport.close()
            self._mark_disconnected()


class ModbusPowerController(SoftwareSquareController):
    """Profile-driven Modbus RTU current source.

    Current is written as a scaled 16-bit register; output is written with
    function 05 (coil) or 06 (holding register) and read with 03/04.
    """

    def __init__(self, spec, client=None):
        super().__init__(spec)
        protocol = spec.protocol_config
        self._protocol = protocol
        self._client = client or ModbusRtuClient(
            spec.transport, unit_id=protocol["unit_id"])

    def _encode_current(self, amps):
        register = self._protocol["set_current"]
        raw = int(round(float(amps) / register["scale"]))
        if register.get("signed", True):
            if not (-32768 <= raw <= 32767):
                raise PowerError(
                    f"电流 {amps:g} A 超出 16 位有符号寄存器范围")
            if raw < 0:
                raw += 0x10000
        elif not (0 <= raw <= 0xFFFF):
            raise PowerError(
                f"电流 {amps:g} A 超出 16 位无符号寄存器范围")
        return raw

    def _write_current(self, amps):
        register = self._protocol["set_current"]
        self._client.write_register(
            register["address"], self._encode_current(amps), function=6)

    def _write_output(self, on):
        register = self._protocol["set_output"]
        value = register["on"] if on else register["off"]
        self._client.write_register(
            register["address"], value, function=register.get("function", 6))

    def _read_output(self):
        register = self._protocol["read_output"]
        function = register.get("function", 3)
        if function == 1:
            value = self._client.read_coils(register["address"], count=1)[0]
        else:
            value = self._client.read_registers(
                register["address"], count=1, function=function)[0]
        masked = value & register.get("mask", 0xFFFF)
        return masked in register["on_values"]

    def connect(self):
        if self._connected:
            return self._modbus_idn()
        try:
            self._client.open()
            for item in self._protocol.get("setup", []):
                self._client.write_register(
                    item["address"], item["value"],
                    function=item["function"])
            self._read_output()
        except Exception:
            with contextlib.suppress(Exception):
                self._client.close()
            self._mark_disconnected()
            raise
        self._connected = True
        self._failure = None
        return self._modbus_idn()

    def _modbus_idn(self):
        port = self.spec.transport.get("port", "?")
        return (f"{self.name} · Modbus RTU {port} · "
                f"unit {self._protocol['unit_id']}")

    def close(self):
        try:
            self.stop()
        finally:
            with contextlib.suppress(Exception):
                self._client.close()
            self._mark_disconnected()
