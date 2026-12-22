"""从已保存的会话重新计算。

原始数据（raw_*.csv）是唯一数据源：这里只读它和 meta.json，
用当前程序/当前参数重新做反演，结果写到单独的 recalc 文件，
不覆盖原来的 result.json / report.txt。
"""
from __future__ import annotations

import math
import pathlib
import re

import numpy as np

import thermal_inversion as ti
from core import conductance, storage, switch_test


# raw_T<float>s.csv（旧）、raw_T<float>s_<日期>_<时间>.csv（新），
# 以及重名时 storage.unique_path 加上的 _2/_3 后缀。
_PERIOD_RE = re.compile(
    r"^raw_T(?P<period>[\d.]+)s"
    r"(?:_(?P<date>\d{8})_(?P<time>\d{6}))?"
    r"(?:_(?P<suffix>\d+))?\.csv$")

# raw_<状态>_<对象>_<日期>_<时间>[_n].csv（旧的整体测量格式）、
# raw_<状态>_<日期>_<时间>[_n].csv（按对象名称记录的新格式，文件名不再带对象编号）、
# raw_<状态>.csv（更早）。
_SWITCH_OBJECT_RE = re.compile(
    r"^raw_(?P<state>[A-Za-z]+)_(?P<object>\d+)"
    r"_(?P<date>\d{8})_(?P<time>\d{6})(?:_\d+)?$")
_SWITCH_DATETIME_RE = re.compile(
    r"^raw_(?P<state>[A-Za-z]+)_(?P<date>\d{8})_(?P<time>\d{6})(?:_\d+)?$")
_SWITCH_LEGACY_RE = re.compile(
    r"^raw_(?P<state>[A-Za-z]+)(?:_(?P<object>\d+)(?:_\d+)?)?$")


def _period_from_name(name):
    match = _PERIOD_RE.match(pathlib.Path(str(name)).name)
    return float(match.group("period")) if match else None


def _sample_file_key(path, match):
    """同一周期内判断哪份最晚：先看文件名时间戳/后缀，再看 mtime。"""
    date = match.group("date") or ""
    time_text = match.group("time") or ""
    suffix = int(match.group("suffix") or 1)
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        mtime = 0
    return (date, time_text, suffix, mtime)


def _sample_latest_files(directory):
    """按周期分组，仅保留该周期最新的一份 raw 文件。"""
    directory = pathlib.Path(directory)
    grouped = {}
    duplicates = []
    for path in sorted(directory.glob("raw_T*.csv")):
        match = _PERIOD_RE.match(path.name)
        if not match:
            continue
        period = float(match.group("period"))
        key = _sample_file_key(path, match)
        current = grouped.get(period)
        if current is None:
            grouped[period] = (key, path)
        elif key > current[0]:
            duplicates.append(current[1].name)
            grouped[period] = (key, path)
        else:
            duplicates.append(path.name)
    latest = [entry[1] for _period, entry in sorted(grouped.items())]
    return latest, duplicates


def _switch_from_name(name):
    """从整体测量 raw 文件名解析 (对象标识, 状态)。

    新格式不再把对象编号写进 raw 文件名，这里返回空对象标识，由会话
    meta 里的对象名称补上；旧文件名仍按原规则解析。
    """
    stem = pathlib.Path(str(name)).stem
    match = _SWITCH_OBJECT_RE.match(stem)
    if match:
        return match.group("object"), match.group("state")
    match = _SWITCH_DATETIME_RE.match(stem)
    if match:
        return "", match.group("state")
    match = _SWITCH_LEGACY_RE.match(stem)
    if not match:
        return None
    return match.group("object") or "", match.group("state")


def _skip_from_header(path):
    """从 raw 文件头的注释里读「丢弃=」。"""
    try:
        with open(path, encoding="utf-8") as handle:
            for _ in range(6):
                line = handle.readline()
                if not line:
                    break
                match = re.search(r"丢弃=(\d+)", line)
                if match:
                    return int(match.group(1))
    except OSError:
        pass
    return None


def ambient_metrics(t, ambient, period):
    """只用于显示/判读的环境漂移指标，不进入默认拟合算法。

    返回 (线性漂移 °C/周期, 全程范围 °C)。环境缺测时返回 nan。
    """
    t = np.asarray(t, dtype=float)
    ambient = np.asarray(ambient, dtype=float)
    finite = np.isfinite(ambient)
    if np.count_nonzero(finite) < 2:
        return float("nan"), float("nan")
    slope = float(np.polyfit(t[finite], ambient[finite], 1)[0])
    return slope * float(period), float(np.ptp(ambient[finite]))


