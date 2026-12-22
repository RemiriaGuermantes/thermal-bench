"""Power profiles: user-editable descriptions of sources and protocols.

A profile is a JSON document.  It describes the transport (raw TCP, serial,
or VISA), the protocol (SCPI or Modbus RTU), the command/register mapping and
the electrical limits of the source.  The original application's instrument-
specific driver is intentionally not part of this repository.
"""
from __future__ import annotations

import json
import math
import pathlib
import string

from core import i18n
from dataclasses import dataclass, field

from core.runtime import app_root

from .base import (MAX_COMPLIANCE, MAX_DURATION, MAX_FREQUENCY,
                   MIN_COMPLIANCE, MIN_FREQUENCY, PowerCapabilities, PowerError)

PROFILE_FOLDER_NAME = "power_profiles"


@dataclass(frozen=True)
class PowerBackendSpec:
    id: str
    label: str
    capabilities: PowerCapabilities
    simulated: bool
    requires_network: bool = False
    description: str = ""
    protocol: str = "simulated"
    transport: dict = field(default_factory=dict)
    protocol_config: dict = field(default_factory=dict)


SIM_CAPABILITIES = PowerCapabilities(
    backend_id="sim",
    display_name=i18n.t("模拟电源"),
    short_name=i18n.t("模拟"),
    max_current=1.0,
    min_current=-1.0,
    waveforms=("square", "sine"),
    simulated=True,
)
SIM_SPEC = PowerBackendSpec(
    id="sim",
    label=i18n.t("模拟电源"),
    capabilities=SIM_CAPABILITIES,
    simulated=True,
    description=i18n.t("内置模拟电源；用于调试和没有硬件的演示，不产生真实电流。"),
    protocol="simulated",
)
SIM_SWITCH_CAPABILITIES = PowerCapabilities(
    backend_id="sim_switch",
    display_name=i18n.t("模拟继电器"),
    short_name=i18n.t("模拟继电器"),
    max_current=0.0,
    min_current=0.0,
    min_compliance=0.0,
    max_compliance=0.0,
    waveforms=("square",),
    simulated=True,
    control_mode="switch",
)
SIM_SWITCH_SPEC = PowerBackendSpec(
    id="sim_switch",
    label=i18n.t("模拟继电器"),
    capabilities=SIM_SWITCH_CAPABILITIES,
    simulated=True,
    description=i18n.t("内置模拟继电器；只有开关量和周期，用于验证开关量模式。"),
    protocol="simulated",
)


def profile_directory():
    """Writable directory for user power profiles (next to the program/data)."""
    return app_root() / PROFILE_FOLDER_NAME


def ensure_profile_directory():
    directory = profile_directory()
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return directory


_SPECS = []
_ERRORS = []
_LOADED = False


def _number(value, name, *, minimum=None, maximum=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} 必须是数字")
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name} 必须是有限数")
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} 不能小于 {minimum:g}")
    if maximum is not None and value > maximum:
        raise ValueError(f"{name} 不能大于 {maximum:g}")
    return value


def _integer(value, name, *, minimum=None, maximum=None):
    if isinstance(value, bool):
        raise ValueError(f"{name} 必须是整数")
    if isinstance(value, float) and not value.is_integer():
        raise ValueError(f"{name} 必须是整数")
    try:
        value = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} 必须是整数") from None
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} 不能小于 {minimum}")
    if maximum is not None and value > maximum:
        raise ValueError(f"{name} 不能大于 {maximum}")
    return value


def _text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} 必须是非空字符串")
    return value.strip()


def _command_list(value, name, *, allow_empty=True):
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"{name} 必须是字符串或字符串列表")
    commands = []
    for command in value:
        if not isinstance(command, str) or not command.strip():
            raise ValueError(f"{name} 中的每条命令都必须是非空字符串")
        commands.append(command)
    if not allow_empty and not commands:
        raise ValueError(f"{name} 不能为空")
    return commands


