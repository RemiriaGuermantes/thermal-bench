"""模式 B：两端动态热导（参考热容法）。

物理结构：

    加热端（与模式 A 相同的周期热源）
        ↓  G（含接触热阻的总热导）
    冷端铜参考块（已知 C_ref）  → 环境漏热 K

与模式 A 不同，这里不计算材料热导率，而是报告整个两端热路的有效热导
G（W/K）。模式 A 的多频点、基波复振幅比和传感器时间常数处理方式继续沿用，
冷端铜参考块的热容 C_ref 提供绝对热标尺；C_ref 留空/填 0 时按未知处理，
保留 C_ref 符号，只输出 G/C_ref 与 K/C_ref 的倍率。

每次分析同时给出 K=0（绝热近似，固定）与 K 拟合两套结果。数据不足或
参数不可辨识时，结果里用文字说明“无法拟合”，不会伪造数值。
"""
from __future__ import annotations

import math

import numpy as np

MODEL_VERSION = "conductance_v2"

LEAK_ZERO = "k0"
LEAK_FIT = "kfit"
LEAK_LABELS = {
    LEAK_ZERO: "K=0（绝热近似）",
    LEAK_FIT: "K 拟合",
}

# 参数归一化尺度：对数参数在无量纲空间迭代；tau 有符号。
SCALES = {
    "G": 1.0,    # W/K
    "K": 0.1,    # W/K
    "tau": 0.1,  # s，传感器相对时间常数差
}
LOG_PARAMS = {"G", "K"}
# 允许 K 收敛到零边界（K=0 是同一物理模型的极限）；G 不允许。
BOUNDARY_ALLOWED = {"K"}

MIN_POINTS = 2
FAIL_CONDITION = 1e8
CHI2_WARN = 4.0


def model_transfer(period, values, c_ref):
    """正向复传函 T_c/T_h（已含传感器相对滞后）。"""
    omega = 2.0 * math.pi / float(period)
    g = float(values["G"])
    k = float(values.get("K", 0.0))
    tau = float(values.get("tau", 0.0))
    return (g / (g + k + 1j * omega * c_ref)
            / (1.0 + 1j * omega * tau))


def _decode(up, free, base):
    values = dict(base)
    for name, u in zip(free, up):
        if name in LOG_PARAMS:
            values[name] = SCALES[name] * math.exp(
                max(-60.0, min(60.0, float(u))))
        else:
            values[name] = SCALES[name] * float(u)
    for name in LOG_PARAMS:
        if name in values:
            values[name] = max(SCALES[name] * 1e-12, float(values[name]))
    return values


def _encode(values, free):
    up = []
    for name in free:
        value = float(values.get(name, SCALES[name]))
        if name in LOG_PARAMS:
            up.append(math.log(max(value, SCALES[name] * 1e-12)
                               / SCALES[name]))
        else:
            up.append(value / SCALES[name])
    return np.asarray(up, dtype=float)


def _residual(up, free, base, points, c_ref):
    values = _decode(up, free, base)
    out = []
    for point in points:
        try:
            transfer = model_transfer(point["period"], values, c_ref)
        except (OverflowError, FloatingPointError, ZeroDivisionError, ValueError):
            transfer = 0.0j
        if (not np.isfinite(transfer)) or transfer == 0:
            return np.full(2 * len(points), 1e6)
        observed = point["ratio"]
        out.append((math.log(abs(transfer)) - math.log(abs(observed)))
                   / point["s_log"])
        out.append(float(np.angle(transfer / observed)) / point["s_phase"])
    return np.asarray(out, dtype=float)


def _jacobian(function, up, f0, step=1e-6):
    jac = np.empty((f0.size, up.size))
    for i in range(up.size):
        delta = np.zeros_like(up)
        delta[i] = step * max(1.0, abs(up[i]))
        jac[:, i] = (function(up + delta) - f0) / delta[i]
    return jac


