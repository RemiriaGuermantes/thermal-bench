#!/usr/bin/env python3
"""动态法（背面相位法）反演：CSV(time,T_hot,T_cold) -> alpha, k

模型（有限长棒 + 侧壁损耗 + 传感器时间常数差）：

    r(f) = 1/cosh(qL) / (1 + jωτ),     q² = jω/α + H

  L  两只传感器间距（加热端在 x=0，冷端绝热）
  H  侧壁损耗（m⁻²，= hP/kA）；H=0 即理想绝热
  τ  两只传感器的**时间常数之差** τ_cold - τ_hot

可辨识性（重要，别指望拟合能救的项）：

  · α 与 L 只以组合 s = L/√α 进入模型，两者**严格简并**（H=0 时逐位相同，
    已验证到 1e-16）。所以 L 无法由相位法反演，必须单独实测后作为输入。
    α = (L/s)²，故 σα/α = 2·σL/L —— L 测到 0.1 mm 时这一项才 0.4%。
  · 两只传感器的共同时间常数在 cold/hot 比值里精确抵消，只有**差**可辨识，
    因此这里只设一个 τ 参数。
  · τ 与 H 都能靠 ≥2 个频点辨识出来，联合拟合后不再是误差源。

每次多频拟合都会额外给出 H=0（绝热近似）与 H 自由两套对照；H 自由
至少需要 3 个不同频点，不足时 report_json 中写入“无法拟合”的原因。

单频点（旧用法，兼容）：
  python thermal_inversion.py data.csv --period 30 --L 45 --rho 8960 --cp 385

多频点联合拟合（推荐：把 τ、H 从误差源变成测量量）：
  python thermal_inversion.py --rho 8960 --cp 385 --L 45 --dL 0.1 \
      --point cu_p20.csv:20 --point cu_p30.csv:30 --point cu_p45.csv:45

可选：
  --dL 0.1              传感器间距的不确定度 mm，只进误差预算，不参与拟合
  --fit alpha,tau,H     指定自由参数（默认按频点数自适应）
  --tau 0.1 --H 0       作为固定值或初猜
  --zero zero.csv       单频点模式下扣除通道零点/增益差
  --skip 5              丢掉开头几个周期
  python thermal_inversion.py --selftest

只需 numpy。
"""
import argparse
import sys

import numpy as np

# 参数归一化尺度：LM 在无量纲空间里迭代，避免 α~1e-4 与 H~1e2 量级悬殊
SCALES = {"alpha": 1e-4, "L": 0.05, "tau": 0.1, "H": 100.0}
LOG_PARAMS = {"alpha", "L", "H"}          # 取对数保证为正
FITTABLE = ("alpha", "L", "tau", "H")

TEMP_AMPLITUDE_LIMIT = 15.0        # 方案要求：温度振幅 ≤15 °C（警告，不中止）
PHASE_SYSTEM_DEG = 0.1             # 方案预算中的相位测量系统项
CROSSCHECK_LIMIT = 0.05            # 相位法/幅值法互校偏差阈值


# --------------------------------------------------------------- 基波提取
def _ambient_basis(t, ambient, base_design):
    """把环境温度变成附加回归列（只去掉常数项和线性时间项）。

    只有用户明确选择环境漂移校正时才调用。保留环境温度中可能泄漏到
    基波上的慢变化成分；否则那部分会继续混在基波系数里。
    """
    ambient = np.asarray(ambient, dtype=float)
    if ambient.shape != base_design.shape[:1]:
        raise ValueError("环境温度序列与时间序列长度不一致")
    finite = np.isfinite(ambient)
    if not finite.any():
        raise ValueError("该测点没有有效的 T_amb，无法做环境漂移校正")
    if not finite.all():
        ambient = np.interp(t, t[finite], ambient[finite])
    ambient = ambient - np.mean(ambient)
    # 只去掉常数项与线性时间项；不要对基波/二次谐波正交化，否则环境温度
    # 中真正泄漏到基波上的慢漂移会被留下，无法与周期信号分离。
    trend = base_design[:, :2]
    projection = np.linalg.lstsq(trend, ambient, rcond=None)[0]
    residual = ambient - trend @ projection
    norm = np.linalg.norm(residual)
    if not np.isfinite(norm) or norm <= 1e-12:
        return None
    return residual / norm


def _fundamental_coefficient(t, values, frequency, ambient=None):
    """最小二乘拟合基波（含线性漂移和二倍频），返回该通道的复基波系数。

    ambient 为可选的环境温度序列。默认 None，行为与原来完全一致；只在
    分析时用户明确选择环境漂移校正时，才把 T_amb 作为额外基线回归项。
    """
    omega = 2 * np.pi * frequency
    t = np.asarray(t, dtype=float)
    values = np.asarray(values, dtype=float)
    t = t - t[0]
    base = np.c_[
        np.ones_like(t), t,
        np.cos(omega * t), np.sin(omega * t),
        np.cos(2 * omega * t), np.sin(2 * omega * t),
    ]
    design = base
    if ambient is not None:
        nuisance = _ambient_basis(t, ambient, base)
        if nuisance is not None:
            design = np.c_[base, nuisance]
    coefficients = np.linalg.lstsq(design, values, rcond=None)[0]
    return coefficients[2] - 1j * coefficients[3]


def ratio(t, hot, cold, frequency, ambient=None):
    """最小二乘拟合基波（默认仅含线性漂移和二倍频），返回冷端/加热端复振幅比。"""
    return (_fundamental_coefficient(t, cold, frequency, ambient=ambient)
            / _fundamental_coefficient(t, hot, frequency, ambient=ambient))


def fundamental_amplitude(t, values, frequency, ambient=None):
    """单路温度序列在已知基频处的基波振幅。"""
    return float(abs(_fundamental_coefficient(
        t, values, frequency, ambient=ambient)))


# ----------------------------------------- 单频点：1/cosh(qL) 精确解查表反演
_X = np.linspace(0.05, 6, 200000)
_COSH = np.cosh((1 + 1j) * _X)
_COSH_LAG = np.unwrap(np.angle(_COSH))
_COSH_AMP = 1 / np.abs(_COSH)


