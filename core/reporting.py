"""统一的实验数据输出版面。

一次结果固定分成三段，供界面折叠显示和文本报告完整展开时共同使用：

    一、监测到的数据
    二、须填写的参数
    三、最终结果

会话定位信息放在页眉，不单独成段。原始时间序列仍以 raw_*.csv 为唯一
数据源；这里列的是采集/拟合时实际使用的数据和参数摘要。
"""
from __future__ import annotations

from dataclasses import dataclass, field
import pathlib
import re

import numpy as np

from core import i18n, storage

TITLE = i18n.t("测热导台 · 实验数据输出")

MONITOR = "monitor"
INPUTS = "inputs"
RESULTS = "results"

SECTION_TITLES = {
    MONITOR: i18n.t("一、监测到的数据"),
    INPUTS: i18n.t("二、须填写的参数"),
    RESULTS: i18n.t("三、最终结果"),
}

_MODE_NAMES = {
    storage.MODE_SAMPLE: i18n.t("单一样品（模式 A）"),
    storage.MODE_SWITCH: i18n.t("整体测量（模式 B）"),
}

_STATE_SLUG = {
    "ON（充氦导通）": "ON",
    "OFF（抽气断开）": "OFF",
    "自定义": "CUSTOM",
}

_SWITCH_STATE_ORDER = ("ON（充氦导通）", "OFF（抽气断开）")


def _switch_states(result):
    states = (result or {}).get("states")
    return states if isinstance(states, dict) else None


def _switch_is_dynamic(result):
    """是否为新版两端动态热导（而非旧整体热开关记录）。"""
    result = result or {}
    if result.get("model_version") == "conductance_v2":
        return True
    models = result.get("results")
    return (isinstance(models, dict) and "k0" in models and "kfit" in models)


@dataclass
class ReportSection:
    key: str
    title: str
    lines: list[str] = field(default_factory=list)


@dataclass
class ReportDocument:
    header: list[str]
    sections: list[ReportSection]

    def section(self, key: str) -> ReportSection | None:
        for section in self.sections:
            if section.key == key:
                return section
        return None

    def render_text(self, include_title: bool = True) -> str:
        """完整文本：所有段落展开，用于 report.txt / recalc_report.txt。"""
        out = [i18n.t(TITLE), ""] if include_title else []
        out.extend(i18n.t(line) for line in self.header)
        if self.header:
            out.append("")
        for section in self.sections:
            out.append(i18n.t(section.title))
            if section.lines:
                out.extend("  " + i18n.t(line) for line in section.lines)
            else:
                out.append("  " + i18n.t("（尚无数据）"))
            out.append("")
        return "\n".join(out).rstrip() + "\n"


# ------------------------------------------------------------------ 小工具
def _resolve_raw(directory, value):
    if not value:
        return None
    path = pathlib.Path(str(value))
    if not path.is_absolute():
        path = pathlib.Path(directory) / path
    return path


def _fmt(value, spec="g", fallback="—"):
    try:
        if value is None or (isinstance(value, str) and not value.strip()):
            return fallback
        return format(float(value), spec)
    except (TypeError, ValueError):
        return fallback


def _fmt_range(values, spec=".2f", unit=""):
    arr = np.asarray(values, dtype=float)
    arr = arr[np.isfinite(arr)]
    if arr.size == 0:
        return "全部缺测"
    text = f"{arr.min():{spec}}–{arr.max():{spec}}"
    return f"{text} {unit}".rstrip()


def _environment_metrics_text(entry):
    """测点的环境漂移/冷端幅值诊断；只显示，不参与拟合算法。"""
    parts = []
    cold = entry.get("cold_amplitude")
    drift = entry.get("ambient_drift_per_period")
    try:
        cold_value = float(cold)
        if np.isfinite(cold_value):
            parts.append(f"冷端基波 {cold_value:.3f} °C")
    except (TypeError, ValueError):
        cold_value = float("nan")
    try:
        drift_value = float(drift)
        if np.isfinite(drift_value):
            parts.append(f"环境漂移/周期 {drift_value:+.3f} °C")
    except (TypeError, ValueError):
        drift_value = float("nan")
    if np.isfinite(cold_value) and np.isfinite(drift_value) and abs(drift_value) > 1e-9:
        parts.append(f"冷端幅值/环境漂移 {cold_value / abs(drift_value):.2f}")
    return "；".join(parts)