def _levenberg(function, up0, max_iter=500, tol=1e-13):
    up = np.array(up0, dtype=float)
    residual = function(up)
    cost = float(residual @ residual)
    if not np.isfinite(cost):
        return up, residual, float("inf")
    damping = 1e-3
    for _ in range(max_iter):
        jac = _jacobian(function, up, residual)
        normal = jac.T @ jac
        gradient = jac.T @ residual
        for _ in range(40):
            try:
                step = np.linalg.solve(
                    normal + damping * np.diag(np.diag(normal) + 1e-12),
                    -gradient)
            except np.linalg.LinAlgError:
                damping *= 10
                continue
            trial = function(up + step)
            trial_cost = float(trial @ trial)
            if np.isfinite(trial_cost) and trial_cost < cost:
                up, residual, cost = up + step, trial, trial_cost
                damping = max(damping / 3, 1e-12)
                break
            damping *= 10
        else:
            break
        if np.linalg.norm(step) < tol * (1 + np.linalg.norm(up)):
            break
    return up, residual, cost


def _fit_once(points, base, free, c_ref):
    up0 = _encode(base, free)
    function = lambda up: _residual(up, free, base, points, c_ref)
    up, residual, cost = _levenberg(function, up0)
    values = _decode(up, free, base)
    if not np.isfinite(cost) or not all(np.isfinite(v) for v in values.values()):
        return None
    jac = _jacobian(function, up, residual)
    at_boundary = []
    active = []
    for index, name in enumerate(free):
        at_limit = (name in LOG_PARAMS
                    and values[name] <= SCALES[name] * 1e-9)
        if at_limit:
            at_boundary.append(name)
        else:
            active.append(index)
    sub = jac[:, active] if active else jac[:, :0]
    try:
        rank = int(np.linalg.matrix_rank(sub)) if sub.size else 0
    except np.linalg.LinAlgError:
        rank = 0
    try:
        condition = float(np.linalg.cond(sub)) if sub.size else float("inf")
    except np.linalg.LinAlgError:
        condition = float("inf")
    dof = len(residual) - len(free)
    chi2 = cost / dof if dof > 0 else float("nan")
    return {
        "values": values, "residual": residual, "cost": cost,
        "chi2": chi2, "dof": dof, "rank": rank,
        "n_active": len(active), "condition": condition,
        "free": list(free), "jacobian": jac, "active": active,
        "at_boundary": at_boundary,
    }


def _valid_fit(result):
    if result is None:
        return False
    if result["rank"] < result["n_active"]:
        return False
    if not np.isfinite(result["condition"]) or result["condition"] > FAIL_CONDITION:
        return False
    if not np.isfinite(result["cost"]):
        return False
    # G 落到下边界不是有效结果；K 落到零可以作为 K=0 边界解保留。
    if any(name not in BOUNDARY_ALLOWED for name in result["at_boundary"]):
        return False
    return True


def _linear_start(points, c_ref, leak_fit):
    """用 1/H ≈ 1 + K/G + jωC/G 的线性近似给初值。"""
    omegas = []
    invs = []
    for point in points:
        ratio = point["ratio"]
        if abs(ratio) <= 0:
            continue
        omegas.append(2.0 * math.pi / point["period"])
        invs.append(1.0 / ratio)
    if not omegas:
        return 1.0, 0.01, 0.0
    omega = np.asarray(omegas, dtype=float)
    inv = np.asarray(invs, dtype=complex)
    if len(omega) >= 2 and np.ptp(omega) > 0:
        slope = float(np.polyfit(omega, inv.imag, 1)[0])
    else:
        slope = float(np.median(inv.imag / omega))
    g = c_ref / slope if slope > 0 else c_ref * float(np.median(omega)) / 2.0
    if not np.isfinite(g) or g <= 0:
        g = 1.0
    k = 0.0
    if leak_fit:
        k = float(g * (np.median(inv.real) - 1.0))
        if not np.isfinite(k) or k <= 0:
            k = 0.02 * g
    return max(float(g), 1e-6), max(float(k), 1e-8), 0.0