def _transport(data):
    if not isinstance(data, dict):
        raise ValueError("transport 必须是对象")
    kind = _text(data.get("type"), "transport.type").lower()
    result = {"type": kind}
    if kind == "tcp":
        result["host"] = _text(data.get("host"), "transport.host")
        result["port"] = _integer(data.get("port", 5025), "transport.port",
                                  minimum=1, maximum=65535)
        result["timeout"] = _number(data.get("timeout", 2.0),
                                    "transport.timeout", minimum=0.01)
        result["terminator"] = data.get("terminator", "\n")
        if not isinstance(result["terminator"], str):
            raise ValueError("transport.terminator 必须是字符串")
    elif kind == "serial":
        result["port"] = _text(data.get("port"), "transport.port")
        result["baudrate"] = _integer(data.get("baudrate", 115200),
                                      "transport.baudrate",
                                      minimum=1, maximum=4000000)
        result["bytesize"] = _integer(data.get("bytesize", 8),
                                      "transport.bytesize",
                                      minimum=5, maximum=8)
        result["parity"] = str(data.get("parity", "N")).upper()
        if result["parity"] not in ("N", "E", "O", "M", "S"):
            raise ValueError("transport.parity 只能是 N/E/O/M/S")
        result["stopbits"] = _number(data.get("stopbits", 1),
                                     "transport.stopbits")
        if result["stopbits"] not in (1, 1.5, 2):
            raise ValueError("transport.stopbits 只能是 1/1.5/2")
        result["timeout"] = _number(data.get("timeout", 1.0),
                                    "transport.timeout", minimum=0.01)
        result["terminator"] = data.get("terminator", "\n")
        if not isinstance(result["terminator"], str):
            raise ValueError("transport.terminator 必须是字符串")
    elif kind == "visa":
        result["resource"] = _text(data.get("resource"), "transport.resource")
        result["timeout_ms"] = _integer(data.get("timeout_ms", 2000),
                                        "transport.timeout_ms",
                                        minimum=1)
        result["terminator"] = data.get("terminator", "\n")
        if not isinstance(result["terminator"], str):
            raise ValueError("transport.terminator 必须是字符串")
    else:
        raise ValueError("transport.type 只支持 tcp、serial 或 visa")
    return result


def _check_placeholders(commands, allowed, name):
    formatter = string.Formatter()
    for command in commands:
        try:
            fields = {field_name for _text_part, field_name, _format_spec,
                      _conversion in formatter.parse(command)
                      if field_name is not None}
        except ValueError as exc:
            raise ValueError(f"{name} 的命令模板无效：{command!r}") from exc
        unknown = fields - set(allowed)
        if unknown:
            raise ValueError(
                f"{name} 使用了未知占位符：{sorted(unknown)}；"
                f"可用：{sorted(allowed)}")


def _scpi_protocol(data, transport, mode="current"):
    if transport["type"] not in ("tcp", "serial", "visa"):
        raise ValueError("SCPI 需要 tcp、serial 或 visa 传输")
    commands = data.get("commands")
    if not isinstance(commands, dict):
        raise ValueError("protocol.commands 必须是对象")
    required = ["output_on", "output_off", "output_query"]
    if mode == "current":
        required.append("set_current")
    for key in required:
        if key not in commands:
            raise ValueError(f"SCPI 缺少 commands.{key}")
    protocol = {
        "clear": _command_list(commands.get("clear"), "commands.clear"),
        "setup": _command_list(commands.get("setup"), "commands.setup"),
        "set_current": _command_list(
            commands.get("set_current"), "commands.set_current",
            allow_empty=False) if commands.get("set_current") is not None else [],
        "set_compliance": _command_list(
            commands.get("set_compliance"), "commands.set_compliance"),
        "output_on": _command_list(
            commands.get("output_on"), "commands.output_on",
            allow_empty=False),
        "output_off": _command_list(
            commands.get("output_off"), "commands.output_off",
            allow_empty=False),
        "abort": _command_list(commands.get("abort"), "commands.abort"),
        "output_query": commands.get("output_query"),
    }
    if not isinstance(protocol["output_query"], str) or not protocol["output_query"].strip():
        raise ValueError("commands.output_query 必须是非空字符串")
    protocol["idn_query"] = data.get("idn_query", "*IDN?")
    if protocol["idn_query"] is not None and not isinstance(protocol["idn_query"], str):
        raise ValueError("protocol.idn_query 必须是字符串或 null")
    if protocol["idn_query"] is not None and not protocol["idn_query"].strip():
        protocol["idn_query"] = None
    protocol["output_on_values"] = [
        str(value) for value in data.get("output_on_values", ["1", "ON"])]
    if not protocol["output_on_values"]:
        raise ValueError("protocol.output_on_values 不能为空")
    protocol["compliance_query"] = data.get("compliance_query")
    if protocol["compliance_query"] is not None and not isinstance(
            protocol["compliance_query"], str):
        raise ValueError("protocol.compliance_query 必须是字符串或 null")
    protocol["compliance_on_values"] = [
        str(value) for value in data.get("compliance_on_values", ["1", "ON"])]
    if not protocol["compliance_on_values"]:
        raise ValueError("protocol.compliance_on_values 不能为空")
    _check_placeholders(protocol["setup"], (), "commands.setup")
    _check_placeholders(protocol["set_current"],
                        ("current", "current_mA"), "commands.set_current")
    _check_placeholders(protocol["set_compliance"],
                        ("compliance",), "commands.set_compliance")
    return protocol