def _header_mode(mode):
    return _MODE_NAMES.get(mode, str(mode or "未知模式"))


def _header_source(meta):
    if meta.get("simulated"):
        return "模拟（SIM，非实测）"
    source = str(meta.get("source") or "").strip()
    if source and source.upper() != "SIM":
        return f"实测（{source}）"
    return "实测"


def _header(directory, meta, mode):
    lines = [
        f"模式：{_header_mode(mode)}",
        f"数据来源：{_header_source(meta)}",
        f"会话：{pathlib.Path(directory).name}",
        f"会话目录：{directory}",
    ]
    created = meta.get("created")
    if created:
        lines.append(f"创建时间：{created}")
    return lines


def _infer_mode(directory, meta):
    mode = meta.get("mode")
    if mode in _MODE_NAMES:
        return mode
    name = pathlib.Path(directory).name
    if "_sample_" in name:
        return storage.MODE_SAMPLE
    if "_switch_" in name:
        return storage.MODE_SWITCH
    return None


# ------------------------------------------------------------------ 原始数据摘要
def raw_summary_line(path) -> str:
    """一个 raw 文件的采样摘要，用于“监测到的数据”一节。"""
    try:
        t, hot, cold, ambient = storage.read_raw(path)
    except Exception as exc:  # 历史数据里可能存在损坏或空文件
        return f"{pathlib.Path(path).name}：无法读取（{type(exc).__name__}: {exc}）"
    n = len(t)
    ambient_finite = int(np.count_nonzero(np.isfinite(ambient)))
    ambient_missing = n - ambient_finite
    if ambient_finite == 0:
        ambient_text = "T_amb 全部缺测"
    else:
        ambient_text = f"T_amb {_fmt_range(ambient, unit='°C')}"
        if ambient_missing:
            ambient_text += f"（缺测 {ambient_missing} 行）"
    if n == 0:
        return f"{pathlib.Path(path).name}：没有可用数据"
    return (f"{pathlib.Path(path).name}：{n} 点，"
            f"t {t[0]:.1f}–{t[-1]:.1f} s；"
            f"T_hot {_fmt_range(hot, unit='°C')}；"
            f"T_cold {_fmt_range(cold, unit='°C')}；"
            f"{ambient_text}")


def _comment_lines(path, limit=8):
    lines = []
    try:
        with open(path, encoding="utf-8") as handle:
            for _ in range(limit):
                line = handle.readline()
                if not line:
                    break
                if line.startswith("#"):
                    lines.append(line[1:].strip())
                else:
                    break
    except OSError:
        pass
    return lines


def _sample_header_settings(path):
    """从模式 A 的 raw 文件头里读采集设置，兼容旧会话。"""
    values = {}
    for line in _comment_lines(path):
        for key, pattern, cast in (
            ("skip", r"丢弃=(\d+)", int),
            ("cycles", r"采集=(\d+)", int),
            ("dt_s", r"采样间隔=([\d.]+)s", float),
        ):
            match = re.search(pattern, line)
            if match and key not in values:
                try:
                    values[key] = cast(match.group(1))
                except ValueError:
                    pass
    return values


def _period_from_name(path):
    match = re.match(r"raw_T([\d.]+)s", pathlib.Path(path).name)
    if not match:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def _raw_paths(directory, pattern="raw*.csv"):
    files = sorted(pathlib.Path(directory).glob(pattern))
    return [p for p in files if p.is_file()]


def _used_raw_paths(directory, result, mode):
    """优先使用该次结果实际用到的 raw 文件。"""
    if mode == storage.MODE_SAMPLE:
        entries = (result or {}).get("points") or []
        used = []
        for entry in entries:
            raw = entry.get("raw")
            if raw:
                path = _resolve_raw(directory, raw)
                if path is not None and path.is_file() and path not in used:
                    used.append(path)
        if used:
            return used
    elif mode == storage.MODE_SWITCH:
        if _switch_is_dynamic(result):
            used = []
            for entry in (result or {}).get("points") or []:
                raw = entry.get("raw")
                if raw:
                    path = _resolve_raw(directory, raw)
                    if path is not None and path.is_file() and path not in used:
                        used.append(path)
            if used:
                return used
        states = _switch_states(result)
        if states:
            used = []
            for state in _SWITCH_STATE_ORDER + tuple(
                    key for key in states if key not in _SWITCH_STATE_ORDER):
                entry = states.get(state) or {}
                raw = entry.get("raw")
                if raw:
                    path = _resolve_raw(directory, raw)
                    if path is not None and path.is_file() and path not in used:
                        used.append(path)
            if used:
                return used
        raw = (result or {}).get("raw")
        if raw:
            path = _resolve_raw(directory, raw)
            if path is not None and path.is_file():
                return [path]
        state = (result or {}).get("state")
        if state:
            slug = _STATE_SLUG.get(state, str(state).split("（", 1)[0])
            candidates = sorted(directory.glob(f"raw_{slug}_*.csv"),
                                key=lambda item: item.stat().st_mtime)
            if candidates:
                return [candidates[-1]]
    return _raw_paths(directory)