def point_from_raw(raw_path, period, skip=5, ambient=False):
    """从一条 raw 重新提取一个频点，供“测完后选择环境漂移校正”使用。

    默认 ambient=False，行为与原始采集时的点统计一致；ambient=True 时把
    T_amb 作为附加回归项重新求基波比。它不改写 raw 或原始测点。
    返回的 drift 指标只用于显示/判读，不参与默认算法。
    """
    t, hot, cold, ambient_values = storage.read_raw(raw_path)
    t = np.asarray(t, dtype=float)
    hot = np.asarray(hot, dtype=float)
    cold = np.asarray(cold, dtype=float)
    ambient_values = np.asarray(ambient_values, dtype=float)
    keep = t >= t[0] + float(skip) * float(period)
    t, hot, cold, ambient_values = (
        t[keep], hot[keep], cold[keep], ambient_values[keep])
    if len(t) < 2:
        raise SystemExit("有效数据不足")
    ambient_arg = ambient_values if ambient else None
    ratio, s_log, s_phase = ti.point_stats(
        t, hot, cold, float(period), ambient=ambient_arg)
    drift_per_period, ambient_range = ambient_metrics(
        t, ambient_values, float(period))
    return {
        "ratio": ratio,
        "s_log": s_log,
        "s_phase": s_phase,
        "cycles": ti.cycle_count(t, float(period)),
        "hot_amplitude": ti.fundamental_amplitude(
            t, hot, 1.0 / float(period), ambient=ambient_arg),
        "cold_amplitude": ti.fundamental_amplitude(
            t, cold, 1.0 / float(period), ambient=ambient_arg),
        "ambient_drift_per_period": drift_per_period,
        "ambient_range": ambient_range,
        "raw": str(raw_path),
    }


def _collect_sample_points(directory, skip=None):
    """还原单一样品会话的测点；同周期重复文件只分析最新的一份。"""
    directory = pathlib.Path(directory)
    meta = storage.read_meta(directory) or {}
    points = []
    skipped = []
    latest_files, duplicates = _sample_latest_files(directory)
    for path in latest_files:
        period = _period_from_name(path.name)
        if period is None:
            continue
        try:
            t, hot, cold, _amb = storage.read_raw(path)
            skip_value = skip if skip is not None else meta.get("skip")
            if skip_value is None:
                header_skip = _skip_from_header(path)
                skip_value = header_skip if header_skip is not None else 5
            t, hot, cold = ti.trim(t, hot, cold, period, skip_value)
            ratio, s_log, s_phase = ti.point_stats(t, hot, cold, period)
            cycles = ti.cycle_count(t, period)
        except (Exception, SystemExit) as exc:
            # thermal_inversion 用 SystemExit 报"数据不足"；这里必须接住，
            # 否则在 Tk 回调里会直接结束 mainloop（界面闪退）。
            skipped.append((path.name, str(exc) or type(exc).__name__))
            continue
        points.append({
            "period": period, "ratio": ratio, "s_log": s_log, "s_phase": s_phase,
            "cycles": cycles, "raw": str(path),
            "hot_amplitude": ti.fundamental_amplitude(t, hot, 1 / period),
        })
    return points, meta, skipped, duplicates


def sample_points(directory, skip=None):
    """把一次「单一样品」会话的 raw_T*.csv 还原成测点列表；同周期取最新。"""
    points, meta, _skipped, _duplicates = _collect_sample_points(directory, skip)
    return points, meta


def _skipped_text(skipped):
    return "\n".join(f"  {name}：{reason}" for name, reason in skipped)


def _duplicate_text(names):
    return "\n".join(f"  {name}" for name in names)


def recompute_sample(directory, L_mm=None, dL_mm=None, rho=None, cp=None):
    """用保存的或指定的参数重新反演「单一样品」会话。返回报告与参数。"""
    points, meta, skipped, duplicates = _collect_sample_points(directory)
    if len(points) < 2:
        message = "该会话的原始数据里不足 2 个有效频点，无法联合拟合"
        if duplicates:
            message += f"；{len(duplicates)} 个同周期旧文件已忽略（只保留最新）"
        if skipped:
            message += f"；另有 {len(skipped)} 个文件无法分析：\n{_skipped_text(skipped)}"
        raise ValueError(message)
    L_mm = float(L_mm if L_mm is not None else meta.get("L_mm", 45.0))
    dL_mm = float(dL_mm if dL_mm is not None else meta.get("dL_mm", 0.5))
    rho = float(rho if rho is not None else meta.get("rho", 8960))
    cp = float(cp if cp is not None else meta.get("cp", 385))
    try:
        analysis, report = ti.analyse_points_details(
            points, rho, cp, free=None,
            start=dict(alpha=None, L=L_mm / 1000, tau=0.0, H=None),
            dL=dL_mm)
    except SystemExit as exc:
        raise ValueError(str(exc) or "数据不足，无法联合拟合") from None
    notes = []
    if duplicates:
        notes.append(
            f"同周期重复的 raw 文件只保留最新一份，已忽略 {len(duplicates)} 个旧文件：\n"
            f"{_duplicate_text(duplicates)}")
    if skipped:
        notes.append(f"已跳过 {len(skipped)} 个无法分析的原始文件：\n"
                     f"{_skipped_text(skipped)}")
    if notes:
        report = "\n\n".join(notes) + "\n\n" + report
    return {
        "report": report,
        "params": {"L_mm": L_mm, "dL_mm": dL_mm, "rho": rho, "cp": cp},
        "points": len(points),
        "skipped": [{"raw": name, "reason": reason} for name, reason in skipped],
        "duplicates": list(duplicates),
        "analysis": ti.methods_for_json(analysis),
    }


