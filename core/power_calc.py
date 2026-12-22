"""根据样品参数和当前电流源能力估算建议电流。

这是一条**建议值**，不是闭环控制，也不保证由它推算出的温度振幅一定
落在目标附近。模型假设：

* 棒材长 L、直径 10 mm，冷端绝热；
* TEC 的基波泵热 Q1 = K_TEC * g_wave * I_peak；
* 样品加热端对热流的基波响应为有限长棒的导热阻抗
  Z = 1 / (k A q tanh(q L))，q = sqrt(i 2π / (α T))；
* 用 1/cosh(qL) 的冷端/加热端比模型做的是反演，这里需要的是加热端绝对温幅，
  所以使用同样的有限长棒但换成加热端热流边界。

方波 50% 的基波幅值是峰值的 4/π；正弦为峰值本身。建议值只作为
实验起点，最终以实测加热端温幅为准。
"""
from __future__ import annotations

import math

import numpy as np


DEFAULT_DIAMETER_M = 0.010


def thermal_impedance(alpha, rho, cp, length_m, period, diameter_m=DEFAULT_DIAMETER_M):
    """返回有限长棒加热端对基波热流的导热阻抗模 |Z|（K/W）。"""
    alpha = float(alpha)
    rho = float(rho)
    cp = float(cp)
    length_m = float(length_m)
    period = float(period)
    diameter_m = float(diameter_m)
    if not (alpha > 0 and rho > 0 and cp > 0 and length_m > 0 and period > 0
            and diameter_m > 0):
        raise ValueError("热物性、长度、周期和直径都必须为正数")
    k = alpha * rho * cp
    area = math.pi * diameter_m ** 2 / 4.0
    omega = 2.0 * math.pi / period
    q = np.sqrt(1j * omega / alpha)
    impedance = 1.0 / (k * area * q * np.tanh(q * length_m))
    return float(abs(impedance))


def waveform_factor(waveform):
    if waveform == "square":
        return 4.0 / math.pi
    if waveform == "sine":
        return 1.0
    raise ValueError(f"未知波形：{waveform}")


def suggest_current(*, alpha, rho, cp, length_m, period, target_amplitude,
                    tec_coeff, waveform="square", offset=0.0,
                    diameter_m=DEFAULT_DIAMETER_M, max_current=None,
                    min_current=None, waveforms=None):
    """估算达到目标加热端基波温幅所需的峰值电流（单位 A）。

    返回 dict：
      current      建议峰值电流 A（已限幅到当前电路的电流与偏置允许范围）
      raw_current  未限幅的计算值 A
      capped       是否被最大电流 / 偏置上限截断
      impedance    |Z| K/W
      k            由 α ρ cp 算出的热导率 W/(m·K)
    """
    target = float(target_amplitude)
    tec_coeff = float(tec_coeff)
    offset = float(offset)
    if max_current is None:
        raise ValueError("必须提供当前电源的最大电流")
    limit_current = float(max_current)
    min_limit = (float(min_current) if min_current is not None
                 else -limit_current)
    if waveforms is not None and waveform not in waveforms:
        raise ValueError(f"当前电源不支持 {waveform} 波形")
    if not (target > 0 and tec_coeff > 0):
        raise ValueError("目标温幅和泵热系数都必须为正数")
    if min_limit >= limit_current:
        raise ValueError("当前电源的电流范围无效")
    if offset >= limit_current or offset <= min_limit:
        raise ValueError("偏置必须位于当前电源电流范围内部")
    upper = limit_current - offset
    lower = offset - min_limit
    limit = min(upper, lower)
    if limit <= 0:
        raise ValueError("当前偏置下无法产生正负双向方波")
    impedance = thermal_impedance(
        alpha, rho, cp, length_m, period, diameter_m=diameter_m)
    factor = waveform_factor(waveform) * tec_coeff
    raw_current = target / (impedance * factor)
    current = min(raw_current, limit)
    k = float(alpha) * float(rho) * float(cp)
    return {
        "current": current,
        "raw_current": raw_current,
        "capped": raw_current > limit,
        "impedance": impedance,
        "k": k,
        "limit": limit,
    }
