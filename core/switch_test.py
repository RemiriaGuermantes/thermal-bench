"""热开关整体测量的计算模型（与棒材动态法完全独立）。

物理对象：完整热开关组件。把冷端视为一个集中热容节点：

    C · dTc/dt = G · (Th − Tc) − K · (Tc − Ta) + Q

  C   冷端有效热容 (J/K)
  G   热开关两端等效热导 (W/K)   ← 本模块要测的量
  K   冷端对环境的漏热系数 (W/K)
  Q   外部注入到冷端的热功率 (W)，冷端热容法标定时用到
  Ta  环境温度

注意：棒材动态法的 1/cosh(qL) 传递函数**不能**套用到整体测量，
两者的边界条件不同。这里是独立模型。

C 的处理：本模块不把 C 当已知常数。要么由用户给出并附来源与不确定度
（fit_conductance 的 capacity_sigma），要么用注入已知功率的标定实验
先测出来（calibrate_capacity）。未标定就拟合时，结果里会带警告。
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

FS = 5.0          # 默认采样率，仅用于缺省标准差


def _integrate(y, t):
    """梯形积分，返回与 y 等长的累计积分（首元素为 0）。"""
    if len(t) < 2:
        return np.zeros_like(y)
    return np.r_[0.0, np.cumsum((y[1:] + y[:-1]) / 2 * np.diff(t))]


@dataclass
class SwitchResult:
    """一次整体测量的拟合结果。"""
    conductance: float = float("nan")       # G0（未附不确定度的估计值）, W/K
    leak: float = float("nan")              # K0（未附不确定度的估计值）, W/K
    capacity: float = float("nan")          # 使用的 C, J/K
    sigma_g: float = float("nan")           # G 的合成标准不确定度（含 C）
    sigma_k: float = float("nan")           # K 的合成标准不确定度（含 C）
    sigma_g_fit: float = float("nan")       # 仅回归（C 固定）的 G 不确定度
    sigma_g_capacity: float = float("nan")  # 仅 C 的 σC 传入 G 的部分
    sigma_g_combined: float = float("nan")  # 回归 + C 的合成标准不确定度
    sigma_g_expanded: float = float("nan")  # k=2 的扩展不确定度（仅当前可量化分量）
    sigma_k_fit: float = float("nan")
    sigma_k_capacity: float = float("nan")
    sigma_k_combined: float = float("nan")
    sigma_k_expanded: float = float("nan")
    residual_dw: float = float("nan")       # 残差的 Durbin-Watson 统计量
    missing_ambient: int = 0                # 因环境温度缺测而剔除的行数
    r2: float = float("nan")
    condition: float = float("nan")
    residual: np.ndarray = field(default_factory=lambda: np.zeros(0))
    warnings: list = field(default_factory=list)
    label: str = ""

    @property
    def ok(self):
        return np.isfinite(self.conductance) and self.conductance > 0


def _identifiability(x1, x2, names):
    """两个回帰量的共线性检查：接近共线时 G 与 K 无法分开。"""
    design = np.c_[x1, x2]
    try:
        condition = float(np.linalg.cond(design))
    except np.linalg.LinAlgError:
        condition = float("inf")
    corr = 0.0
    if np.std(x1) > 0 and np.std(x2) > 0:
        corr = float(np.corrcoef(x1, x2)[0, 1])
    return condition, corr


def fit_conductance(t, th, tc, ta, capacity, capacity_sigma=None, label=""):
    """由冷端热容方程反演 G 与 K（无外部注入热时 Q=0）。

    要求：这段时间内 TEC 不对冷端额外注入热量，冷端只经由热开关
    与加热端交换、并向环境漏热。
    """
    t = np.asarray(t, float)
    th = np.asarray(th, float)
    tc = np.asarray(tc, float)
    ta = np.asarray(ta, float)
    required = np.isfinite(t) & np.isfinite(th) & np.isfinite(tc)
    missing_ambient = int(np.count_nonzero(required & ~np.isfinite(ta)))
    keep = required & np.isfinite(ta)
    t, th, tc, ta = t[keep], th[keep], tc[keep], ta[keep]
    warnings = []
    if missing_ambient:
        warnings.append(
            f"环境温度有 {missing_ambient} 行缺测，已从拟合中剔除；K 的漏热项受影响")
    if len(t) < 30:
        if missing_ambient:
            raise ValueError(
                f"有效数据点太少（环境温度缺测 {missing_ambient} 行），至少需要 30 点")
        raise ValueError("有效数据点太少，至少需要 30 点")

    x1 = _integrate(th - tc, t)[1:]          # ∫(Th−Tc)dt
    x2 = _integrate(tc - ta, t)[1:]          # ∫(Tc−Ta)dt
    y = (tc - tc[0])[1:]                     # Tc − Tc0

    condition, corr = _identifiability(x1, x2, ("G", "K"))
    if condition > 1e4 or abs(corr) > 0.995:
        warnings.append(f"两回归量高度共线（相关 {corr:.3f}，条件数 {condition:.1e}），"
                        "G 与 K 难以分开；建议增大热开关两端温差或延长低漏热工况")

    design = np.c_[x1, x2, np.ones_like(x1)]
    coefficients, *_ = np.linalg.lstsq(design, y, rcond=None)
    g, k = float(coefficients[0]), float(coefficients[1])
    # y = (G/C)∫(Th−Tc) − (K/C)∫(Tc−Ta)，故 K = −k·C
    leak = -k * capacity
    residual = y - design @ coefficients
    ss_res = float(residual @ residual)
    ss_tot = float(((y - y.mean()) ** 2).sum()) or 1.0
    r2 = 1 - ss_res / ss_tot

    # 残差自相关诊断：y、x1、x2 都是积分量，普通最小二乘假设残差独立
    # 未必成立；DW 明显小于 2 时只作诚实提示，当前不擅自改数值。
    if ss_res > 0 and len(residual) > 2:
        dw = float(np.sum(np.diff(residual) ** 2) / ss_res)
    else:
        dw = float("nan")
    if np.isfinite(dw) and dw < 1.5:
        warnings.append(
            f"残差存在正自相关（Durbin-Watson={dw:.2f}）；当前回归标准误按照普通"
            "最小二乘计算，可能低估不确定度，且尚未做自相关修正")

    dof = max(len(y) - 3, 1)
    variance = ss_res / dof
    try:
        covariance = np.linalg.inv(design.T @ design) * variance
        sigma_g_coef = float(np.sqrt(max(covariance[0, 0], 0.0)))
        sigma_k_coef = float(np.sqrt(max(covariance[1, 1], 0.0)))
    except np.linalg.LinAlgError:
        sigma_g_coef = sigma_k_coef = float("nan")
        warnings.append("设计矩阵奇异，无法给出参数不确定度")

    g_extent = np.ptp(tc)
    if g_extent < 0.5:
        warnings.append(f"冷端温度变化只有 {g_extent:.2f} K，信噪比偏低")
    if np.ptp(th - tc) < 1.0:
        warnings.append("热开关两端温差长期小于 1 K，G 的估计会很不可靠")

    if capacity_sigma is None:
        warnings.append(
            f"有效热容 C = {capacity:g} J/K 按照已知常数使用，但未提供其不确定度；"
            "G 会根据 C 成比例偏移，必须先标定或用已知来源的 C")
        capacity_sigma = 0.0

    # 回归系数 g、k 的单位是 1/s，乘 C 才是 W/K；C 的相对不确定度
    # 也必须在 W/K 的量级上相加，不能只乘在系数上。
    # 注意：估计值本身不变，加入不确定度只改变误差表达。
    sigma_g_fit = float(abs(capacity) * sigma_g_coef)
    sigma_g_capacity = float(abs(g) * capacity_sigma)
    sigma_g_combined = float(np.hypot(sigma_g_fit, sigma_g_capacity))
    sigma_g_expanded = 2.0 * sigma_g_combined
    sigma_k_fit = float(abs(capacity) * sigma_k_coef)
    sigma_k_capacity = float(abs(k) * capacity_sigma)
    sigma_k_combined = float(np.hypot(sigma_k_fit, sigma_k_capacity))
    sigma_k_expanded = 2.0 * sigma_k_combined
    return SwitchResult(
        conductance=g * capacity,
        leak=leak,
        capacity=capacity,
        sigma_g=sigma_g_combined,
        sigma_k=sigma_k_combined,
        sigma_g_fit=sigma_g_fit,
        sigma_g_capacity=sigma_g_capacity,
        sigma_g_combined=sigma_g_combined,
        sigma_g_expanded=sigma_g_expanded,
        sigma_k_fit=sigma_k_fit,
        sigma_k_capacity=sigma_k_capacity,
        sigma_k_combined=sigma_k_combined,
        sigma_k_expanded=sigma_k_expanded,
        residual_dw=dw,
        missing_ambient=missing_ambient,
        r2=r2,
        condition=condition,
        residual=residual,
        warnings=warnings,
        label=label,
    )


def calibrate_capacity(t, tc, ta, power):
    """用已知注入功率标定冷端有效热容 C 与漏热 K。

    模型：C dTc/dt = Q(t) − K (Tc − Ta)
    积分：Tc − Tc0 = (1/C)∫Q dt − (K/C)∫(Tc−Ta) dt

    返回 (C, K, sigma_C, sigma_K, r2, warnings)。
    """
    t = np.asarray(t, float)
    tc = np.asarray(tc, float)
    ta = np.asarray(ta, float)
    power = np.asarray(power, float)
    keep = np.isfinite(t) & np.isfinite(tc) & np.isfinite(ta) & np.isfinite(power)
    t, tc, ta, power = t[keep], tc[keep], ta[keep], power[keep]
    warnings = []
    if len(t) < 30:
        raise ValueError("标定数据点太少，至少需要 30 点")
    if np.ptp(power) <= 0:
        raise ValueError("注入功率没有变化，无法标定热容")

    x1 = _integrate(power, t)[1:]
    x2 = _integrate(tc - ta, t)[1:]
    y = (tc - tc[0])[1:]
    design = np.c_[x1, x2]
    coefficients, *_ = np.linalg.lstsq(design, y, rcond=None)
    a, b = float(coefficients[0]), float(coefficients[1])
    if a <= 0:
        raise ValueError("拟合得到的 1/C 非正，检查功率符号或温度记录")
    capacity = 1.0 / a
    leak = -b * capacity

    residual = y - design @ coefficients
    ss_res = float(residual @ residual)
    ss_tot = float(((y - y.mean()) ** 2).sum()) or 1.0
    r2 = 1 - ss_res / ss_tot
    dof = max(len(y) - 2, 1)
    try:
        covariance = np.linalg.inv(design.T @ design) * (ss_res / dof)
        sigma_a = float(np.sqrt(max(covariance[0, 0], 0.0)))
        sigma_capacity = sigma_a / a ** 2
        sigma_leak = float(np.sqrt(max(covariance[1, 1], 0.0))) * capacity
    except np.linalg.LinAlgError:
        sigma_capacity = sigma_leak = float("nan")
        warnings.append("标定矩阵奇异，C 的不确定度不可用")
    if ss_res / ss_tot > 0.2:
        warnings.append("标定拟合残差偏大，C 可能不可靠（检查绝热与功率测量）")
    return capacity, leak, sigma_capacity, sigma_leak, r2, warnings



