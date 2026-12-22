"""样品预设：内置材料，以及保存在 sample_presets.json 里的自定义材料。

自定义预设和实验数据分开存放：它属于软件配置，不属于某一次测量。
"""
from __future__ import annotations

import json
import pathlib
import re

from core import i18n
from core.runtime import app_root

ROOT = app_root()
CUSTOM_FILE = ROOT / "sample_presets.json"

NEW_PRESET = i18n.t("新建材料…")
DEFAULT_PRESET = i18n.t("铜 OFHC")

_BUILTIN = {
    "铜 OFHC": dict(rho=8960, cp=385, dL=0.10, periods="20, 30, 45, 60",
                    alpha=1.15e-4),
    "铝 6061": dict(rho=2700, cp=896, dL=0.10, periods="30, 45, 60, 90",
                    alpha=6.90e-5),
    "不锈钢 304": dict(rho=7930, cp=500, dL=0.10, periods="300, 450, 600, 800",
                       alpha=4.10e-6),
}
BUILTIN = {i18n.t(name): values for name, values in _BUILTIN.items()}

_DEFAULT_ALPHA = 1.15e-4


def parse_periods(text):
    """把 "20, 30, 45" 解析成正的周期列表；格式不对返回 None。"""
    if isinstance(text, (list, tuple)):
        parts = [str(part) for part in text]
    else:
        parts = re.split(r"[,，;；\s]+", str(text or "").strip())
    values = []
    for part in parts:
        if not part:
            continue
        try:
            value = float(part)
        except ValueError:
            return None
        if value <= 0:
            return None
        values.append(value)
    if not values:
        return None
    return sorted(set(values))


def _clean_values(values):
    if not isinstance(values, dict):
        raise ValueError("预设参数格式不对")
    try:
        rho = float(values["rho"])
        cp = float(values["cp"])
        dL = float(values["dL"])
        alpha = float(values.get("alpha", _DEFAULT_ALPHA))
    except (KeyError, TypeError, ValueError):
        raise ValueError("ρ、cp、dL、α 都必须是数字")
    if not 100 <= rho <= 30000:
        raise ValueError("密度 ρ 应在 100–30000 kg/m³ 之间")
    if not 10 <= cp <= 5000:
        raise ValueError("比热 cp 应在 10–5000 J/(kg·K) 之间")
    if not 0 <= dL <= 10:
        raise ValueError("dL 应在 0–10 mm 之间")
    periods = parse_periods(values.get("periods"))
    if periods is None:
        raise ValueError("建议周期格式应为 20, 30, 45")
    if len(periods) < 2:
        raise ValueError("建议周期至少填 2 个（例如 20, 30, 45）")
    if any(not 2 <= period <= 1000 for period in periods):
        raise ValueError("建议周期应在 2–1000 s 之间")
    if not 0 < alpha <= 1:
        raise ValueError("模拟用 α 应大于 0 且不超过 1 m²/s")
    return {
        "rho": rho, "cp": cp, "dL": dL,
        "periods": ", ".join(f"{period:g}" for period in periods),
        "alpha": alpha,
    }


def _clean_name(name):
    name = str(name or "").strip()
    if not name:
        raise ValueError("材料名称不能为空")
    if len(name) > 40:
        raise ValueError("材料名称最多 40 个字符")
    if name == NEW_PRESET:
        raise ValueError("材料名称不能是「新建材料…」")
    if name in BUILTIN:
        raise ValueError("不能和内置材料重名，请换一个名称")
    return name


def validate(name, values):
    """校验并清理一条预设，返回 (名称, 参数)；不合法时抛 ValueError。"""
    return _clean_name(name), _clean_values(values)


def custom_path():
    return CUSTOM_FILE


def load_custom(path=None):
    """读取用户自定义预设。文件不存在或损坏时返回空字典，不影响启动。"""
    path = pathlib.Path(path) if path else CUSTOM_FILE
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    presets = {}
    for name, values in raw.items():
        try:
            presets[_clean_name(name)] = _clean_values(values)
        except ValueError:
            continue
    return presets


def all_presets(path=None):
    """内置预设在前，自定义预设在后。"""
    presets = {name: dict(values) for name, values in BUILTIN.items()}
    presets.update(load_custom(path))
    return presets


def save_custom(name, values, path=None):
    """保存一条自定义预设；同名自定义预设会被覆盖。"""
    name, clean = validate(name, values)
    path = pathlib.Path(path) if path else CUSTOM_FILE
    presets = load_custom(path)
    presets[name] = clean
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(presets, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)
    return clean