def _register(value, name, *, signed=False, needs_scale=True):
    if not isinstance(value, dict):
        raise ValueError(f"registers.{name} 必须是对象")
    register = {
        "address": _integer(value.get("address"), f"registers.{name}.address",
                            minimum=0, maximum=65535),
    }
    if needs_scale:
        register["scale"] = _number(value.get("scale"),
                                    f"registers.{name}.scale",
                                    minimum=1e-12)
    if signed:
        register["signed"] = bool(value.get("signed", True))
    return register


def _modbus_setup(values):
    if values is None:
        return []
    if not isinstance(values, list):
        raise ValueError("protocol.setup 必须是列表")
    setup = []
    for index, item in enumerate(values, 1):
        if not isinstance(item, dict):
            raise ValueError(f"protocol.setup[{index}] 必须是对象")
        function = _integer(item.get("function", 6),
                            f"protocol.setup[{index}].function",
                            minimum=5, maximum=6)
        address = _integer(item.get("address"),
                           f"protocol.setup[{index}].address",
                           minimum=0, maximum=65535)
        value = _integer(item.get("value"),
                         f"protocol.setup[{index}].value",
                         minimum=0,
                         maximum=1 if function == 5 else 65535)
        setup.append({"address": address, "value": value,
                      "function": function})
    return setup


def _modbus_protocol(data, transport, mode="current"):
    if transport["type"] != "serial":
        raise ValueError("Modbus RTU 目前只支持 serial 传输")
    registers = data.get("registers")
    if not isinstance(registers, dict):
        raise ValueError("protocol.registers 必须是对象")
    current_register = (_register(registers.get("set_current"),
                                  "set_current", signed=True)
                        if registers.get("set_current") is not None else None)
    if mode == "current" and current_register is None:
        raise ValueError("protocol.registers 缺少 set_current")
    if registers.get("set_output") is None:
        raise ValueError("protocol.registers 缺少 set_output")
    if registers.get("read_output") is None:
        raise ValueError("protocol.registers 缺少 read_output")
    output_register = _register(registers.get("set_output"), "set_output",
                                needs_scale=False)
    output_register["function"] = _integer(
        registers["set_output"].get("function", 6),
        "registers.set_output.function", minimum=5, maximum=6)
    if output_register["function"] == 5:
        output_register["on"] = _integer(
            registers["set_output"].get("on", 1),
            "registers.set_output.on", minimum=0, maximum=1)
        output_register["off"] = _integer(
            registers["set_output"].get("off", 0),
            "registers.set_output.off", minimum=0, maximum=1)
    else:
        output_register["on"] = _integer(
            registers["set_output"].get("on", 1),
            "registers.set_output.on", minimum=0, maximum=65535)
        output_register["off"] = _integer(
            registers["set_output"].get("off", 0),
            "registers.set_output.off", minimum=0, maximum=65535)
    read_register = _register(registers.get("read_output"), "read_output",
                              needs_scale=False)
    read_register["function"] = _integer(
        registers["read_output"].get("function", 3),
        "registers.read_output.function", minimum=1, maximum=4)
    if read_register["function"] == 2:
        raise ValueError("registers.read_output.function 只支持 1、3 或 4")
    on_values = registers["read_output"].get("on_values", [1])
    if not isinstance(on_values, list) or not on_values:
        raise ValueError("registers.read_output.on_values 必须是非空列表")
    read_register["on_values"] = [
        _integer(value, "registers.read_output.on_values", minimum=0,
                 maximum=65535)
        for value in on_values]
    read_register["mask"] = _integer(
        registers["read_output"].get("mask", 0xFFFF),
        "registers.read_output.mask", minimum=0, maximum=65535)
    return {
        "unit_id": _integer(data.get("unit_id", 1), "unit_id",
                            minimum=1, maximum=247),
        "setup": _modbus_setup(data.get("setup")),
        "set_current": current_register,
        "set_output": output_register,
        "read_output": read_register,
    }


