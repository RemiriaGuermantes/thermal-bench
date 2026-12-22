"""标定链数据与比对工具。

这里的数据独立于测量会话：每个已知 α 的标定样品一条记录，记录其
已知值、来源、可选 WF / LFA 参考数据，以及把历史会话拿到本页处理后
得到的系统偏差与比对结果。普通测量结果不会自动套用本链。
"""
from __future__ import annotations

import datetime as _dt
import json
import math
import pathlib
import uuid

from core.runtime import app_root

ROOT = app_root()
STORE_FILE = ROOT / "calibration_chain.json"
DEFAULT_LORENZ = 2.44e-8

_METHOD_KEYS = ("combined", "phase", "amplitude")


def _now():
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _text(value, label, *, required=False, limit=200):
    text = str(value or "").strip()
    if required and not text:
        raise ValueError(f"{label}不能为空")
    if len(text) > limit:
        raise ValueError(f"{label}过长（最多 {limit} 字符）")
    return text


def _number(value, label, *, required=False, positive=False,
            nonnegative=False, default=None):
    text = str(value if value is not None else "").strip()
    if not text:
        if required:
            raise ValueError(f"{label}不能为空")
        return default
    try:
        number = float(text)
    except (TypeError, ValueError):
        raise ValueError(f"{label}必须是数字")
    if not math.isfinite(number):
        raise ValueError(f"{label}必须是有限数字")
    if positive and number <= 0:
        raise ValueError(f"{label}必须大于 0")
    if nonnegative and number < 0:
        raise ValueError(f"{label}不能小于 0")
    return number


def wf_conductivity(sigma, temperature, lorenz=DEFAULT_LORENZ):
    """Wiedemann–Franz 估算：k_WF = L0 · σ · T。"""
    return float(lorenz) * float(sigma) * float(temperature)


def validate_record(data):
    """校验并整理一条标定样品记录。"""
    name = _text(data.get("name"), "标定样品名称", required=True, limit=80)
    material = _text(data.get("material"), "材料", limit=80)
    known_alpha = _number(data.get("known_alpha"), "已知 α",
                          required=True, positive=True)
    known_alpha_sigma = _number(
        data.get("known_alpha_sigma"), "已知 α 不确定度",
        nonnegative=True, default=0.0)
    source = _text(data.get("source"), "已知 α 来源", limit=160)
    date = _text(data.get("date"), "日期", limit=40)
    notes = _text(data.get("notes"), "备注", limit=800)

    wf_sigma = _number(data.get("wf_sigma"), "WF 电导率 σ", positive=True)
    wf_temperature = _number(
        data.get("wf_temperature"), "WF 温度 T", positive=True)
    if (wf_sigma is None) != (wf_temperature is None):
        raise ValueError("WF 交叉估算需要同时填写电导率 σ 和温度 T")
    wf_lorenz = _number(data.get("wf_lorenz"), "Lorenz 常数",
                        positive=True, default=DEFAULT_LORENZ)
    wf_k = (wf_conductivity(wf_sigma, wf_temperature, wf_lorenz)
            if wf_sigma is not None else None)

    lfa_alpha = _number(data.get("lfa_alpha"), "LFA α", positive=True)
    lfa_sigma = _number(data.get("lfa_alpha_sigma"), "LFA α 不确定度",
                        nonnegative=True, default=0.0)
    lfa_source = _text(data.get("lfa_source"), "LFA 来源", limit=160)
    lfa_date = _text(data.get("lfa_date"), "LFA 日期", limit=40)

    return {
        "name": name, "material": material,
        "known_alpha": known_alpha,
        "known_alpha_sigma": known_alpha_sigma,
        "source": source, "date": date, "notes": notes,
        "wf_sigma": wf_sigma, "wf_temperature": wf_temperature,
        "wf_lorenz": wf_lorenz, "wf_k": wf_k,
        "lfa_alpha": lfa_alpha, "lfa_alpha_sigma": lfa_sigma,
        "lfa_source": lfa_source, "lfa_date": lfa_date,
    }


def _with_meta(clean, *, record_id=None, existing=None):
    record = dict(clean)
    now = _now()
    if existing:
        record["id"] = existing.get("id") or record_id or uuid.uuid4().hex
        record["links"] = list(existing.get("links") or [])
        record["created"] = existing.get("created") or now
    else:
        record["id"] = record_id or uuid.uuid4().hex
        record["links"] = []
        record["created"] = now
    record["updated"] = now
    return record


def load_records(path=None):
    path = pathlib.Path(path) if path else STORE_FILE
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if isinstance(raw, dict):
        raw = raw.get("records", [])
    if not isinstance(raw, list):
        return []
    records = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            clean = validate_record(item)
        except ValueError:
            continue
        records.append(_with_meta(
            clean,
            record_id=item.get("id") if isinstance(item.get("id"), str) else None,
            existing=item))
    return records