def _fit(points, leak_fit, c_ref):
    periods = {round(float(p["period"]), 8) for p in points}
    if len(periods) < MIN_POINTS:
        return None, (
            f"无法拟合：需要至少 {MIN_POINTS} 个不同周期（当前 {len(periods)} 个）"
        )
    free = ["G"] + (["K"] if leak_fit else []) + ["tau"]
    g0, k0, tau0 = _linear_start(points, c_ref, leak_fit)
    starts = []
    for factor in (0.3, 1.0, 3.0):
        base = {"G": g0 * factor, "K": k0 if leak_fit else 0.0,
                "tau": tau0}
        starts.append(base)
        # 也尝试一个较小的 tau 初值，避免传感器相位被全算进 G。
        starts.append({"G": g0 * factor, "K": base["K"], "tau": 0.05})
    best = None
    for base in starts:
        result = _fit_once(points, base, free, c_ref)
        if not _valid_fit(result):
            continue
        if best is None or result["cost"] < best["cost"]:
            best = result
    if best is None:
        return None, "无法拟合：参数不可辨识（矩阵秩亏或条件数过大）"
    return best, None


def _covariance_sigma(result):
    free = result["free"]
    values = result["values"]
    jac = result["jacobian"]
    active = result["active"]
    sub = jac[:, active] if active else jac[:, :0]
    sigma = {name: 0.0 for name in free}
    if not active or sub.size == 0:
        return sigma
    try:
        covariance = np.linalg.inv(sub.T @ sub)
    except np.linalg.LinAlgError:
        return sigma
    scale = 1.0
    chi2 = result.get("chi2")
    if np.isfinite(chi2) and chi2 > 1.0:
        scale = float(chi2)
    for index, original in enumerate(active):
        name = free[original]
        s_u = math.sqrt(max(float(covariance[index, index]), 0.0) * scale)
        if name in LOG_PARAMS:
            sigma[name] = abs(values[name]) * s_u
        else:
            sigma[name] = SCALES[name] * s_u
    return sigma


def _alternate_solution(g, k, tau, c_ref):
    """Return the exact swapped branch when both time constants are positive.

    The model is P / ((1 + i*omega*a)(1 + i*omega*tau)) with
    P = G/(G+K) and a = C_ref/(G+K).  Swapping a and tau gives another
    parameter set with exactly the same transfer function.
    """
    try:
        g = float(g)
        k = float(k)
        tau = float(tau)
        c_ref = float(c_ref)
    except (TypeError, ValueError):
        return None
    if not (np.isfinite(g) and np.isfinite(k) and np.isfinite(tau)
            and np.isfinite(c_ref)):
        return None
    # 数值拟合在真 τ≈0 时可能给出 1e-17 量级的正噪声；不要把它当成
    # 物理上的正时间常数（否则互换支的 G'=C_ref/τ 会变成天文数字）。
    if g <= 0 or k < 0 or tau <= 1e-9 or c_ref <= 0:
        return None
    s = g + k
    if s <= 0:
        return None
    p = g / s
    alt_s = c_ref / tau
    if not np.isfinite(alt_s) or alt_s <= 0:
        return None
    alt_g = p * alt_s
    alt_k = (1.0 - p) * alt_s
    alt_tau = c_ref / s
    if not (np.isfinite(alt_g) and np.isfinite(alt_k)
            and np.isfinite(alt_tau) and alt_g > 0 and alt_k >= 0
            and alt_tau > 0):
        return None
    return {"G": alt_g, "K": alt_k, "tau": alt_tau}