def _profile(data, filename):
    if not isinstance(data, dict):
        raise ValueError("顶层必须是 JSON 对象")
    profile_id = _text(data.get("id"), "id")
    if profile_id in (SIM_SPEC.id, SIM_SWITCH_SPEC.id):
        raise ValueError(f"id 不能使用保留值 {profile_id}")
    label = _text(data.get("label"), "label")
    short_name = _text(data.get("short_name", label), "short_name")
    mode = str(data.get("mode", "current")).strip().lower()
    if mode not in ("current", "switch"):
        raise ValueError("mode 必须是 current 或 switch")
    transport = _transport(data.get("transport"))
    protocol_data = data.get("protocol")
    if not isinstance(protocol_data, dict):
        raise ValueError("protocol 必须是对象")
    protocol_type = _text(protocol_data.get("type"), "protocol.type").lower()
    if protocol_type == "scpi":
        protocol_config = _scpi_protocol(protocol_data, transport, mode)
    elif protocol_type in ("modbus", "modbus_rtu"):
        protocol_type = "modbus_rtu"
        protocol_config = _modbus_protocol(protocol_data, transport, mode)
    else:
        raise ValueError("protocol.type 只支持 scpi 或 modbus_rtu")

    caps = data.get("capabilities")
    if not isinstance(caps, dict):
        raise ValueError("capabilities 必须是对象")
    if mode == "switch":
        max_current = 0.0
        min_current = 0.0
        min_compliance = 0.0
        max_compliance = 0.0
    else:
        max_current = _number(caps.get("max_current"),
                              "capabilities.max_current", minimum=1e-6)
        min_current = _number(caps.get("min_current", -max_current),
                              "capabilities.min_current")
        min_compliance = _number(
            caps.get("min_compliance", MIN_COMPLIANCE),
            "capabilities.min_compliance", minimum=0)
        max_compliance = _number(
            caps.get("max_compliance", MAX_COMPLIANCE),
            "capabilities.max_compliance", minimum=min_compliance)
    min_frequency = _number(
        caps.get("min_frequency", MIN_FREQUENCY),
        "capabilities.min_frequency", minimum=1e-9)
    max_frequency = _number(
        caps.get("max_frequency", MAX_FREQUENCY),
        "capabilities.max_frequency", minimum=min_frequency)
    max_duration = _number(
        caps.get("max_duration", MAX_DURATION),
        "capabilities.max_duration", minimum=1e-6)
    waveforms = caps.get("waveforms", ["square"])
    if not isinstance(waveforms, (list, tuple)) or not waveforms:
        raise ValueError("capabilities.waveforms 必须是非空列表")
    waveforms = tuple(str(item).lower() for item in waveforms)
    if waveforms != ("square",):
        raise ValueError(
            "通用适配器只支持方波（软件切换输出）；正弦波需要设备专用驱动")
    capabilities = PowerCapabilities(
        backend_id=profile_id,
        display_name=label,
        short_name=short_name,
        max_current=max_current,
        min_current=min_current,
        min_compliance=min_compliance,
        max_compliance=max_compliance,
        waveforms=waveforms,
        min_frequency=min_frequency,
        max_frequency=max_frequency,
        max_duration=max_duration,
        simulated=False,
        requires_network=transport["type"] in ("tcp", "visa"),
        control_mode=mode,
    )
    return PowerBackendSpec(
        id=profile_id,
        label=label,
        capabilities=capabilities,
        simulated=False,
        requires_network=capabilities.requires_network,
        description=str(data.get("description", "")).strip(),
        protocol=protocol_type,
        transport=transport,
        protocol_config=protocol_config,
    )


def reload_profiles(directory=None):
    """Reload built-in + user profiles; return a list of readable errors."""
    directory = (pathlib.Path(directory) if directory is not None
                 else profile_directory())
    specs = [SIM_SPEC, SIM_SWITCH_SPEC]
    errors = []
    seen_ids = {SIM_SPEC.id, SIM_SWITCH_SPEC.id}
    seen_labels = {SIM_SPEC.label, SIM_SWITCH_SPEC.label}
    if directory.exists():
        try:
            files = sorted(directory.glob("*.json"))
        except OSError as exc:
            files = []
            errors.append(f"{directory}: {exc}")
        for path in files:
            try:
                data = json.loads(path.read_text(encoding="utf-8-sig"))
                spec = _profile(data, path.name)
            except Exception as exc:
                errors.append(f"{path.name}: {exc}")
                continue
            if spec.id in seen_ids:
                errors.append(f"{path.name}: id 重复：{spec.id}")
                continue
            if spec.label in seen_labels:
                errors.append(f"{path.name}: label 重复：{spec.label}")
                continue
            seen_ids.add(spec.id)
            seen_labels.add(spec.label)
            specs.append(spec)
    _SPECS[:] = specs
    _ERRORS[:] = errors
    global _LOADED
    _LOADED = True
    return list(errors)


def backend_specs():
    if not _LOADED:
        reload_profiles()
    return tuple(_SPECS)


def profile_errors():
    if not _LOADED:
        reload_profiles()
    return list(_ERRORS)


def backend_spec(backend_id):
    for spec in backend_specs():
        if spec.id == backend_id:
            return spec
    raise PowerError(f"未知电源配置：{backend_id}")


def backend_labels():
    return [spec.label for spec in backend_specs()]


def backend_label(backend_id):
    return backend_spec(backend_id).label


def backend_id_from_label(label):
    for spec in backend_specs():
        if spec.label == label:
            return spec.id
    raise PowerError(f"未知电源配置：{label}")


def backend_capabilities(backend_id):
    return backend_spec(backend_id).capabilities