# ------------------------------------------------------------------ 章节内容
def _monitor_section(directory, mode, result, meta=None, raw_paths=None):
    lines = []
    meta = meta or {}
    mapping_lines = _channel_mapping_lines(meta, result)
    if mapping_lines is not None:
        lines.extend(mapping_lines)
    elif mode == storage.MODE_SAMPLE:
        lines.append("通道：CH1 加热端、CH2/CH3 冷端（程序自动检测当前接入的一路）、"
                     "CH4 环境；CH4 仅作环境记录，不参与模式 A 反演；"
                     "具体冷端通道见 raw 文件头。")
    elif _switch_is_dynamic(result):
        lines.append("通道：CH1 加热端、CH2/CH3 冷端铜参考块（程序自动检测当前接入的一路）、"
                     "CH4 环境；CH4 仅作环境记录；具体冷端通道见 raw 文件头。")
    else:
        lines.append("通道：CH1 加热端、CH2/CH3 冷端（程序自动检测当前接入的一路）、"
                     "CH4 环境；环境温度参与漏热项 K；具体冷端通道见 raw 文件头。")
    paths = list(raw_paths) if raw_paths is not None else _used_raw_paths(
        directory, result, mode)
    if not paths:
        lines.append("原始数据：尚未采集（尚无 raw 文件）。")
    else:
        lines.append("原始数据文件（完整时序以 raw 文件为准）：")
        for path in paths:
            lines.append(raw_summary_line(path))
    if mode == storage.MODE_SAMPLE:
        point_lines = []
        for entry in (result or {}).get("points") or []:
            try:
                period = float(entry["period"])
                ratio = complex(float(entry["ratio_re"]), float(entry["ratio_im"]))
            except (KeyError, TypeError, ValueError):
                continue
            cycles = entry.get("cycles")
            lag = float(np.degrees((-np.angle(ratio)) % (2 * np.pi)))
            line = (f"测点 T={period:g} s：稳态周期 "
                    f"{cycles if cycles is not None else '—'} 个，"
                    f"相位滞后 {lag:.1f}°，幅值比 {abs(ratio):.4f}")
            source = entry.get("tec_source") or "电源"
            if entry.get("tec_enabled"):
                if entry.get("tec_mode") == "switch":
                    line += f"；{source} 开关量"
                else:
                    wave = {"square": "方波 50%", "sine": "正弦"}.get(
                        entry.get("tec_waveform"),
                        entry.get("tec_waveform") or "—")
                    line += (f"；{source} {wave} ±"
                             f"{float(entry.get('tec_amplitude_mA', 0.0)):.2f} mA")
            elif "tec_enabled" in entry:
                line += f"；{source} 未启用"
            if entry.get("tec_compliance_hit"):
                line += "；COMPLIANCE（实际电流可能低于设定）"
            environment = _environment_metrics_text(entry)
            if environment:
                line += "；" + environment
            point_lines.append(line)
        if point_lines:
            lines.append("测点摘要：")
            lines.extend(point_lines)
    elif mode == storage.MODE_SWITCH and _switch_is_dynamic(result):
        point_lines = []
        for entry in (result or {}).get("points") or []:
            try:
                period = float(entry["period"])
                ratio = complex(float(entry["ratio_re"]),
                                float(entry["ratio_im"]))
            except (KeyError, TypeError, ValueError):
                continue
            lag = float(np.degrees((-np.angle(ratio)) % (2 * np.pi)))
            line = (f"T={period:g} s：相位滞后 {lag:.1f}°，"
                    f"幅值比 {abs(ratio):.4f}")
            source = entry.get("tec_source") or "电源"
            if entry.get("tec_enabled"):
                if entry.get("tec_mode") == "switch":
                    line += f"；{source} 开关量"
                else:
                    wave = {"square": "方波 50%", "sine": "正弦"}.get(
                        entry.get("tec_waveform"),
                        entry.get("tec_waveform") or "—")
                    line += (f"；{source} {wave} ±"
                             f"{float(entry.get('tec_amplitude_mA', 0.0)):.2f} mA")
            elif "tec_enabled" in entry:
                line += f"；{source} 未启用"
            if entry.get("tec_compliance_hit"):
                line += "；COMPLIANCE（实际电流可能低于设定）"
            environment = _environment_metrics_text(entry)
            if environment:
                line += "；" + environment
            point_lines.append(line)
        if point_lines:
            lines.append("测点摘要：")
            lines.extend(point_lines)
    return ReportSection(MONITOR, SECTION_TITLES[MONITOR], lines)