def _variant(points, c_ref, sigma_c_ref, leak_fit, unknown_c=False):
    label = LEAK_LABELS[LEAK_FIT if leak_fit else LEAK_ZERO]
    variant = {
        "key": LEAK_FIT if leak_fit else LEAK_ZERO,
        "label": label,
        "leak_fit": bool(leak_fit),
        "C_ref": None if unknown_c else float(c_ref),
        "sigma_C_ref": None if unknown_c else float(sigma_c_ref),
        "C_ref_unknown": bool(unknown_c),
        "ok": False,
        "error": None,
        "G": float("nan"), "sigma_G_fit": float("nan"),
        "sigma_G_C_ref": float("nan"), "sigma_G": float("nan"),
        "sigma_G_expanded": float("nan"),
        "G_over_C_ref": float("nan"),
        "sigma_G_over_C_ref": float("nan"),
        "sigma_G_over_C_ref_expanded": float("nan"),
        "K": 0.0 if not leak_fit else float("nan"),
        "sigma_K_fit": float("nan"), "sigma_K_C_ref": float("nan"),
        "sigma_K": float("nan"), "sigma_K_expanded": float("nan"),
        "K_over_C_ref": float("nan"),
        "sigma_K_over_C_ref": float("nan"),
        "sigma_K_over_C_ref_expanded": float("nan"),
        "tau": float("nan"), "sigma_tau": float("nan"),
        "ambiguous": False,
        "alt_G": None, "alt_K": None, "alt_tau": None,
        "alt_G_over_C_ref": None, "alt_K_over_C_ref": None,
        "chi2": float("nan"), "dof": 0, "condition": float("nan"),
        "rank": 0, "n_active": 0, "warnings": [],
    }
    # C_ref 未知时以 C_ref = 1 J/K 的归一化模型拟合；此时唯一可辨识的量是
    # G/C_ref、K/C_ref（单位 s⁻¹），不能把拟合出的归一化 G 当成绝对 W/K。
    fit_c_ref = 1.0 if unknown_c else float(c_ref)
    fit, error = _fit(points, leak_fit, fit_c_ref)
    if fit is None:
        variant["error"] = error or "无法拟合"
        return variant

    values = fit["values"]
    sigma = _covariance_sigma(fit)
    g = float(values["G"])
    k = float(values.get("K", 0.0)) if leak_fit else 0.0
    if unknown_c:
        variant.update({
            "ok": True,
            "G": None,
            "sigma_G_fit": None,
            "sigma_G_C_ref": None,
            "sigma_G": None,
            "sigma_G_expanded": None,
            "G_over_C_ref": g,
            "sigma_G_over_C_ref": float(sigma.get("G", 0.0)),
            "K": 0.0 if not leak_fit else None,
            "sigma_K_fit": None,
            "sigma_K_C_ref": None,
            "sigma_K": 0.0 if not leak_fit else None,
            "sigma_K_expanded": 0.0 if not leak_fit else None,
            "K_over_C_ref": 0.0 if not leak_fit else k,
            "sigma_K_over_C_ref": (
                0.0 if not leak_fit else float(sigma.get("K", 0.0))),
            "tau": float(values.get("tau", 0.0)),
            "sigma_tau": float(sigma.get("tau", 0.0)),
            "chi2": float(fit["chi2"]), "dof": int(fit["dof"]),
            "condition": float(fit["condition"]), "rank": int(fit["rank"]),
            "n_active": int(fit["n_active"]),
        })
        variant["sigma_G_over_C_ref_expanded"] = (
            2.0 * variant["sigma_G_over_C_ref"])
        variant["sigma_K_over_C_ref_expanded"] = (
            2.0 * variant["sigma_K_over_C_ref"])
        variant["warnings"].append(
            "C_ref 未知：G/K 只能以 C_ref 的倍率形式表示，不输出绝对 W/K")
    else:
        relative_c = (abs(sigma_c_ref) / c_ref) if c_ref else float("nan")
        variant.update({
            "ok": True,
            "G": g,
            "sigma_G_fit": float(sigma.get("G", 0.0)),
            "sigma_G_C_ref": (abs(g) * relative_c
                               if np.isfinite(relative_c) else float("nan")),
            "K": k,
            "sigma_K_fit": float(sigma.get("K", 0.0)) if leak_fit else 0.0,
            "sigma_K_C_ref": (abs(k) * relative_c
                               if np.isfinite(relative_c) else float("nan")),
            "tau": float(values.get("tau", 0.0)),
            "sigma_tau": float(sigma.get("tau", 0.0)),
            "chi2": float(fit["chi2"]), "dof": int(fit["dof"]),
            "condition": float(fit["condition"]), "rank": int(fit["rank"]),
            "n_active": int(fit["n_active"]),
        })
        variant["sigma_G"] = float(math.hypot(
            variant["sigma_G_fit"], variant["sigma_G_C_ref"]))
        variant["sigma_G_expanded"] = 2.0 * variant["sigma_G"]
        if leak_fit:
            variant["sigma_K"] = float(math.hypot(
                variant["sigma_K_fit"], variant["sigma_K_C_ref"]))
            variant["sigma_K_expanded"] = 2.0 * variant["sigma_K"]
        else:
            variant["sigma_K"] = 0.0
            variant["sigma_K_expanded"] = 0.0
    alt = _alternate_solution(g, k, float(variant["tau"]), fit_c_ref)
    if alt is not None:
        variant["ambiguous"] = True
        variant["alt_tau"] = alt["tau"]
        variant["alt_G_over_C_ref"] = alt["G"]
        variant["alt_K_over_C_ref"] = alt["K"]
        variant["alt_G"] = None if unknown_c else alt["G"]
        variant["alt_K"] = (
            (0.0 if not leak_fit else None) if unknown_c else alt["K"])
        variant["warnings"].append(
            "解不唯一：τ>0 时参考块等效时间常数 C_ref/(G+K) 与传感器时差 τ "
            "可互换，报告同时给出另一组等效解；仅凭本测量不能区分，需独立"
            "标定 τ 或使用两个已知 C_ref 联合测量")
    if np.isfinite(fit["chi2"]) and fit["chi2"] > CHI2_WARN:
        variant["warnings"].append(
            f"拟合 χ²/dof = {fit['chi2']:.2f} 偏大，请检查模型与数据")
    if leak_fit and "K" in fit.get("at_boundary", []):
        variant["warnings"].append("K 拟合收敛到 0 边界，应与 K=0 模型对照")
    return variant


