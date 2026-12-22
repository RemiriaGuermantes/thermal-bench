"""实验记录：每次测量一个会话目录，原始数据与结果分文件保存。

目录结构：
    experiments/20261214_180500_sample_铜OFHC/
        meta.json      测量对象、模式、设备参数、采样参数、TEC 参数、时间戳
        raw.csv        完整原始时间序列（唯一数据源）
        result.json    计算结果（派生量）
        report.txt     人读报告

原始数据永远先于结果落盘；result.json 缺失时可用 raw.csv 重新计算。
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import pathlib
import re
import shutil

import numpy as np

from core import i18n
from core.runtime import app_root

MODE_SAMPLE = "sample"      # 模式 A：单一样品
MODE_SWITCH = "switch"      # 模式 B：整体测量
MODE_TEC = "tec"            # 历史电源控制记录

MODE_NAMES = {
    MODE_SAMPLE: i18n.t("单一样品"),
    MODE_SWITCH: i18n.t("整体测量"),
    MODE_TEC: i18n.t("电源控制"),
}


# 实测与模拟分开两个目录，绝不混放
MEASURED_DIR = "experiments"      # 真实采集
SIMULATED_DIR = "simulations"     # SIM 模拟数据


def experiments_root(base=None, simulated=False):
    """实测 -> experiments/，模拟 -> simulations/。"""
    root = pathlib.Path(base) if base else app_root()
    directory = root / (SIMULATED_DIR if simulated else MEASURED_DIR)
    directory.mkdir(exist_ok=True)
    return directory


def _slug(text, limit=24):
    cleaned = re.sub(r"[^\w\u4e00-\u9fff-]+", "", str(text or "")).strip("-_")
    return (cleaned or "run")[:limit]


def unique_path(directory, stem, suffix=".csv"):
    """返回一个当前不存在的文件名；已有同名文件时追加 _2、_3…"""
    directory = pathlib.Path(directory)
    path = directory / f"{stem}{suffix}"
    index = 2
    while path.exists():
        path = directory / f"{stem}_{index}{suffix}"
        index += 1
    return path


def new_session(mode, label, base=None, simulated=False):
    """建立一次实验的目录，返回 (目录路径, 原始数据文件路径)。"""
    root = experiments_root(base, simulated=simulated)
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    name = f"{stamp}_{mode}_{_slug(label)}"
    directory = root / name
    suffix = 1
    while directory.exists():
        suffix += 1
        directory = root / f"{name}_{suffix}"
    directory.mkdir(parents=True)
    return directory, directory / "raw.csv"


def write_meta(directory, meta):
    meta = dict(meta)
    meta.setdefault("created",
                    _dt.datetime.now().astimezone().isoformat(timespec="seconds"))
    meta.setdefault("mode_name", MODE_NAMES.get(meta.get("mode"), meta.get("mode")))
    path = pathlib.Path(directory) / "meta.json"
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(meta, handle, ensure_ascii=False, indent=2)
    return path


def read_meta(directory):
    path = pathlib.Path(directory) / "meta.json"
    if not path.is_file():
        return None
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def write_result(directory, result):
    path = pathlib.Path(directory) / "result.json"
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2, default=_json_default)
    return path


def read_result(directory):
    path = pathlib.Path(directory) / "result.json"
    if not path.is_file():
        return None
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def write_report(directory, text):
    path = pathlib.Path(directory) / "report.txt"
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return path


def read_report(directory):
    path = pathlib.Path(directory) / "report.txt"
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def _json_default(value):
    if isinstance(value, (np.floating, np.integer)):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, (pathlib.Path, os.PathLike)):
        return str(value)
    return str(value)


# ------------------------------------------------------------------ 读原始数据
def read_raw(path):
    """读 raw.csv（允许 # 开头的注释行），返回 (t, hot, cold, amb)。"""
    rows = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#") or line[0].isalpha():
                continue
            parts = line.split(",")
            if len(parts) < 4:
                continue
            try:
                t = float(parts[0])
                hot = float(parts[1])
                cold = float(parts[2])
            except ValueError:
                continue
            if not (np.isfinite(t) and np.isfinite(hot) and np.isfinite(cold)):
                continue
            ambient_text = parts[3].strip()
            if ambient_text:
                try:
                    ambient = float(ambient_text)
                except ValueError:
                    continue
            else:
                ambient = float("nan")
            rows.append([t, hot, cold, ambient])
    if not rows:
        raise ValueError(f"{path} 里没有可用数据")
    data = np.asarray(rows, dtype=float)
    return data[:, 0], data[:, 1], data[:, 2], data[:, 3]


# ------------------------------------------------------------------ 历史列表
def delete_session(directory, base=None):
    """删除一个会话目录（只能是 experiments/ 或 simulations/ 的直接子目录）。"""
    path = pathlib.Path(directory).resolve()
    for simulated in (False, True):
        root = experiments_root(base, simulated=simulated).resolve()
        if path.parent == root:
            if not path.is_dir():
                raise FileNotFoundError(str(path))
            shutil.rmtree(path)
            return path
    raise ValueError("只能删除 experiments/ 或 simulations/ 下的会话目录")


def list_sessions(base=None, limit=200, simulated=None):
    """按时间倒序列出会话。simulated=None 表示两组都列。

    返回项里的 "simulated" 标明来源；实测与模拟物理上分目录存放，
    这里只是把它们合并成一个列表给界面展示，不会在磁盘上混在一起。
    """
    items = []
    groups = [False, True] if simulated is None else [bool(simulated)]
    for flag in groups:
        root = experiments_root(base, simulated=flag)
        for directory in sorted(root.iterdir(), reverse=True):
            if not directory.is_dir():
                continue
            meta = read_meta(directory) or {}
            mode = meta.get("mode", "?")
            raw_files = sorted(directory.glob("*.csv"))
            result = read_result(directory)
            items.append({
                "path": str(directory),
                "name": directory.name,
                "mode": mode,
                "mode_name": MODE_NAMES.get(mode, meta.get("mode_name", "?")),
                "label": meta.get("label", ""),
                "created": meta.get("created", ""),
                "has_raw": bool(raw_files),
                "has_result": result is not None,
                "raw_bytes": sum(f.stat().st_size for f in raw_files),
                "raw_files": [f.name for f in raw_files],
                "simulated": flag,
                "source": meta.get("source", ""),
            })
    items.sort(key=lambda item: item["created"], reverse=True)
    return items[:limit]