def invert(complex_ratio, frequency, length_m):
    """单频点反演：相位法/幅值法各自给出 α，返回 (α_phase, α_amp, 滞后°, 幅值比)。"""
    lag = (-np.angle(complex_ratio)) % (2 * np.pi)
    alpha = lambda x: np.pi * frequency * length_m ** 2 / x ** 2
    return (
        alpha(np.interp(lag, _COSH_LAG, _X)),
        alpha(np.interp(abs(complex_ratio), _COSH_AMP[::-1], _X[::-1])),
        np.degrees(lag), abs(complex_ratio),
    )


# ------------------------------------------------------------- 正向模型
def model_ratio(period, alpha, length, tau=0.0, loss=0.0):
    """周期 period 下冷端/加热端的复振幅比。"""
    omega = 2 * np.pi / period
    q = np.sqrt(1j * omega / alpha + loss)
    return (1.0 / np.cosh(q * length)) / (1.0 + 1j * omega * tau)


def initial_loss(alpha, rho, cp, diameter=0.01, h=8.0):
    """侧壁损耗的物理初值：H = 4h/(D·k)，k = αρcp。

    H 是对数参数化的，给 0 会让雅可比恒为零、参数再也动不了，
    所以必须从物理量级起步（铜 ≈ 8 m⁻²，不锈钢 ≈ 230 m⁻²）。
    """
    return 4.0 * h / (diameter * alpha * rho * cp)


def point_stats(t, hot, cold, period, blocks=4, ambient=None):
    """一个频点的复振幅比及其不确定度（分块重复性估计）。

    ambient 可选；只有显式传入时才把环境温度作为漂移回归项，默认不改变
    原有算法。
    """
    if ambient is not None:
        ambient = np.asarray(ambient, dtype=float)
        if ambient.shape != np.asarray(t).shape:
            raise ValueError("环境温度序列与时间序列长度不一致")
    frequency = 1 / period
    value = ratio(t, hot, cold, frequency, ambient=ambient)
    size = len(t) // blocks
    if size < 20:
        raise SystemExit("单频点数据太少，无法分块评估不确定度")
    parts = np.array([
        ratio(t[i * size:(i + 1) * size],
              hot[i * size:(i + 1) * size],
              cold[i * size:(i + 1) * size], frequency,
              ambient=(ambient[i * size:(i + 1) * size]
                       if ambient is not None else None))
        for i in range(blocks)
    ])
    if not np.all(np.isfinite(parts)):
        raise SystemExit("分块拟合出现非有限值，数据异常")
    s_log = np.std(np.log(np.abs(parts)), ddof=1) / np.sqrt(blocks)
    # 相对全样本相位求离散度，避免分块相位落在 ±π 两侧时主值差 2π。
    s_phase = np.std(np.angle(parts / value), ddof=1) / np.sqrt(blocks)
    # 下限取物理合理值（≈幅值 0.1%、相位 0.01°）：数据过干净时分块重复性会
    # 趋近 0，若不加下限，权重会无限放大、χ² 失去意义。
    return value, max(float(s_log), 1e-3), max(float(s_phase), np.radians(0.01))


# --------------------------------------------------- 多频点 Levenberg–Marquardt
def _residual(up, free, base, points, channels="both"):
    """加权残差。

    channels="both" 时每个频点 2 个（对数幅值、相位）；"phase" 只用相位，
    "amplitude" 只用对数幅值。全部在归一化参数空间求导。
    """
    if channels not in ("both", "phase", "amplitude"):
        raise ValueError(f"未知通道组合：{channels}")
    values = dict(base)
    for name, u in zip(free, up):
        values[name] = SCALES[name] * np.exp(u) if name in LOG_PARAMS else u * SCALES[name]
    out = []
    for point in points:
        try:
            model = model_ratio(point["period"], values["alpha"], values["L"],
                                values["tau"], values["H"])
        except (FloatingPointError, ZeroDivisionError):
            return np.full(len(points) * (2 if channels == "both" else 1), 1e6)
        if not np.isfinite(model) or model == 0:
            return np.full(len(points) * (2 if channels == "both" else 1), 1e6)
        observed = point["ratio"]
        if channels in ("both", "amplitude"):
            out.append((np.log(abs(model)) - np.log(abs(observed)))
                       / point["s_log"])
        if channels in ("both", "phase"):
            out.append(np.angle(model / observed) / point["s_phase"])
    return np.asarray(out, dtype=float)


def _jacobian(function, up, f0, step=1e-6):
    jac = np.empty((f0.size, up.size))
    for i in range(up.size):
        delta = np.zeros_like(up)
        delta[i] = step * max(1.0, abs(up[i]))
        jac[:, i] = (function(up + delta) - f0) / delta[i]
    return jac


def _levenberg(function, up0, max_iter=400, tol=1e-13):
    up = np.array(up0, dtype=float)
    residual = function(up)
    cost = float(residual @ residual)
    damping = 1e-3
    for _ in range(max_iter):
        jac = _jacobian(function, up, residual)
        normal = jac.T @ jac
        gradient = jac.T @ residual
        for _ in range(40):
            try:
                step = np.linalg.solve(
                    normal + damping * np.diag(np.diag(normal) + 1e-12), -gradient)
            except np.linalg.LinAlgError:
                damping *= 10
                continue
            trial_residual = function(up + step)
            trial_cost = float(trial_residual @ trial_residual)
            if np.isfinite(trial_cost) and trial_cost < cost:
                up, residual, cost = up + step, trial_residual, trial_cost
                damping = max(damping / 3, 1e-12)
                break
            damping *= 10
        else:
            break
        if np.linalg.norm(step) < tol * (1 + np.linalg.norm(up)):
            break
    return up, residual, cost