def _first_value(*values):
    for value in values:
        if value is not None:
            return value
    return None


def _channel_mapping_lines(meta, result):
    """新会话按通道角色映射描述；旧会话返回 None 以沿用旧通道说明。"""
    result = result or {}
    marker = ("channel_map" in result or "channel_map" in meta
              or "power_control" in result or "power_control" in meta)
    if not marker:
        return None
    entries = _first_value(result.get("channel_map"), meta.get("channel_map"))
    if not entries:
        if _first_value(result.get("simulated"), meta.get("simulated")):
            return ["通道角色：模拟温度源（SIM），加热端 / 冷端 / 环境为固定模拟通道；"
                    "非实测数据。"]
        return ["通道角色：未配置测温设备（无有效角色映射记录）。"]
    by_role = {}
    for entry in entries:
        if isinstance(entry, dict) and entry.get("role"):
            by_role[entry["role"]] = entry
    role_names = (("hot", "加热端"), ("cold", "冷端"), ("ambient", "环境"))
    parts = []
    for key, name in role_names:
        entry = by_role.get(key)
        if entry is None:
            parts.append(f"{name} 未指定" + ("（可选）" if key == "ambient" else ""))
            continue
        port = entry.get("port") or "—"
        channel = entry.get("channel")
        channel_text = f"CH{channel}" if channel is not None else "CH—"
        detail = []
        if entry.get("profile_label"):
            detail.append(str(entry["profile_label"]))
        if entry.get("unit_id") is not None:
            detail.append(f"地址 {entry['unit_id']}")
        suffix = f"（{'，'.join(detail)}）" if detail else ""
        parts.append(f"{name} = {port} · {channel_text}{suffix}")
    return ["通道角色：" + "；".join(parts) + "。",
            "测量只读取加热端、冷端和可选环境端；由设备页的角色映射确定。"]