def _object_sort_key(object_id):
    if object_id.isdigit():
        return (0, int(object_id), "")
    return (1, 0, object_id)


def _group_sort_key(key):
    object_id, state = key
    return (*_object_sort_key(object_id), state)


def recompute_conductance(directory, c_ref=None, sigma_c_ref=None):
    """重新计算新版两端动态热导会话；保留多频点原始数据。"""
    points, meta, skipped, duplicates = _collect_sample_points(directory)
    if not points:
        raise ValueError("该会话的原始数据里没有有效频点")
    raw_ref = (c_ref if c_ref is not None
               else meta.get("C_ref", meta.get("C_J_per_K", 0.0)))
    try:
        c_value = float(raw_ref) if raw_ref is not None else 0.0
    except (TypeError, ValueError):
        c_value = 0.0
    unknown_c = not (math.isfinite(c_value) and c_value > 0)
    c_ref = None if unknown_c else c_value
    sigma = float(sigma_c_ref if sigma_c_ref is not None
                  else meta.get("sigma_C_ref", meta.get("sigma_C", 0.0)))
    if unknown_c:
        sigma = None
    try:
        analysis = conductance.analyse_points(
            points, 0.0 if unknown_c else c_ref, sigma)
    except Exception as exc:
        raise ValueError(str(exc)) from None
    notes = []
    if duplicates:
        notes.append(
            f"同周期重复的 raw 文件只保留最新一份，已忽略 {len(duplicates)} 个旧文件：\n"
            f"{_duplicate_text(duplicates)}")
    if skipped:
        notes.append(f"已跳过 {len(skipped)} 个无法分析的原始文件：\n"
                     f"{_skipped_text(skipped)}")
    report = analysis["report"]
    if notes:
        report = "\n\n".join(notes) + "\n\n" + report
    return {
        "report": report,
        "params": {"C_ref": c_ref, "sigma_C_ref": sigma,
                   "C_ref_unknown": bool(unknown_c)},
        "analysis": analysis,
        "points": len(points),
        "skipped": [{"raw": name, "reason": reason} for name, reason in skipped],
        "duplicates": list(duplicates),
    }


def recompute_switch(directory, capacity=None, capacity_sigma=None):
    """重新计算旧版「整体测量」会话里的单状态 G/K（仅兼容旧数据）。

    新版两端动态热导由 recompute_conductance 处理；这里不再计算开关比。
    """
    directory = pathlib.Path(directory)
    meta = storage.read_meta(directory) or {}
    object_fallback = str(
        meta.get("object") or meta.get("object_name") or "").strip()
    capacity = float(capacity if capacity is not None
                     else meta.get("C_J_per_K", 8.0))
    capacity_sigma = float(capacity_sigma if capacity_sigma is not None
                           else meta.get("sigma_C", 0.0))
    results = []
    latest = {}
    for path in sorted(directory.glob("raw_*.csv")):
        info = _switch_from_name(path.name)
        if info is None:
            continue
        object_id, state = info
        if not object_id and object_fallback:
            object_id = object_fallback
        # 同一对象同一状态有多份时，文件名里时间更晚的覆盖前一个。
        latest[(object_id, state)] = path
    for (object_id, state), path in sorted(latest.items(),
                                           key=lambda item: _group_sort_key(item[0])):
        t, hot, cold, amb = storage.read_raw(path)
        try:
            result = switch_test.fit_conductance(
                t, hot, cold, amb, capacity=capacity,
                capacity_sigma=capacity_sigma, label=state)
        except Exception as exc:
            results.append({"object": object_id, "state": state,
                            "raw": path.name, "error": str(exc)})
            continue
        warnings = list(result.warnings)
        if meta.get("C_origin") == "未标定":
            warnings.insert(0, "有效热容 C 未标定（来源=未标定）："
                               "G 会根据 C 成比例偏移，结果不宜直接作为测量值")
        results.append({
            "object": object_id, "state": state, "raw": path.name,
            "G0": result.conductance, "G": result.conductance,
            "sigma_G": result.sigma_g_combined,
            "sigma_G_fit": result.sigma_g_fit,
            "sigma_G_capacity": result.sigma_g_capacity,
            "sigma_G_combined": result.sigma_g_combined,
            "sigma_G_expanded": result.sigma_g_expanded,
            "K0": result.leak, "leak": result.leak,
            "sigma_K": result.sigma_k_combined,
            "sigma_K_fit": result.sigma_k_fit,
            "sigma_K_capacity": result.sigma_k_capacity,
            "sigma_K_combined": result.sigma_k_combined,
            "sigma_K_expanded": result.sigma_k_expanded,
            "residual_dw": result.residual_dw,
            "missing_ambient": result.missing_ambient,
            "capacity_origin": meta.get("C_origin", ""),
            "r2": result.r2, "condition": result.condition,
            "warnings": warnings,
        })

    return {"results": results,
            "params": {"C": capacity, "sigma_C": capacity_sigma}}