def fit_points(points, free, start, channels="both"):
    """多频点联合拟合，返回参数字典、协方差、χ² 与残差。"""
    base = {"alpha": start["alpha"], "L": start["L"],
            "tau": start.get("tau", 0.0), "H": start.get("H", 0.0)}
    up0 = []
    for name in free:
        value = base[name] if name not in LOG_PARAMS else max(base[name], 1e-30)
        up0.append(np.log(value / SCALES[name]) if name in LOG_PARAMS
                   else value / SCALES[name])

    function = lambda up: _residual(up, free, base, points, channels)
    up, residual, cost = _levenberg(function, np.array(up0, dtype=float))

    values = dict(base)
    for name, u in zip(free, up):
        values[name] = SCALES[name] * np.exp(u) if name in LOG_PARAMS else u * SCALES[name]

    dof = max(len(residual) - len(free), 0)
    chi2 = cost / dof if dof else float("nan")

    sigma = {name: 0.0 for name in values}
    jac = _jacobian(function, up, residual)

    # 数值稳定性：秩亏或条件数过大时参数之间实际不可分，此时给出的 α
    # 只是某个方向的投影，不能当结果用。
    # 但 H 这类对数参数化若合法地收敛到 0（冷侧绝热的边界解），它的
    # 雅可比列会自然归零——这是处在边界上，不是不可辨识，要排除掉。
    active = [i for i, name in enumerate(free)
              if not (name in LOG_PARAMS and abs(values[name]) < 1e-9 * SCALES[name])]
    at_boundary = [name for i, name in enumerate(free) if i not in active]
    sub = jac[:, active] if active else jac[:, :0]
    rank = int(np.linalg.matrix_rank(sub)) if sub.size else 0
    try:
        condition = float(np.linalg.cond(sub)) if sub.size else float("inf")
    except np.linalg.LinAlgError:
        condition = float("inf")

    # 协方差只用可辨识的那几列，否则边界参数会让整个矩阵奇异、把 α 的
    # 不确定度也一起清零。
    if active:
        try:
            covariance = np.linalg.inv(sub.T @ sub)
            scale = chi2 if (dof and np.isfinite(chi2) and chi2 > 1) else 1.0
            for k, i in enumerate(active):
                name = free[i]
                s_u = np.sqrt(max(covariance[k, k], 0.0) * scale)
                sigma[name] = (values[name] * s_u if name in LOG_PARAMS
                               else SCALES[name] * s_u)
        except np.linalg.LinAlgError:
            pass                  # 奇异性：参数不可辨识，留 0 表示未知

    return dict(values=values, sigma=sigma, chi2=chi2, dof=dof,
                residual=residual, free=list(free),
                rank=rank, n_active=len(active), condition=condition,
                at_boundary=at_boundary)


def curvature_test(points, residual):
    """残差的系统弯曲检验：把相位残差对频率做二次拟合，看二次项显著性。"""
    n = len(points)
    if n < 5:
        return None
    phase = np.array([residual[2 * i + 1] for i in range(n)])
    x = np.array([1.0 / points[i]["period"] for i in range(n)])
    x = (x - x.mean()) / (x.std() or 1.0)
    design = np.c_[np.ones(n), x, x ** 2]
    coefficients, *_ = np.linalg.lstsq(design, phase, rcond=None)
    r = phase - design @ coefficients
    dof = n - 3
    if dof <= 0:
        return None
    # 残差已按 σ 归一化，模型正确时 r@r/dof ≈ 1。若明显小于 1，说明拟合
    # 低于噪声底，此时残余的"弯曲"没有物理意义，必须用 1 兜底，否则会误报。
    variance = max((r @ r) / dof, 1.0)
    try:
        covariance = np.linalg.inv(design.T @ design) * variance
    except np.linalg.LinAlgError:
        return None
    error = np.sqrt(max(covariance[2, 2], 0.0))
    if error <= 0:
        return None
    return abs(coefficients[2]) / error


# ------------------------------------------------------------------ 读数据
def load(path):
    data = np.genfromtxt(path, delimiter=",", skip_header=1)
    if data.ndim == 1:
        data = data.reshape(1, -1)
    if data.shape[1] < 3:
        raise ValueError("CSV 至少需要 time,T_hot,T_cold 三列")
    data = data[:, :3]
    return data[~np.isnan(data).any(axis=1)].T


def trim(t, hot, cold, period, skip):
    keep = t >= t[0] + skip * period
    t, hot, cold = t[keep], hot[keep], cold[keep]
    if len(t) < 2:
        raise SystemExit("有效数据不足")
    return t, hot, cold


def cycle_count(t, period):
    return int((t[-1] - t[0] + np.median(np.diff(t))) / period + 1e-6)


# ------------------------------------------------------ 单频点分析（兼容旧版）
def analyse(t, hot, cold, period, length_m, rho, cp,
            skip=5, R0=1, dL=0.5, blocks=4):
    """单频点：相位法/幅值法互校。保留原接口，供 app.py 调用。"""
    frequency = 1 / period
    t, hot, cold = trim(t, hot, cold, period, skip)
    n = cycle_count(t, period)
    if n < blocks:
        raise SystemExit("稳态周期数太少，多采一会儿")

    complex_ratio = ratio(t, hot, cold, frequency) / R0
    alpha_phase, alpha_amplitude, lag, amplitude = invert(complex_ratio, frequency, length_m)

    size = n // blocks * period
    parts = []
    for i in range(blocks):
        mask = (t >= t[0] + i * size) & (t < t[0] + (i + 1) * size)
        if np.count_nonzero(mask) < 10:
            raise SystemExit("分块数据不足，无法评估重复性")
        block_ratio = ratio(t[mask], hot[mask], cold[mask], frequency) / R0
        parts.append(invert(block_ratio, frequency, length_m)[0])

    s_stat = np.std(parts, ddof=1) / np.sqrt(blocks) / alpha_phase
    s_alpha = np.hypot(s_stat, 2 * dL / (length_m * 1000))
    conductivity = alpha_phase * rho * cp
    s_k = np.sqrt(s_alpha**2 + 0.005**2 + 0.01**2)

    print(f"周期数 {n}       相位滞后 {lag:.2f}°     幅值比 {amplitude:.4f}")
    print(f"α(相位) = {alpha_phase:.4e} m²/s ± {s_alpha*100:.1f}%      (重复性 {s_stat*100:.2f}%)")
    print(f"α(幅值) = {alpha_amplitude:.4e} m²/s       双路偏差 {abs(alpha_amplitude/alpha_phase-1)*100:.1f}%")
    print(f"k = {conductivity:.1f} ± {conductivity*s_k:.1f} W/(m·K)")
    failures = [message for condition, message in [
        (abs(alpha_amplitude / alpha_phase - 1) > 0.05, "双路偏差>5%"),
        (lag > 180, "相位滞后>180°"),
        (amplitude < 0.05, "幅值比<0.05"),
    ] if condition]
    print("判废：" + "、".join(failures) if failures else "判定：通过")
    return alpha_phase, alpha_amplitude