def _sample_input_section(directory, meta, result):
    result = result or {}
    raw_files = _used_raw_paths(directory, result, storage.MODE_SAMPLE)
    header_settings = {}
    for path in raw_files:
        for key, value in _sample_header_settings(path).items():
            header_settings.setdefault(key, value)
    periods = []
    for entry in result.get("points") or []:
        if entry.get("period") is not None:
            periods.append(float(entry["period"]))
    if not periods:
        periods = sorted(
            period for period in (_period_from_name(p) for p in _raw_paths(directory))
            if period is not None)
    lines = []
    sample = _first_value(meta.get("sample"), meta.get("label"), "—")
    lines.append(f"样品预设：{sample}")
    L_mm = _first_value(result.get("L_mm"), meta.get("L_mm"))
    dL_mm = _first_value(result.get("dL_mm"), meta.get("dL_mm"))
    lines.append(f"L = {_fmt(L_mm, '.2f')} mm；dL = {_fmt(dL_mm, '.2f')} mm"
                 "（实测输入，L 不参与拟合）")
    rho = _first_value(result.get("rho"), meta.get("rho"))
    cp = _first_value(result.get("cp"), meta.get("cp"))
    lines.append(f"ρ = {_fmt(rho)} kg/m³；cp = {_fmt(cp)} J/(kg·K)")
    if periods:
        lines.append("加热周期：" + "、".join(f"{p:g}" for p in sorted(set(periods))) + " s")
    else:
        lines.append("加热周期：—")
    skip = _first_value(result.get("skip"), meta.get("skip"),
                        header_settings.get("skip"))
    cycles = _first_value(result.get("cycles"), meta.get("cycles"),
                          header_settings.get("cycles"))
    dt = _first_value(result.get("dt_s"), meta.get("dt_s"),
                      meta.get("dt"), header_settings.get("dt_s"))
    lines.append(f"丢弃周期数：{_fmt(skip, 'g')}；采集周期数：{_fmt(cycles, 'g')}")
    lines.append(f"采样间隔：{_fmt(dt, 'g')} s")
    power_control = _first_value(result.get("power_control"),
                                 meta.get("power_control"))
    tec_source = _first_value(result.get("tec_source"), meta.get("tec_source"),
                              "电源")
    power_mode = _first_value(result.get("tec_mode"), meta.get("tec_mode"))
    tec_auto = _first_value(result.get("tec_auto"), meta.get("tec_auto"))
    if power_control is not None:
        lines.append("电源控制：外部手动（在「电源控制」页开启/关断；"
                     "测量页不启停电源）")
        if power_mode is not None:
            lines.append("电源模式：" + ("开关量" if power_mode == "switch"
                                         else "电流源"))
        if tec_auto is not None:
            lines.append("测量时电源输出：" + ("开" if tec_auto else "关"))
    else:
        prompt = _first_value(result.get("prompt"), meta.get("prompt"))
        if prompt is None:
            prompt = any(pathlib.Path(directory).glob("prompts_T*.csv"))
        if tec_auto is None:
            lines.append("手动切换提示：" + ("开" if prompt else "关"))
        else:
            lines.append(f"{tec_source} 自动输出：" + ("开" if tec_auto else "关"))
            lines.append("每半周期提示音：" + ("开" if prompt else "关"))
    ambient_correction = result.get("ambient_correction")
    if ambient_correction is not None:
        method = _first_value(result.get("ambient_correction_method"),
                              meta.get("ambient_correction_method"),
                              "T_amb（环境端）作为额外基线回归项")
        lines.append("环境漂移校正：" + (
            f"已启用（{method}；仅分析，原始数据未改）"
            if ambient_correction else "未启用（默认）"))
    lines.append("温度振幅检测：加热端基波振幅 ≤ 15 °C；超限仅警告，不中止采集")
    lines.append("标定链：普通测量结果不自动套用；请在「标定链」页处理历史数据")
    return ReportSection(INPUTS, SECTION_TITLES[INPUTS], lines)