def _save(records, path=None):
    path = pathlib.Path(path) if path else STORE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps({"records": records}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    temporary.replace(path)


def save_records(records, path=None):
    _save([_with_meta(validate_record(record), existing=record)
           for record in records], path=path)


def add_record(data, path=None):
    clean = validate_record(data)
    record = _with_meta(clean)
    records = load_records(path)
    records.append(record)
    _save(records, path)
    return record


def update_record(record_id, data, path=None):
    records = load_records(path)
    for index, existing in enumerate(records):
        if existing.get("id") != record_id:
            continue
        record = _with_meta(validate_record(data), existing=existing)
        records[index] = record
        _save(records, path)
        return record
    raise ValueError("找不到这条标定记录")


def delete_record(record_id, path=None):
    records = load_records(path)
    kept = [record for record in records if record.get("id") != record_id]
    if len(kept) == len(records):
        raise ValueError("找不到这条标定记录")
    _save(kept, path)


def _method(analysis, key):
    value = (analysis or {}).get(key) or {}
    return {
        "alpha": value.get("alpha"),
        "sigma_alpha": value.get("sigma_alpha"),
        "s_alpha": value.get("s_alpha"),
        "k": value.get("k"),
        "sigma_k": value.get("sigma_k"),
        "s_k": value.get("s_k"),
    }


def _safe_ratio(value, reference):
    try:
        value, reference = float(value), float(reference)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or not math.isfinite(reference) or reference == 0:
        return None
    return value / reference - 1.0


def compare_analysis(record, analysis, session_path, meta=None, now=None):
    """把一次历史测量与分析结果同标定记录比对，返回可入库的 link。"""
    if not analysis:
        raise ValueError("历史会话没有可用的分析结果")
    known = float(record["known_alpha"])
    methods = {key: _method(analysis, key) for key in _METHOD_KEYS}
    bias = {
        key: _safe_ratio(methods[key]["alpha"], known)
        for key in _METHOD_KEYS
    }
    link = {
        "session_path": str(pathlib.Path(session_path)),
        "session_name": pathlib.Path(session_path).name,
        "session_label": (meta or {}).get("sample") or (meta or {}).get("label") or "",
        "source": "模拟" if (meta or {}).get("simulated") else "实测",
        "processed_at": now or _now(),
        "known_alpha": known,
        "known_alpha_sigma": record.get("known_alpha_sigma", 0.0),
        "standard": {
            "name": record.get("name", ""),
            "material": record.get("material", ""),
            "known_alpha": known,
            "known_alpha_sigma": record.get("known_alpha_sigma", 0.0),
            "source": record.get("source", ""),
            "date": record.get("date", ""),
            "notes": record.get("notes", ""),
        },
        "methods": methods,
        "bias": bias,
        "primary_method": "phase",
        "warnings": list(analysis.get("warnings") or []),
        "failures": list(analysis.get("failures") or []),
        "passed": bool(analysis.get("passed")),
        "crosscheck_final": analysis.get("crosscheck_final"),
        "crosscheck_final_warning": analysis.get("crosscheck_final_warning"),
        "temperature_limit": analysis.get("temperature_limit"),
        "reference": analysis.get("reference"),
    }
    wf_k = record.get("wf_k")
    if wf_k is not None:
        link["wf"] = {
            "k": wf_k,
            "sigma": record.get("wf_sigma"),
            "temperature": record.get("wf_temperature"),
            "lorenz": record.get("wf_lorenz"),
            "diff": {key: _safe_ratio(methods[key]["k"], wf_k)
                     for key in _METHOD_KEYS},
        }
    if record.get("lfa_alpha") is not None:
        link["lfa"] = {
            "alpha": record.get("lfa_alpha"),
            "sigma": record.get("lfa_alpha_sigma", 0.0),
            "source": record.get("lfa_source", ""),
            "date": record.get("lfa_date", ""),
            "diff": {key: _safe_ratio(methods[key]["alpha"],
                                      record.get("lfa_alpha"))
                     for key in _METHOD_KEYS},
        }
    return link


def add_link(record_id, link, path=None):
    records = load_records(path)
    for index, record in enumerate(records):
        if record.get("id") != record_id:
            continue
        links = [item for item in record.get("links", [])
                 if item.get("session_path") != link.get("session_path")]
        links.append(link)
        record["links"] = links
        record["updated"] = _now()
        records[index] = record
        _save(records, path)
        return record
    raise ValueError("找不到这条标定记录")


def latest_link(record):
    links = (record or {}).get("links") or []
    return links[-1] if links else None


def comparison_sections(record, link):
    """返回三段文本，供标定链页面显示。"""
    if not link:
        return []
    standard = link.get("standard") or {}
    name = standard.get("name") or record.get("name") or "—"
    material = standard.get("material") or record.get("material") or "—"
    known_alpha = standard.get("known_alpha", link.get("known_alpha"))
    known_alpha_sigma = standard.get(
        "known_alpha_sigma", link.get("known_alpha_sigma", 0.0))
    source = standard.get("source") or record.get("source") or "—"
    date = standard.get("date") or record.get("date") or "—"
    sample = [
        f"名称：{name}",
        f"材料：{material}",
        "已知 α = " + _fmt_sci(known_alpha)
        + f" ± {_fmt_sci(known_alpha_sigma, 0)} m²/s",
        f"来源：{source}；日期：{date}",
    ]
    wf = link.get("wf")
    if wf:
        sample.append(
            f"WF 交叉估算：k = {wf['k']:.2f} W/(m·K)"
            f"（σ={wf.get('sigma'):g} S/m，T={wf.get('temperature'):g} K，"
            f"L0={wf.get('lorenz'):g} WΩ/K²）")
    else:
        sample.append("WF 交叉估算：未填写电导率/温度")
    lfa = link.get("lfa")
    if lfa:
        sample.append(
            f"LFA 参考：α = {lfa['alpha']:.4e} ± "
            f"{lfa.get('sigma', 0):.4e} m²/s"
            f"；{lfa.get('source') or '—'}；{lfa.get('date') or '—'}")
    else:
        sample.append("LFA 参考：未填写")
    if standard.get("notes") or record.get("notes"):
        sample.append("备注：" + (standard.get("notes") or record.get("notes")))

    methods = link.get("methods") or {}
    session = [
        f"会话：{link.get('session_name', '—')}",
        f"对象：{link.get('session_label') or '—'}；{link.get('source', '—')}；"
        f"处理时间：{link.get('processed_at', '—')}",
        "系统偏差以相位法为主（相位法/幅值法/综合都列出，供比较）：",
    ]
    for key, name in (("phase", "相位法"), ("amplitude", "幅值法"),
                      ("combined", "综合（原结果）")):
        item = methods.get(key) or {}
        session.append(
            f"  {name}：α = {_fmt_sci(item.get('alpha'))} m²/s；"
            f"k = {_fmt_num(item.get('k'), 2)} W/(m·K)")

    comparison = []
    bias = link.get("bias") or {}
    for key, name in (("phase", "相位法"), ("amplitude", "幅值法"),
                      ("combined", "综合")):
        value = bias.get(key)
        comparison.append(
            f"系统偏差（{name}，相对已知 α）："
            + ("无法计算" if value is None else f"{value*100:+.2f}%"))
    if link.get("wf"):
        wf = link["wf"]
        comparison.append(f"WF 交叉估算 k = {wf['k']:.2f} W/(m·K)：")
        for key, name in (("phase", "相位法"), ("amplitude", "幅值法"),
                          ("combined", "综合")):
            diff = (wf.get("diff") or {}).get(key)
            comparison.append(
                f"  {name}实测相对 WF："
                + ("无法计算" if diff is None else f"{diff*100:+.2f}%"))
    if link.get("lfa"):
        lfa = link["lfa"]
        comparison.append(
            f"LFA 参考 α = {lfa['alpha']:.4e} m²/s"
            f"（{lfa.get('source') or '—'}）：")
        for key, name in (("phase", "相位法"), ("amplitude", "幅值法"),
                          ("combined", "综合")):
            diff = (lfa.get("diff") or {}).get(key)
            comparison.append(
                f"  {name}实测相对 LFA："
                + ("无法计算" if diff is None else f"{diff*100:+.2f}%"))
    reference = link.get("reference") or {}
    if reference:
        comparison.append(
            "参考扩展不确定度：α = "
            f"{_fmt_sci(reference.get('alpha'))} ± "
            f"{_fmt_num(reference.get('s_alpha'), 4, percent=True)}"
            "（未自动套用标定系统偏差；供参考）")
    if link.get("warnings"):
        comparison.append("警告：" + "；".join(link["warnings"]))
    if link.get("failures"):
        comparison.append("判废：" + "；".join(link["failures"]))
    elif link.get("passed"):
        comparison.append("判定：通过")
    comparison.append("说明：这是标定链页面的处理结果；普通测量结果未被改动，"
                      "测量会话的 result.json / report.txt 未重写。")
    return [
        ("monitor", "一、标定样品", sample),
        ("inputs", "二、历史测量", session),
        ("results", "三、比对与交叉估算", comparison),
    ]


def _fmt_sci(value, decimals=4):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return "—"
    if not math.isfinite(value):
        return "—"
    return f"{value:.{decimals}e}"


def _fmt_num(value, decimals=2, percent=False):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return "—"
    if not math.isfinite(value):
        return "—"
    if percent:
        return f"{value*100:.{decimals}f}%"
    return f"{value:.{decimals}f}"