# ------------------------------------------------------ 多频点分析（新增）
def dual_alpha(ratio_value, period, length_m):
    """单频点：由同一复振幅比独立得到相位法 α 与幅值法 α。"""
    alpha_phase, alpha_amplitude, lag, amplitude = invert(
        ratio_value, 1 / period, length_m)
    deviation = float("nan")
    if (np.isfinite(alpha_phase) and np.isfinite(alpha_amplitude)
            and alpha_phase > 0 and alpha_amplitude > 0):
        deviation = abs(alpha_amplitude / alpha_phase - 1.0)
    return {
        "alpha_phase": float(alpha_phase),
        "alpha_amplitude": float(alpha_amplitude),
        "lag_deg": float(lag),
        "amplitude_ratio": float(amplitude),
        "crosscheck": deviation,
        "crosscheck_warning": bool(np.isfinite(deviation)
                                   and deviation > CROSSCHECK_LIMIT),
    }


def _uncertainty(alpha, sigma_alpha, rho, cp, dL, length):
    """现有误差预算：统计 + dL（α）；再加 ρ/cp 得到 k。"""
    if not np.isfinite(alpha) or alpha <= 0:
        return {"s_alpha": float("nan"), "s_k": float("nan"),
                "stat_rel": float("nan"), "s_dL": 2 * dL / (length * 1000)}
    stat_rel = float(abs(sigma_alpha / alpha))
    s_dL = 2 * dL / (length * 1000)
    s_alpha = float(np.hypot(stat_rel, s_dL))
    s_k = float(np.sqrt(s_alpha**2 + 0.005**2 + 0.01**2))
    return {"s_alpha": s_alpha, "s_k": s_k, "stat_rel": stat_rel,
            "s_dL": s_dL}


def _fit_summary(result, alpha, rho, cp, dL, length):
    values, sigma = result["values"], result["sigma"]
    uncertainty = _uncertainty(alpha, sigma.get("alpha", 0.0),
                               rho, cp, dL, length)
    k = alpha * rho * cp
    return {
        "alpha": float(alpha), "k": float(k),
        "sigma_alpha": float(sigma.get("alpha", 0.0)),
        "sigma_k": float(k * uncertainty["s_k"]),
        "s_alpha": uncertainty["s_alpha"],
        "s_k": uncertainty["s_k"],
        "stat_rel": uncertainty["stat_rel"],
        "s_dL": uncertainty["s_dL"],
        "chi2": float(result.get("chi2", float("nan"))),
        "dof": int(result.get("dof", 0)),
        "free": list(result.get("free", [])),
        "values": values, "sigma": sigma,
        "condition": result.get("condition", float("inf")),
        "rank": result.get("rank", 0),
        "n_active": result.get("n_active", len(result.get("free", []))),
        "at_boundary": list(result.get("at_boundary", [])),
    }