def _switch_input_section(directory, meta, result):
    result = result or {}
    if (_switch_is_dynamic(result)
            or meta.get("model_version") == "conductance_v2"):
        lines = []
        object_name = _first_value(result.get("object"), meta.get("object"),
                                   meta.get("object_name"), "—")
        lines.append(f"对象名称：{object_name}")
        c_ref = _first_value(result.get("C_ref"), result.get("C_J_per_K"),
                             meta.get("C_ref"), meta.get("C_J_per_K"))
        sigma = _first_value(result.get("sigma_C_ref"), result.get("sigma_C"),
                             meta.get("sigma_C_ref"), meta.get("sigma_C"))
        origin = _first_value(result.get("C_origin"), meta.get("C_origin"), "—")
        try:
            known_c = float(c_ref) > 0
        except (TypeError, ValueError):
            known_c = False
        c_unknown = bool(result.get("C_ref_unknown")) or not known_c
        if c_unknown:
            lines.append("C_ref = 未知（保留为符号 C_ref，不参与拟合）")
        else:
            lines.append(f"C_ref = {_fmt(c_ref, '.3f')} ± "
                         f"{_fmt(sigma, '.3f')} J/K；来源：{origin}")
        block = result.get("block") or {}
        if not block:
            block = {
                "mass_g": meta.get("mass_g"),
                "cp": meta.get("cp"), "extra_C": meta.get("extra_C"),
            }
        if any(block.get(k) is not None for k in ("mass_g", "cp", "extra_C")):
            lines.append(
                f"参考铜块：质量 {_fmt(block.get('mass_g'), 'g')} g，"
                f"cp {_fmt(block.get('cp'), 'g')} J/(kg·K)，"
                f"传感器/胶/夹具附加热容 {_fmt(block.get('extra_C'), '.3g')} J/K")
        tec_source = _first_value(result.get("tec_source"), meta.get("tec_source"),
                                  "电源")
        power_mode = _first_value(result.get("tec_mode"), meta.get("tec_mode"))
        lines.append("测量方法：两端动态热导；热源沿用模式 A 的周期热源；"
                     "C_ref 不参与拟合，未知时保留为符号。")
        if power_mode is not None:
            lines.append("电源模式：" + ("开关量" if power_mode == "switch"
                                         else "电流源"))
        point_entries = result.get("points") or []
        periods = []
        for entry in point_entries:
            try:
                periods.append(float(entry["period"]))
            except (KeyError, TypeError, ValueError):
                continue
        if periods:
            lines.append("频点周期：" + "、".join(f"{p:g}" for p in periods) + " s")
        use_tec = _first_value(result.get("tec_auto"), meta.get("tec_auto"))
        power_control = _first_value(result.get("power_control"),
                                     meta.get("power_control"))
        if power_control is not None:
            lines.append("电源控制：外部手动（在「电源控制」页开启/关断；"
                         "测量页不启停电源）")
            if use_tec is not None:
                lines.append("测量时电源输出：" + ("开" if use_tec else "关"))
        elif use_tec is not None:
            lines.append(f"{tec_source} 自动输出：" + ("开" if use_tec else "关"))
        ambient_correction = result.get("ambient_correction")
        if ambient_correction is not None:
            method = _first_value(result.get("ambient_correction_method"),
                                  meta.get("ambient_correction_method"),
                                  "T_amb（环境端）作为额外基线回归项")
            lines.append("环境漂移校正：" + (
                f"已启用（{method}；仅分析，原始数据未改）"
                if ambient_correction else "未启用（默认）"))
        lines.append("结果始终同时给出 K=0（绝热近似）与 K 拟合两套；"
                     "C_ref 不拟合。")
        return ReportSection(INPUTS, SECTION_TITLES[INPUTS], lines)

    raw_files = _used_raw_paths(directory, result, storage.MODE_SWITCH)
    header_settings = {}
    for path in raw_files:
        for line in _comment_lines(path):
            for key, pattern, cast in (
                ("duration_s", r"时长=([\d.]+)s", float),
                ("dt_s", r"采样间隔=([\d.]+)s", float),
                ("C", r"C=([\d.]+)J/K", float),
                ("sigma_C", r"sigmaC=([\d.]+)", float),
            ):
                match = re.search(pattern, line)
                if match and key not in header_settings:
                    try:
                        header_settings[key] = cast(match.group(1))
                    except ValueError:
                        pass
    lines = []
    states = _switch_states(result)
    object_name = _first_value(result.get("object"),
                               meta.get("object"), meta.get("object_name"))
    if object_name is not None or states is not None:
        lines.append(f"对象名称：{object_name if object_name is not None else '—'}")
        names = [state for state in _SWITCH_STATE_ORDER if states and state in states]
        if names:
            lines.append("状态：" + "、".join(names))
    else:
        object_id = _first_value(result.get("object_id"), meta.get("object_id"))
        state = _first_value(result.get("state"), meta.get("state"), "—")
        lines.append(f"对象：{_fmt(object_id, 'g')}（旧记录）；状态：{state}")
    C = _first_value(result.get("C"), meta.get("C_J_per_K"),
                     header_settings.get("C"))
    sigma_C = _first_value(result.get("sigma_C"), meta.get("sigma_C"),
                           header_settings.get("sigma_C"))
    origin = _first_value(result.get("C_origin"), meta.get("C_origin"), "—")
    lines.append(f"C = {_fmt(C, '.3f')} ± {_fmt(sigma_C, '.3f')} J/K；来源：{origin}")
    duration = _first_value(result.get("duration_s"), meta.get("duration_s"),
                            header_settings.get("duration_s"))
    if duration is not None:
        try:
            duration_text = f"{float(duration):g} s（{float(duration) / 60:.1f} min）"
        except (TypeError, ValueError):
            duration_text = "—"
    else:
        duration_text = "—"
    lines.append(f"采集时长：{duration_text}")
    dt = _first_value(result.get("dt_s"), meta.get("dt_s"),
                      header_settings.get("dt_s"))
    lines.append(f"采样间隔：{_fmt(dt, 'g')} s")
    use_tec = _first_value(result.get("use_tec"), meta.get("use_tec"))
    if use_tec is not None:
        lines.append("电源电流/电压辅助记录：" + ("开" if use_tec else "关"))
    return ReportSection(INPUTS, SECTION_TITLES[INPUTS], lines)