def analyse_points(points, c_ref, sigma_c_ref):
    """对一组多频动态测点计算 K=0 与 K 拟合两套结果。

    C_ref 为 0 / None 时视为未知：以 C_ref=1 的归一化模型拟合，保留 C_ref
    作为符号，输出 G/C_ref 与 K/C_ref 倍率，不输出绝对 G/K。
    """
    unknown_c = c_ref is None
    try:
        c_value = float(c_ref) if c_ref is not None else float("nan")
    except (TypeError, ValueError):
        c_value = float("nan")
    if not (np.isfinite(c_value) and c_value > 0):
        unknown_c = True
        c_value = None
    points = sorted(points, key=lambda item: float(item["period"]))
    sigma_value = None if unknown_c else float(sigma_c_ref)
    results = {
        "k0": _variant(points, c_value, sigma_value, False, unknown_c),
        "kfit": _variant(points, c_value, sigma_value, True, unknown_c),
    }
    report = format_report(points, c_value, sigma_value, results, unknown_c)
    return {
        "model_version": MODEL_VERSION,
        "C_ref": c_value,
        "C_ref_unknown": bool(unknown_c),
        "sigma_C_ref": sigma_value,
        "results": results,
        "ambiguous": any(r.get("ambiguous") for r in results.values()),
        "report": report,
        "points": len(points),
    }


def _fmt(value, spec=".4g"):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return "—"
    return "—" if not np.isfinite(value) else format(value, spec)