def fit_methods(points, rho, cp, free=None, start=None, dL=0.5):
    """一次算完现有综合拟合 + 相位法/幅值法两套联合拟合。

    返回的字典既供文本报告，也供界面保存结果与历史校准处理使用。
    相位/幅值两套最终拟合让 α 自由，τ/H 固定为综合拟合值；这样每套
    方法的观测量仍为每个频点 1 个，不会因自由度耗尽而得到虚假精度。
    """
    if len(points) < 1:
        raise ValueError("没有频点")
    start = dict(start or {})
    length = float(start.get("L", 0.045))
    start["L"] = length
    free = [n for n in (list(free) if free else default_free(len(points)))
            if n != "L"]
    free = [name for name in free if name != "alpha"] + ["alpha"]

    if not start.get("alpha"):
        start["alpha"] = invert(points[0]["ratio"], 1 / points[0]["period"],
                                length)[0]
    if start.get("H") is None:
        start["H"] = (initial_loss(start["alpha"], rho, cp)
                      if "H" in free else 0.0)

    combined_result = fit_points(points, free, start)
    combined_values = combined_result["values"]
    combined_summary = _fit_summary(
        combined_result, combined_values["alpha"], rho, cp, dL, length)

    # 每次分析都额外给出 H=0（绝热近似）与 H 自由拟合两套对照结果。
    # 原 combined/phase/amplitude 行为保留，以免破坏已有的互校和参考预算。
    def identifiable(result, values):
        return bool(
            result.get("rank", 0) >= result.get("n_active", 0)
            and np.isfinite(result.get("condition", float("inf")))
            and result.get("condition", float("inf")) <= 1e8
            and np.isfinite(values.get("alpha", float("nan")))
        )

    h0_start = dict(start)
    h0_start.update({
        "alpha": combined_values["alpha"],
        "L": length,
        "tau": combined_values.get("tau", start.get("tau", 0.0)),
        "H": 0.0,
    })
    h0_free = ["alpha"] + (["tau"] if len(points) >= 2 else [])
    h0_result = fit_points(points, h0_free, h0_start)
    h0_summary = None
    h0_error = None
    if identifiable(h0_result, h0_result["values"]):
        h0_summary = _fit_summary(
            h0_result, h0_result["values"]["alpha"], rho, cp, dL, length)
    else:
        h0_error = "无法拟合：H=0 模型参数不可辨识（矩阵秩亏或条件数过大）"

    hfree_summary = None
    hfree_error = None
    if len(points) < 3:
        hfree_error = (
            f"无法拟合：H 自由模型至少需要 3 个不同频点（当前 {len(points)} 个）")
    else:
        hfree_start = dict(h0_start)
        hfree_start.update({
            "alpha": (h0_summary["alpha"] if h0_summary else combined_values["alpha"]),
            "tau": (h0_summary["values"].get("tau", 0.0)
                    if h0_summary else combined_values.get("tau", 0.0)),
            "H": (combined_values.get("H") if "H" in free
                  else start.get("H") or initial_loss(
                      h0_start["alpha"], rho, cp)),
        })
        if not hfree_start.get("H"):
            hfree_start["H"] = initial_loss(h0_start["alpha"], rho, cp)
        hfree_result = fit_points(points, ["alpha", "tau", "H"], hfree_start)
        if identifiable(hfree_result, hfree_result["values"]):
            hfree_summary = _fit_summary(
                hfree_result, hfree_result["values"]["alpha"], rho, cp, dL, length)
        else:
            hfree_error = "无法拟合：H 自由模型参数不可辨识（矩阵秩亏或条件数过大）"

    method_start = dict(start)
    method_start.update({
        "alpha": combined_values["alpha"],
        "L": length,
        "tau": combined_values.get("tau", start.get("tau", 0.0)),
        "H": combined_values.get("H", start.get("H", 0.0)),
    })
    phase_result = fit_points(points, ["alpha"], method_start, channels="phase")
    amplitude_result = fit_points(points, ["alpha"], method_start,
                                  channels="amplitude")
    phase_summary = _fit_summary(
        phase_result, phase_result["values"]["alpha"], rho, cp, dL, length)
    amplitude_summary = _fit_summary(
        amplitude_result, amplitude_result["values"]["alpha"], rho, cp, dL, length)

    per_point = []
    for point in points:
        row = dual_alpha(point["ratio"], point["period"], length)
        hot_amplitude = point.get("hot_amplitude")
        try:
            hot_amplitude = float(hot_amplitude)
        except (TypeError, ValueError):
            hot_amplitude = float("nan")
        row.update({
            "period": float(point["period"]),
            "hot_amplitude": hot_amplitude,
            "hot_amplitude_warning": bool(
                np.isfinite(hot_amplitude)
                and hot_amplitude > TEMP_AMPLITUDE_LIMIT),
        })
        per_point.append(row)

    final_crosscheck = float("nan")
    if (np.isfinite(phase_summary["alpha"])
            and np.isfinite(amplitude_summary["alpha"])
            and phase_summary["alpha"] > 0
            and amplitude_summary["alpha"] > 0):
        final_crosscheck = abs(
            amplitude_summary["alpha"] / phase_summary["alpha"] - 1.0)

    z = curvature_test(points, combined_result["residual"])
    failures = []
    warnings = []
    if h0_error:
        warnings.append(h0_error)
    if hfree_error:
        warnings.append(hfree_error)
    if combined_result.get("rank", 0) < combined_result.get(
            "n_active", len(combined_result.get("free", []))):
        failures.append("综合拟合矩阵秩亏（参数不可分）")
    elif combined_result.get("condition", float("inf")) > 1e8:
        failures.append(
            f"综合拟合条件数过大({combined_result.get('condition'):.1e})，结果不可信")
    if z is not None and z > 3:
        failures.append(f"残差系统性弯曲(z={z:.1f})")
    if (np.isfinite(combined_result.get("chi2", float("nan")))
            and combined_result["chi2"] > 4):
        failures.append(f"综合拟合 χ²/dof={combined_result['chi2']:.1f} 过大")
    for row in per_point:
        if row["lag_deg"] > 180:
            failures.append(f"T={row['period']:g}s 相位滞后>180°")
        if row["amplitude_ratio"] < 0.05:
            failures.append(f"T={row['period']:g}s 幅值比<0.05")
        if row["crosscheck_warning"]:
            failures.append(
                f"T={row['period']:g}s 相位法/幅值法偏差"
                f"{row['crosscheck']*100:.1f}%>5%")
        if row["hot_amplitude_warning"]:
            warnings.append(
                f"T={row['period']:g}s 加热端温度振幅 "
                f"{row['hot_amplitude']:.2f}°C>15°C")
    if np.isfinite(final_crosscheck) and final_crosscheck > CROSSCHECK_LIMIT:
        failures.append(
            f"联合拟合相位法/幅值法偏差{final_crosscheck*100:.1f}%>5%")
    for method_name, summary in (("相位法", phase_summary),
                                 ("幅值法", amplitude_summary)):
        if (np.isfinite(summary["chi2"]) and summary["chi2"] > 4):
            warnings.append(
                f"{method_name}联合拟合 χ²/dof={summary['chi2']:.1f} 偏大")

    at_boundary = list(combined_result.get("at_boundary", []))
    for name in at_boundary:
        warnings.append(
            f"综合拟合参数 {name} 收敛到 0（边界解），"
            f"{'本次等效冷侧绝热' if name == 'H' else '本次未能约束它'}")

    # 参考扩展不确定度：保留现有统计/ρ/cp 预算，另把方案里的相位测量
    # 系统项 0.1° 加进相位噪声后重做一次综合拟合；未提供的系统项不编数。
    reference = None
    try:
        reference_points = []
        for point in points:
            item = dict(point)
            item["s_phase"] = float(np.hypot(
                point["s_phase"], np.radians(PHASE_SYSTEM_DEG)))
            reference_points.append(item)
        reference_result = fit_points(
            reference_points, free,
            {"alpha": combined_values["alpha"], "L": length,
             "tau": combined_values.get("tau", 0.0),
             "H": combined_values.get("H", 0.0)})
        reference = _fit_summary(
            reference_result, reference_result["values"]["alpha"],
            rho, cp, dL, length)
        reference["phase_system_deg"] = PHASE_SYSTEM_DEG
    except Exception as exc:                 # 参考预算失败不影响主结果
        warnings.append(f"参考扩展不确定度计算失败：{type(exc).__name__}: {exc}")

    return {
        "points": per_point,
        "combined": combined_summary,
        "H_zero": h0_summary,
        "H_zero_error": h0_error,
        "H_free": hfree_summary,
        "H_free_error": hfree_error,
        "phase": phase_summary,
        "amplitude": amplitude_summary,
        "crosscheck_final": final_crosscheck,
        "crosscheck_final_warning": bool(
            np.isfinite(final_crosscheck) and final_crosscheck > CROSSCHECK_LIMIT),
        "reference": reference,
        "temperature_limit": TEMP_AMPLITUDE_LIMIT,
        "failures": failures,
        "warnings": warnings,
        "passed": not failures,
        "L_m": length, "dL_mm": dL, "rho": rho, "cp": cp,
        "free": free,
        "curvature_z": z,
        "combined_result": combined_result,
    }