def switch_result_lines(result):
    """把模式 B 的 result.json 条目渲染成结果行。"""
    if not result:
        return ["尚未计算（完成整体测量后点击“计算等效热导 G”）。"]
    g0 = _first_value(result.get("G0"), result.get("G"))
    k0 = _first_value(result.get("K0"), result.get("leak"))
    g_sigma = _first_value(result.get("sigma_G_combined"),
                           result.get("sigma_G"))
    k_sigma = _first_value(result.get("sigma_K_combined"),
                           result.get("sigma_K"))
    lines = [f"G0（未加不确定度）= {_fmt(g0, '.4f')} W/K；"
             f"K0 = {_fmt(k0, '.4f')} W/K"]
    sigma_g_fit = result.get("sigma_G_fit")
    sigma_k_fit = result.get("sigma_K_fit")
    if sigma_g_fit is not None or sigma_k_fit is not None:
        lines.append(f"仅回归：G ± {_fmt(sigma_g_fit, '.4g')}；"
                     f"K ± {_fmt(sigma_k_fit, '.4g')} W/K")
    sigma_g_combined = result.get("sigma_G_combined", g_sigma)
    sigma_k_combined = result.get("sigma_K_combined", k_sigma)
    if sigma_g_combined is not None or sigma_k_combined is not None:
        lines.append(f"加入 C：G ± {_fmt(sigma_g_combined, '.4g')}；"
                     f"K ± {_fmt(sigma_k_combined, '.4g')} W/K")
    sigma_g_expanded = result.get("sigma_G_expanded")
    sigma_k_expanded = result.get("sigma_K_expanded")
    if sigma_g_expanded is not None or sigma_k_expanded is not None:
        lines.append(f"扩展 U(k=2，当前可量化分量)：G ± {_fmt(sigma_g_expanded, '.4g')}；"
                     f"K ± {_fmt(sigma_k_expanded, '.4g')} W/K")
    elif g_sigma is not None or k_sigma is not None:
        lines.append(f"合成标准不确定度：G ± {_fmt(g_sigma, 'g')}；"
                     f"K ± {_fmt(k_sigma, 'g')} W/K")
    quality = []
    if result.get("r2") is not None:
        quality.append(f"R² = {_fmt(result.get('r2'), '.4f')}")
    if result.get("condition") is not None:
        quality.append(f"条件数 = {_fmt(result.get('condition'), '.1e')}")
    if result.get("residual_dw") is not None:
        quality.append(f"DW = {_fmt(result.get('residual_dw'), '.2f')}")
    if result.get("missing_ambient"):
        quality.append(f"环境缺测行 = {result.get('missing_ambient')}")
    if quality:
        lines.append("    ".join(quality))
    lines.append("未纳入：温度传感器校准、时间基准、模型系统误差；"
                 "这里没有完整 GUM 不确定度。")
    for warning in result.get("warnings") or []:
        lines.append(f"提示：{warning}")
    return lines


def _filter_sample_report(lines):
    """结果节只保留结果；频点列表和 L 已分别归入监测/参数节。"""
    out = []
    for line in lines:
        if re.match(r"^\s*L\s*=", line):
            continue
        if re.match(r"^\s*频点\s+\d+\s*个\s*[：:]", line):
            continue
        out.append(line)
    return out


def _sample_results_section(directory, result):
    result = result or {}
    report = result.get("report")
    if report:
        lines = _filter_sample_report(str(report).strip().splitlines())
    else:
        legacy = storage.read_report(directory)
        if legacy:
            lines = _filter_sample_report(legacy.strip().splitlines())
        else:
            lines = ["尚未拟合（至少需要 2 个有效测点，点击“联合拟合 α / τ / H”）。"]
    return ReportSection(RESULTS, SECTION_TITLES[RESULTS], lines)