def _variant_report(variant):
    lines = [f"【{variant['label']}】"]
    if not variant["ok"]:
        lines.append(f"  {variant['error']}")
        return lines
    if variant.get("C_ref_unknown"):
        lines.append(
            f"  G / C_ref = {_fmt(variant['G_over_C_ref'], '.4f')} ± "
            f"{_fmt(variant['sigma_G_over_C_ref'], '.4g')} s⁻¹"
            f"（扩展 U(k=2)：± "
            f"{_fmt(variant['sigma_G_over_C_ref_expanded'], '.4g')} s⁻¹）")
        lines.append(
            "  即 G = C_ref × (G / C_ref)；C_ref 保留为未知热容，"
            "不输出绝对 G")
        if variant["leak_fit"]:
            lines.append(
                f"  K / C_ref = {_fmt(variant['K_over_C_ref'], '.4g')} ± "
                f"{_fmt(variant['sigma_K_over_C_ref'], '.4g')} s⁻¹"
                f"（扩展 U(k=2)：± "
                f"{_fmt(variant['sigma_K_over_C_ref_expanded'], '.4g')} s⁻¹）")
            lines.append(
                "  即 K = C_ref × (K / C_ref)；C_ref 未知，不输出绝对 K")
        else:
            lines.append("  K = 0（固定，绝热近似）")
    else:
        lines.append(
            f"  G = {_fmt(variant['G'], '.4f')} ± "
            f"{_fmt(variant['sigma_G'], '.4g')} W/K"
            f"（扩展 U(k=2)：± {_fmt(variant['sigma_G_expanded'], '.4g')} W/K）")
        if variant["leak_fit"]:
            lines.append(
                f"  K = {_fmt(variant['K'], '.4g')} ± "
                f"{_fmt(variant['sigma_K'], '.4g')} W/K")
        else:
            lines.append("  K = 0（固定，绝热近似）")
    lines.append(
        f"  τ = {_fmt(variant['tau'], '.4g')} ± "
        f"{_fmt(variant['sigma_tau'], '.4g')} s"
        f"；χ²/dof = {_fmt(variant['chi2'], '.2f')}"
        f"；条件数 {_fmt(variant['condition'], '.1e')}")
    if variant.get("ambiguous"):
        lines.append("  【双解警告】τ>0 时存在互换等效解：")
        if variant.get("C_ref_unknown"):
            lines.append(
                f"    G′/C_ref = {_fmt(variant['alt_G_over_C_ref'], '.4f')} s⁻¹"
                f"；K′/C_ref = {_fmt(variant['alt_K_over_C_ref'], '.4g')} s⁻¹"
                f"；τ′ = {_fmt(variant['alt_tau'], '.4g')} s")
        else:
            lines.append(
                f"    G′ = {_fmt(variant['alt_G'], '.4f')} W/K"
                f"；K′ = {_fmt(variant['alt_K'], '.4g')} W/K"
                f"；τ′ = {_fmt(variant['alt_tau'], '.4g')} s")
        lines.append(
            "    参考块等效时间常数 C_ref/(G+K) 与传感器时差 τ 对调后得到"
            "另一组等效解；两组传递函数与拟合残差相同，仅凭本测量不能判定"
            "哪组是传感器 τ。")
        lines.append(
            "    需独立标定 τ，或用两个不同已知 C_ref 联合测量来破除对称性；"
            "互换解不另给协方差。")
    if variant.get("C_ref_unknown"):
        lines.append(
            "  不确定度分量：仅回归；C_ref 未知，无 C_ref 相对误差项")
    else:
        lines.append(
            "  不确定度分量：回归 G ± "
            f"{_fmt(variant['sigma_G_fit'], '.4g')}；C_ref G ± "
            f"{_fmt(variant['sigma_G_C_ref'], '.4g')} W/K")
    for warning in variant.get("warnings") or []:
        lines.append(f"  提示：{warning}")
    return lines


def format_report(points, c_ref, sigma_c_ref, results, unknown_c=False):
    if unknown_c:
        scale_line = (
            "C_ref 未知：保留为符号 C_ref，不参与拟合；"
            "以下只给 G/C_ref 与 K/C_ref 的倍率形式（C_ref 以 J/K 代入，"
            "G/K 得 W/K），不输出绝对数值。")
    else:
        scale_line = (
            "C_ref 是绝对标尺，由用户输入或按铜块质量/比热计算，"
            "不参与拟合。")
    lines = [
        "两端动态热导：模式 A 同款周期热源；"
        "加热端为待测物加热端，冷端为参考铜块。",
        scale_line,
        f"有效频点 {len(points)} 个。本页只报告热导 G（W/K），不报告热导率。",
        "",
    ]
    for key in (LEAK_ZERO, LEAK_FIT):
        lines.extend(_variant_report(results[key]))
        lines.append("")
    lines.append("K=0 与 K 拟合两套结果来自同一组数据。")
    if unknown_c:
        lines.append(
            "C_ref 未给出：保留 C_ref 作为未知数，"
            "可在以后用同一组原始数据代入 C_ref 重算绝对 G/K。")
    lines.append("未纳入：温度传感器校准、时间基准、接触热阻与模型系统误差；"
                 "这不是完整 GUM 不确定度。")
    return "\n".join(lines)