def _format_method_summary(summary, label=None):
    lines = []
    if label:
        lines.append(f"【{label}】")
    lines.append(f"  α = {summary['alpha']:.4e} m²/s ± {summary['s_alpha']*100:.2f}%"
                 f"   (统计 {summary['stat_rel']*100:.2f}% + L 的 "
                 f"{summary['s_dL']*100:.2f}%)")
    lines.append(f"  k = {summary['k']:.1f} ± {summary['sigma_k']:.1f} W/(m·K)"
                 f"   χ²/dof = {summary['chi2']:.2f}")
    return lines


def _summary_payload(summary):
    if not summary:
        return None
    return {
        key: summary[key] for key in (
            "alpha", "k", "sigma_alpha", "sigma_k", "s_alpha", "s_k",
            "stat_rel", "s_dL", "chi2", "dof", "free", "condition",
            "rank", "n_active", "at_boundary",
        )
    } | {
        "values": {str(k): float(v) for k, v in summary["values"].items()},
        "sigma": {str(k): float(v) for k, v in summary["sigma"].items()},
    }


def methods_for_json(info):
    """把 fit_methods 结果转成可写入 result.json 的普通字典。"""
    return {
        "points": [
            {
                "period": p["period"], "alpha_phase": p["alpha_phase"],
                "alpha_amplitude": p["alpha_amplitude"],
                "lag_deg": p["lag_deg"], "amplitude_ratio": p["amplitude_ratio"],
                "crosscheck": p["crosscheck"],
                "crosscheck_warning": p["crosscheck_warning"],
                "hot_amplitude": p["hot_amplitude"],
                "hot_amplitude_warning": p["hot_amplitude_warning"],
            } for p in info["points"]
        ],
        "combined": _summary_payload(info["combined"]),
        "H_zero": _summary_payload(info.get("H_zero")),
        "H_zero_error": info.get("H_zero_error"),
        "H_free": _summary_payload(info.get("H_free")),
        "H_free_error": info.get("H_free_error"),
        "phase": _summary_payload(info["phase"]),
        "amplitude": _summary_payload(info["amplitude"]),
        "reference": _summary_payload(info["reference"]),
        "reference_phase_system_deg": (
            info["reference"].get("phase_system_deg")
            if info["reference"] else PHASE_SYSTEM_DEG),
        "crosscheck_final": info["crosscheck_final"],
        "crosscheck_final_warning": info["crosscheck_final_warning"],
        "temperature_limit": info["temperature_limit"],
        "failures": list(info["failures"]),
        "warnings": list(info["warnings"]),
        "passed": bool(info["passed"]),
        "free": list(info["free"]),
        "curvature_z": info["curvature_z"],
    }