def _switch_results_section(directory, result):
    result = result or {}
    if _switch_is_dynamic(result):
        report = result.get("report")
        if report:
            lines = str(report).strip().splitlines()
        else:
            lines = ["尚未拟合（完成多周期采集后点击“拟合热导 G”）。"]
        return ReportSection(RESULTS, SECTION_TITLES[RESULTS], lines)
    states = _switch_states(result)
    if states is not None:
        lines = []
        for state in _SWITCH_STATE_ORDER:
            entry = states.get(state)
            if entry:
                lines.append(f"{state}：")
                lines.extend("  " + line
                             for line in switch_result_lines(entry))
        return ReportSection(RESULTS, SECTION_TITLES[RESULTS], lines)
    if result:
        lines = switch_result_lines(result)
    else:
        legacy = storage.read_report(directory)
        lines = (legacy.strip().splitlines() if legacy else
                 ["尚未计算（完成整体测量后点击“拟合热导 G”）。"])
    return ReportSection(RESULTS, SECTION_TITLES[RESULTS], lines)


# ------------------------------------------------------------------ 对外入口
def from_session(directory, *, results_override=None, input_overrides=None,
                 raw_paths=None, header_note=None):
    """从会话文件生成三段式报告。

    results_override / input_overrides 主要给历史页“重新计算”使用：重算结果
    不覆盖 result.json，但本次输出的报告要显示重算后的数值。
    """
    directory = pathlib.Path(directory)
    meta = storage.read_meta(directory) or {}
    result = storage.read_result(directory) or {}
    mode = _infer_mode(directory, meta)
    if mode is None:
        raise ValueError(f"无法判断会话模式：{directory}")

    header = _header(directory, meta, mode)
    if header_note:
        header.append(header_note)

    if raw_paths is not None:
        selected_raw = [pathlib.Path(p) for p in raw_paths]
    else:
        selected_raw = None

    # 重算时允许改变参数，但监测数据仍然来自会话里的 raw 文件。
    if mode == storage.MODE_SAMPLE:
        monitor = _monitor_section(directory, mode, result, meta, selected_raw)
        inputs = _sample_input_section(directory, meta, result)
        if input_overrides:
            inputs = _with_input_overrides(inputs, mode, input_overrides)
        results = _sample_results_section(directory, result)
    else:
        monitor = _monitor_section(directory, mode, result, meta, selected_raw)
        inputs = _switch_input_section(directory, meta, result)
        if input_overrides:
            inputs = _with_input_overrides(inputs, mode, input_overrides)
        results = _switch_results_section(directory, result)

    if results_override is not None:
        if isinstance(results_override, str):
            lines = results_override.strip().splitlines()
        else:
            lines = [str(line) for line in results_override]
        if mode == storage.MODE_SAMPLE:
            lines = _filter_sample_report(lines)
        results = ReportSection(RESULTS, SECTION_TITLES[RESULTS], lines)

    return ReportDocument(header=header, sections=[monitor, inputs, results])


def _with_input_overrides(section, mode, overrides):
    """把重新计算用的参数覆盖到“须填写参数”中；仅改对应行。"""
    lines = []
    for line in section.lines:
        if mode == storage.MODE_SAMPLE:
            if line.startswith("L = ") and "L_mm" in overrides:
                dL = overrides.get("dL_mm")
                dL_text = f"{float(dL):.2f}" if dL is not None else "—"
                line = f"L = {float(overrides['L_mm']):.2f} mm；dL = {dL_text} mm"
            elif line.startswith("ρ = ") and "rho" in overrides and "cp" in overrides:
                line = (f"ρ = {float(overrides['rho']):g} kg/m³；"
                        f"cp = {float(overrides['cp']):g} J/(kg·K)")
        elif mode == storage.MODE_SWITCH:
            if line.startswith("C_ref = ") and "C_ref" in overrides:
                c_override = overrides.get("C_ref")
                try:
                    known = float(c_override) > 0
                except (TypeError, ValueError):
                    known = False
                if not known:
                    line = "C_ref = 未知（保留为符号 C_ref，不参与拟合）"
                else:
                    sigma = overrides.get("sigma_C_ref")
                    sigma_text = (f"{float(sigma):.3f}"
                                  if sigma is not None else "—")
                    origin = overrides.get("C_origin") or "—"
                    line = (f"C_ref = {float(c_override):.3f} ± {sigma_text}"
                            f" J/K；来源：{origin}")
            elif line.startswith("C = ") and "C" in overrides:
                sigma = overrides.get("sigma_C")
                sigma_text = f"{float(sigma):.3f}" if sigma is not None else "—"
                origin = overrides.get("C_origin") or "—"
                line = (f"C = {float(overrides['C']):.3f} ± {sigma_text} J/K；"
                        f"来源：{origin}")
        lines.append(line)
    return ReportSection(section.key, section.title, lines)