def format_methods_report(info):
    """把 fit_methods 的结果排成可读、可存的中文报告。"""
    points = info["points"]
    combined = info["combined"]
    phase = info["phase"]
    amplitude = info["amplitude"]
    lines = []
    lines.append("频点 %d 个：周期 %s s" % (
        len(points), ", ".join(f"{p['period']:g}" for p in points)))
    lines.append("")
    lines.append("【每次必给对照：H=0（绝热近似）与 H 自由拟合】")
    lines.append("（A）H=0（固定）：")
    if info.get("H_zero"):
        lines.extend("  " + line for line in _format_method_summary(
            info["H_zero"]))
        if "tau" in info["H_zero"]["free"]:
            lines.append("  τ差 = %.4f ± %.4f s（拟合）" % (
                info["H_zero"]["values"].get("tau", 0.0),
                info["H_zero"]["sigma"].get("tau", 0.0)))
        else:
            lines.append("  τ差 = %.4f s（固定）" % (
                info["H_zero"]["values"].get("tau", 0.0)))
    else:
        lines.append("  " + (info.get("H_zero_error") or "无法拟合"))
    lines.append("（B）H 自由：")
    if info.get("H_free"):
        lines.extend("  " + line for line in _format_method_summary(
            info["H_free"]))
        lines.append("  H = %.2f ± %.2f m⁻²（拟合）" % (
            info["H_free"]["values"].get("H", 0.0),
            info["H_free"]["sigma"].get("H", 0.0)))
    else:
        lines.append("  " + (info.get("H_free_error") or "无法拟合"))
    lines.append("")
    lines.append("【综合联合拟合（保留的原结果；对数幅值与相位联合加权）】")
    lines.append("  自由参数：%s    χ²/dof = %.2f    条件数 %.1e" % (
        ", ".join(combined["free"]), combined["chi2"], combined["condition"]))
    if "H" not in combined["free"]:
        lines.append("  注：H 固定为 0（等效冷侧绝热）；≥3 个频点才会放开 H")
    lines.append("  L = %.2f ± %.2f mm（实测输入，不参与拟合）" % (
        info["L_m"] * 1000, info["dL_mm"]))
    values, sigma = combined["values"], combined["sigma"]
    if "tau" in combined["free"]:
        lines.append("  τ差 = %.4f ± %.4f s（拟合）" % (
            values.get("tau", 0.0), sigma.get("tau", 0.0)))
    else:
        lines.append("  τ差 = %.4f s（固定）" % values.get("tau", 0.0))
    if "H" in combined["free"]:
        lines.append("  H = %.2f ± %.2f m⁻²（拟合）" % (
            values.get("H", 0.0), sigma.get("H", 0.0)))
    else:
        lines.append("  H = %.2f m⁻²（固定）" % values.get("H", 0.0))
    lines.extend(_format_method_summary(combined))
    if info["curvature_z"] is not None:
        lines.append("  残差曲率 z = %.2f%s" % (
            info["curvature_z"], "（通过）" if info["curvature_z"] <= 3 else "（超限）"))
    else:
        lines.append("  残差曲率：频点少于 5 个，未做该检验")
    lines.append("")
    lines.append("【单频反演：相位法 / 幅值法（1/cosh，不拟合τ/H）】")
    for row in points:
        flag = "  ← 双路偏差>5%（判废）" if row["crosscheck_warning"] else ""
        lines.append(
            "  T=%gs：相位滞后 %.2f°，幅值比 %.4f；α相位=%.4e，"
            "α幅值=%.4e，偏差 %.2f%%%s" % (
                row["period"], row["lag_deg"], row["amplitude_ratio"],
                row["alpha_phase"], row["alpha_amplitude"],
                row["crosscheck"] * 100, flag))
    lines.append("")
    lines.append("【最终相位法联合拟合（α自由；τ/H固定为综合拟合值）】")
    lines.extend(_format_method_summary(phase))
    lines.append("【最终幅值法联合拟合（α自由；τ/H固定为综合拟合值）】")
    lines.extend(_format_method_summary(amplitude))
    if np.isfinite(info["crosscheck_final"]):
        lines.append("  联合拟合双路偏差 = %.2f%%%s" % (
            info["crosscheck_final"] * 100,
            "  ← >5%（判废）" if info["crosscheck_final_warning"] else ""))
    else:
        lines.append("  联合拟合双路偏差：无法计算")
    lines.append("")
    lines.append("【加热端温度振幅检测（限值 %.0f °C；仅警告，不中止）】" % (
        info["temperature_limit"]))
    measured = [row for row in points if np.isfinite(row["hot_amplitude"])]
    if measured:
        for row in measured:
            mark = "  ← 超过限值（警告）" if row["hot_amplitude_warning"] else ""
            lines.append("  T=%gs：%.2f °C%s" % (
                row["period"], row["hot_amplitude"], mark))
    else:
        lines.append("  当前结果未记录加热端温度振幅")
    lines.append("")
    reference = info.get("reference")
    if reference:
        lines.append("【参考扩展不确定度（供参考，不替换上面结果）】")
        lines.append("  已纳入：现有统计、dL、ρ 0.5%%、cp 1%%、相位系统项 %.1f°"
                     % reference.get("phase_system_deg", PHASE_SYSTEM_DEG))
        lines.extend(_format_method_summary(reference))
        not_included = ["标定链系统偏差", "传感器/采集链校准"]
        if "H" not in combined["free"]:
            not_included.insert(0, "未绝热侧壁项")
        lines.append("  未纳入：" + "、".join(not_included)
                     + "；端面对流/径向项按方案量级忽略。")
    else:
        lines.append("【参考扩展不确定度】计算失败，见警告。")
    lines.append("")
    if info["warnings"]:
        lines.append("警告：" + "；".join(info["warnings"]))
    if info["failures"]:
        lines.append("判废：" + "；".join(info["failures"]))
    else:
        lines.append("判定：通过")
        if info["warnings"]:
            lines.append("（温度振幅等警告不阻断保存，原数据仍保留。）")
    for name in info["combined"].get("at_boundary", []):
        lines.append("注：综合拟合参数 %s 收敛到 0（边界解）。" % name)
    if info["combined"].get("at_boundary") and "H" in info["combined"]["free"]:
        lines.append("注：H 的边界解按等效冷侧绝热处理。")
    return "\n".join(lines)


def analyse_points_details(points, rho, cp, free=None, start=None, dL=0.5):
    """返回 (结构化分析, 报告文本)；界面和历史页共用。"""
    info = fit_methods(points, rho, cp, free, start, dL=dL)
    return info, format_methods_report(info)


def analyse_points(points, rho, cp, free=None, start=None, dL=0.5):
    """多频点联合拟合，返回 (α, k) 并打印完整结果。

    L 不参与拟合（与 α 严格简并），只按实测值输入；dL 是其不确定度(mm)，
    只进入误差预算：α = (L/s)² ⇒ σα/α = 2·σL/L。
    """
    info, report = analyse_points_details(points, rho, cp, free, start, dL=dL)
    print(report)
    return info["combined"]["alpha"], info["combined"]["k"]


def default_free(n):
    """按频点数选自由参数：观测量 = 2n，参数不可超过观测量。

    L 永远不参与拟合——它与 α 严格简并（见模块说明）。
    """
    if n >= 3:
        return ["alpha", "tau", "H"]
    if n == 2:
        return ["alpha", "tau"]
    return ["alpha"]


# ------------------------------------------------------------------ 自测
def _synthetic(alpha, period, length, tau, loss, amp, sigma, rng, quant=0.01,
               cycles=40, fs=5.0, phase0=0.0):
    t = np.arange(0, cycles * period, 1 / fs)
    transfer = model_ratio(period, alpha, length, tau, loss)
    excitation = np.exp(1j * (2 * np.pi * t / period + phase0))
    hot = 25 + amp * excitation.real
    cold = 25 + amp * (transfer * excitation).real
    hot = np.round((hot + rng.normal(0, sigma, t.size)) / quant) * quant
    cold = np.round((cold + rng.normal(0, sigma, t.size)) / quant) * quant
    return t, hot, cold


def _make_points(alpha, periods, length, tau, loss, rng, sigma=0.02, amp=5.0):
    points = []
    for period in periods:
        t, hot, cold = _synthetic(alpha, period, length, tau, loss, amp, sigma, rng)
        t, hot, cold = trim(t, hot, cold, period, 5)
        value, s_log, s_phase = point_stats(t, hot, cold, period)
        points.append(dict(period=float(period), ratio=value,
                           s_log=s_log, s_phase=s_phase))
    return points


def selftest():
    import contextlib
    import io

    rng = np.random.default_rng(0)
    quiet = lambda: contextlib.redirect_stdout(io.StringIO())

    for name, alpha_true, period in [("铜", 1.15e-4, 30), ("不锈钢", 4.1e-6, 600)]:
        frequency, length_m = 1 / period, 0.045
        t = np.arange(0, 45 * period, period / 200)
        transfer = 1 / np.cosh((1 + 1j) * length_m * np.sqrt(np.pi * frequency / alpha_true))
        excitation = np.exp(2j * np.pi * frequency * t)
        hot = 25 + 5 * excitation.real + rng.normal(0, 0.02, t.size)
        cold = 25 + 5 * (transfer * excitation).real + rng.normal(0, 0.02, t.size)
        print(f"--- {name} 单频点 真值 α={alpha_true:.4e}")
        with quiet():
            alpha_p, alpha_a = analyse(t, hot, cold, period, length_m, 8960, 385)
        assert abs(alpha_p / alpha_true - 1) < 0.005, (alpha_p, alpha_true)
        assert abs(alpha_a / alpha_true - 1) < 0.005
        print(f"    相位法偏差 {(alpha_p/alpha_true-1)*100:+.3f}%   "
              f"幅值法偏差 {(alpha_a/alpha_true-1)*100:+.3f}%  OK")

    # 多频点联合拟合：L 按实测值给定，拟合 τ 和 H；初猜故意给错
    cases = [
        ("铜",   1.15e-4, [20, 30, 45], 0.0450, 0.10, 0.0),
        ("不锈钢", 4.10e-6, [300, 450, 600, 800], 0.0450, 0.10, 200.0),
    ]
    for name, alpha_true, periods, length, tau_true, loss_true in cases:
        points = _make_points(alpha_true, periods, length, tau_true, loss_true, rng)
        # 故意给错的初值：α 偏 5%、τ 给 0、H 给物理量级的 1/4
        start = dict(alpha=alpha_true * 1.05, L=length, tau=0.0,
                     H=initial_loss(alpha_true, 8960, 385) / 4)
        with quiet():
            result = fit_points(points, default_free(len(periods)), start)
        v = result["values"]
        print(f"--- {name} 多频点 {len(periods)} 个 真值 α={alpha_true:.4e} "
              f"τ={tau_true}s H={loss_true}")
        print(f"    α  = {v['alpha']:.4e} ({(v['alpha']/alpha_true-1)*100:+.2f}%)")
        print(f"    τ  = {v['tau']:.3f} s     (真值 {tau_true})")
        if "H" in result["free"]:
            print(f"    H  = {v['H']:.1f} m⁻² (真值 {loss_true})")
        assert abs(v["alpha"] / alpha_true - 1) < 0.01, v
        assert abs(v["tau"] - tau_true) < 0.03, v

    # 回归保护：确认 α 与 L 确实不可分（若将来有人"优化"掉这个性质会立刻失败）
    r1 = model_ratio(30, 1.15e-4, 0.045, tau=0.1)
    r2 = model_ratio(30, 1.15e-4 * 1.21, 0.045 * 1.1, tau=0.1)
    assert abs(r1 - r2) < 1e-12, "α 与 L 的简并性失效，检查模型是否被改动"
    print("--- 简并性回归：α=1.21α', L=1.1L' 时模型完全相同（符合预期）")

    print("自测通过")


# ------------------------------------------------------------------ 入口
def main(argv=None):
    parser = argparse.ArgumentParser(description="动态法（背面相位法）反演")
    parser.add_argument("csv", nargs="?", help="单频点 CSV")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--point", action="append", default=[], metavar="CSV:PERIOD",
                        help="多频点：CSV 路径与该点的加热周期，可重复")
    parser.add_argument("--period", type=float, help="单频点周期 s")
    parser.add_argument("--L", type=float, help="传感器间距 mm")
    parser.add_argument("--rho", type=float)
    parser.add_argument("--cp", type=float)
    parser.add_argument("--tau", type=float, default=0.0, help="时间常数差初值 s")
    parser.add_argument("--H", type=float, default=None,
                        help="侧壁损耗 m⁻²；不给则参与拟合时用物理量级起步、不拟合时取 0")
    parser.add_argument("--dL", type=float, default=0.5,
                        help="传感器间距的不确定度 mm（只进预算，不参与拟合）")
    parser.add_argument("--fit", help="多频点自由参数，如 alpha,tau,H（L 不可拟合）")
    parser.add_argument("--zero")
    parser.add_argument("--skip", type=int, default=5)
    args = parser.parse_args(argv)

    if args.selftest:
        selftest()
        return 0

    if args.point:
        if args.rho is None or args.cp is None:
            parser.error("多频点模式需要 --rho 与 --cp")
        points = []
        for spec in args.point:
            path, _, period = spec.rpartition(":")
            if not path or not period:
                parser.error(f"--point 需要 CSV:PERIOD 形式，实际为 {spec!r}")
            period = float(period)
            t, hot, cold = trim(*load(path), period, args.skip)
            if cycle_count(t, period) < 4:
                raise SystemExit(f"{path}: 稳态周期数太少（至少 4 个周期）")
            value, s_log, s_phase = point_stats(t, hot, cold, period)
            points.append(dict(
                period=period, ratio=value, s_log=s_log, s_phase=s_phase,
                hot_amplitude=fundamental_amplitude(t, hot, 1 / period)))
        points.sort(key=lambda p: p["period"])
        free = [n.strip() for n in args.fit.split(",")] if args.fit else None
        if free:
            if "L" in free:
                parser.error("L 与 α 严格简并（模型只依赖 L/√α），无法由相位法拟合；"
                             "请用 --L 输入实测间距，用 --dL 给出其不确定度")
            unknown = [n for n in free if n not in FITTABLE]
            if unknown:
                parser.error(f"未知参数 {unknown}，可选 alpha/tau/H")
            if len(points) * 2 < len(free):
                parser.error(f"{len(points)} 个频点只有 {2*len(points)} 个观测量，"
                             f"不足以同时拟合 {len(free)} 个参数")
        if len(points) == 1 and not free:
            parser.error("多频点模式至少给 2 个 --point（单频点请用 csv/--period）")
        start = dict(alpha=None, L=(args.L / 1000) if args.L else 0.045,
                     tau=args.tau, H=args.H)
        analyse_points(points, args.rho, args.cp, free, start, dL=args.dL)
        return 0

    if None in (args.csv, args.period, args.L, args.rho, args.cp):
        parser.error("缺参数：csv --period --L --rho --cp（或用 --point 走多频点）")
    R0 = ratio(*load(args.zero), 1 / args.period) if args.zero else 1
    analyse(*load(args.csv), args.period, args.L / 1000, args.rho, args.cp,
            args.skip, R0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
