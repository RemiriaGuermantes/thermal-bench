# 周期热波动态法：数据处理与参数反演

**摘要**　本文说明测热导台（thermal-bench）中周期热波动态法的数据处理算法。对单一样品（模式 A），从一维含侧壁损耗的周期热传导方程出发，给出冷、热端复温度传递函数、传感器一阶滞后的处理、基波提取、多频点加权反演、相位法与幅值法互校以及不确定度传播；对两端动态热导（模式 B），给出以参考热容为尺度、同时估计总热导与漏热的复传递函数模型。文中特别区分可以反演的量与必须独立测量的量：传感器间距 $L$ 不由传递函数反演，传感器共同时间常数在比值中抵消，只有相对时间常数差可辨识；侧壁损耗自由模型至少需要三个不同周期。本文以当前软件实现为对象，提供公式、数值算法、诊断判据和适用边界，不把模拟测试当作实机验收。

**关键词**　周期热波法；动态法；热扩散率；热导率；复传递函数；Levenberg–Marquardt；不确定度

> **English abstract.** This note describes the data-processing chain of the periodic thermal-wave (“dynamic”) method implemented in thermal-bench. For a single rod (Mode A), a one-dimensional harmonic heat-conduction model with side-wall loss yields a complex cold-to-hot temperature transfer function. The note covers first-order sensor-lag treatment, least-squares extraction of the fundamental, multi-frequency weighted inversion, phase/amplitude cross-checks, and uncertainty propagation. For the two-end conductance mode (Mode B), a reference-heat-capacity model separates the path conductance from ambient leakage. Identifiability limits, numerical diagnostics and validity conditions are stated explicitly; the technical note is not a substitute for on-device validation.

## 1. 范围与约定

软件包含两种物理模型，不能互换：

- **模式 A（单一样品）**：一维棒材动态法。输出热扩散率 $\alpha$（m²/s）和由 $k=\alpha\rho c_p$ 得到的热导率 $k$（W/(m·K)）。模型设定加热端在 $x=0$，测温点间距为 $L$，冷端在 $x=L$ 处绝热。
- **模式 B（两端动态热导）**：把样品、接触界面和冷端参考块看成一个总热路，输出有效热导 $G$（W/K）和冷端对环境的漏热 $K$（W/K）。这里 $G$ 不是材料热导率 $k$。

主要符号如下。复量用波浪号或 $\tilde{\cdot}$ 表示，时间因子约定为 $e^{i\omega t}$。

| 符号 | 含义 | 单位 |
| --- | --- | --- |
| $T(x,t)$ | 温度 | K 或 °C |
| $T_h,T_c,T_a$ | 加热端、冷端、环境温度 | K 或 °C |
| $\tilde T$ | 温度复振幅 | K |
| $\omega=2\pi f$ | 角频率 | rad/s |
| $f=1/T_{\mathrm{period}}$ | 频率（周期 $T_{\mathrm{period}}$ 不写作温度） | Hz |
| $\alpha$ | 热扩散率 | m²/s |
| $k$ | 热导率 | W/(m·K) |
| $\rho,c_p$ | 密度、比热容 | kg/m³, J/(kg·K) |
| $h,P,A,D$ | 侧壁换热系数、周长、截面积、直径 | 各自 SI 单位 |
| $H$ | 侧壁损耗参数，$H=hP/(kA)$ | m⁻² |
| $q$ | 复波数，$q^2=i\omega/\alpha+H$ | m⁻¹ |
| $L$ | 热端到冷端的测温间距 | m |
| $\tau_s$ | 传感器一阶时间常数 | s |
| $\tau$ | 冷、热传感器时间常数差 | s |
| $R$ | 冷端/热端复振幅比 | 1 |
| $C_{\mathrm{ref}}$ | 冷端参考块有效热容 | J/K |
| $G,K$ | 两端总热导、冷端对环境漏热 | W/K |

## 2. 模式 A：周期热波在棒中的传播

### 2.1 控制方程与假设

采用以下理想化条件：

1. 样品是均匀、各向同性、截面均匀的直棒，热物性 $\alpha,k,\rho,c_p$ 在测量温度范围内视为常数；
2. 轴向一维导热，径向导热时间远小于周期，侧面用线性换热系数 $h$ 描述；
3. 无体积热源；周期激励已进入周期稳态；
4. 加热端与冷端传感器测量位置固定，温度场可用复振幅描述；
5. 温度变化足够小，使 $k,h$ 可线性化；软件用加热端温度振幅 15 °C 作为提醒阈值，而不是线性成立的证明。

取 $x$ 轴从加热端指向冷端。一维能量平衡为

$$
\rho c_p\frac{\partial T}{\partial t}
= k\frac{\partial^2 T}{\partial x^2}
-\frac{hP}{A}\left(T-T_\infty\right).
\qquad\text{(1)}
$$

定义热扩散率和侧壁损耗参数

$$
\alpha=\frac{k}{\rho c_p},
\qquad
H=\frac{hP}{kA}=\frac{4h}{kD}\quad(\text{circular cross-section}),
\qquad\text{(2)}
$$

并将周期稳态温度写成 $T(x,t)=T_\infty+\mathrm{Re}[\theta(x)e^{i\omega t}]$。代入式 (1) 得

$$
\frac{d^2\theta}{dx^2}-q^2\theta=0,
\qquad
q^2=\frac{i\omega}{\alpha}+H.
\qquad\text{(3)}
$$

### 2.2 边界条件与冷热端传递函数

加热端固定为 $\theta(0)=\theta_h$，冷端绝热 $\theta'(L)=0$。式 (3) 的通解取双曲函数形式，边界条件给出

$$
\theta(x)=\theta_h
\frac{\cosh\left[q(L-x)\right]}{\cosh(qL)}.
\qquad\text{(4)}
$$

因此传感器位置处的无传感器滞后传递函数为

$$
R_0(\omega)=\frac{\theta_c}{\theta_h}
=\frac{1}{\cosh(qL)}.
\qquad\text{(5)}
$$

这里 $q$ 取实部为正的平方根。当 $H>0$ 时，$qL$ 同时含有 $\sqrt{H}L$ 和 $\sqrt{\omega/\alpha}L$，幅值和相位都偏离绝热解；没有简单的初等函数将 $\alpha$ 直接反解出来，必须使用数值正向模型。

**装样边界条件。** 式 (4)–(5) 的 $\theta'(L)=0$ 要求冷端传感器位于样品的实际绝热末端。若传感器后方还有一段导热样品、或者接了热沉，该边界条件不再成立，拟合出的 H 只能吸收侧壁损耗，不能修正端部热沉；此时即使拟合残差很小，反演出的 $\alpha$ 也可能有系统偏差。装置说明与测量记录中应明确检查这一条件。

### 2.3 传感器一阶滞后

设热端、冷端传感器的温度响应分别满足一阶系统

$$
\tau_h\frac{dT_h^{(s)}}{dt}+T_h^{(s)}=T_h,
\qquad
\tau_c\frac{dT_c^{(s)}}{dt}+T_c^{(s)}=T_c.
\qquad\text{(6)}
$$

在频率 $\omega$ 下，

$$
\frac{\tilde T_{c,s}}{\tilde T_{c}}\frac{\tilde T_{h}}{\tilde T_{h,s}}
=\frac{1+i\omega\tau_h}{1+i\omega\tau_c}.
\qquad\text{(7)}
$$

共同的传感器时间常数会在比值中抵消；一阶差分展开后，低中频段的主导项为

$$
\frac{1+i\omega\tau_h}{1+i\omega\tau_c}
=\frac{1}{1+i\omega(\tau_c-\tau_h)}+\mathcal O(\omega^2\tau^2),
\qquad\text{(8)}
$$

其中 $\tau=\tau_c-\tau_h$。当前反演使用单参数形式

$$
R(\omega;\alpha,\tau,H)
=\frac{1}{\cosh(qL)}\frac{1}{1+i\omega\tau},
\qquad\text{(9)}
$$

即把两个一阶滞后的精确比值近似成一个相对滞后参数 $\tau$。当 $\lvert\omega\tau_s\rvert$ 不可忽略时，式 (9) 是有效参数模型，不应把拟合出的 $\tau$ 解释成某个传感器的绝对时间常数。

### 2.4 $H=0$ 的闭式解、相位法与幅值法

令 $H=0$，则

$$
q=(1+i)\sqrt{\frac{\omega}{2\alpha}}
=(1+i)\sqrt{\frac{\pi f}{\alpha}},
\qquad
x=L\sqrt{\frac{\pi f}{\alpha}}.
\qquad\text{(10)}
$$

于是

$$
R_0=\frac{1}{\cosh\left[(1+i)x\right]},
\qquad
\cosh\left[(1+i)x\right]
=\cosh x\cos x+i\sinh x\sin x.
\qquad\text{(11)}
$$

其幅值和相位满足

$$
|R_0|
=\left[\cosh^2 x\cos^2 x+\sinh^2 x\sin^2 x\right]^{-1/2}
=\sqrt{\frac{2}{\cosh(2x)+\cos(2x)}},
\qquad\text{(12)}
$$

$$
\phi_R=-\arg R_0
=\arg\cosh\left[(1+i)x\right]
=\operatorname{atan2}\left(\sinh x\sin x,\ \cosh x\cos x\right),
\qquad\text{(13)}
$$

其中相位按连续分支展开。热扩散率可以分别从相位或幅值反演：

$$
x_\phi \quad\text{such that}\quad \phi_R(x_\phi)=\phi_{\mathrm{obs}},
\qquad
x_A \quad\text{such that}\quad |R_0(x_A)|=|R_{\mathrm{obs}}|,
\qquad\text{(14)}
$$

$$
\alpha_\phi=\frac{\pi f L^2}{x_\phi^2},
\qquad
\alpha_A=\frac{\pi f L^2}{x_A^2}.
\qquad\text{(15)}
$$

软件的 `invert` 预先计算 $0.05\le x\le 6$ 的 $\operatorname{atan2}$ 与幅值查表，再用线性插值得到 $x_\phi,x_A$。当 $H=0$、传感器滞后可忽略时，两种反演应在统计误差内一致；相位法/幅值法的显著不一致提示模型缺项、传感器增益差、漂移、非线性或周期选择不合适。多频点分析中的单点双法结果（`dual_alpha`）只是诊断，**不是**把 H、τ 都估计出来后的最终反演。

### 2.5 可辨识性：哪些量不能交给拟合

必须把“数据能确定的量”和“必须输入的几何/材料量”分开。

1. **$L$ 不可由传递函数反演。** 对式 (9)，若 $L$ 未知而 $\alpha,H$ 自由，模型只通过两个组合出现：$\displaystyle\frac{L^2}{\alpha}$ 与 $H L^2$（式 16）。当 $H=0$ 时退化为单一组合 $L^2/\alpha$。因此即使增加频率数量，也不能同时唯一确定 $L,\alpha,H$；必须先测 $L$，再把 $\alpha,H$ 作为参数。当前代码把 $L$ 固定在输入值，不把它作为自由参数；$\mathrm dL$ 只进入误差传播。对 $\alpha\propto L^2$，有 $\displaystyle\frac{\sigma_\alpha}{\alpha}=2\frac{\sigma_L}{L}$（仅来自间距项，式 17）。
2. **共同传感器滞后不可辨识。** 式 (7) 中共同因子完全抵消，只有相对差 $\tau$ 影响比值；代码只拟合一个 $\tau$。
3. **$H,\tau$ 需要多频点。** 一个频点的复比值只有两个实数（幅值、相位）。软件按频点数选择参数：1 个频点只拟合 $\alpha$；2 个频点拟合 $\alpha,\tau$；3 个以上才拟合 $\alpha,\tau,H$。H 固定为 0 的绝热近似只用 $\alpha,\tau$（或单频点只用 $\alpha$）。H 自由模型至少要求 3 个不同周期，代码在不足 3 个周期时报告“无法拟合”，不从两个周期强行给出 H。
4. **物理初值。** 代码用 $H_0=4h/(Dk)$（默认 $D=10$ mm、$h=8$ W/(m²·K)）作为 H 的初值；H 以对数参数化，零初值会使 Jacobian 列消失。这里的 $h,D$ 只影响初值，不代表最终反演采用了这些固定值。

## 3. 数据预处理与基波提取

### 3.1 稳态周期与截断

每个周期先丢弃前若干周期，使初始瞬态衰减。设第 $j$ 个测点的周期为 $T_j$，频率 $f_j=1/T_j$。软件只使用丢弃瞬态后的样本；数据不足、周期稳态不成立或温度振幅过大时，后续诊断会给出警告或判定失败。原始数据不因拟合而被改写，重算使用原始 CSV、元数据和重新计算出的独立报告。

### 3.2 基波的最小二乘估计

对单通道温度序列 $y(t)$，在频率 $\omega$ 下用以下设计矩阵做线性最小二乘：

$$
y(t)
=a_0+a_1 t
+A_c\cos(\omega t)+A_s\sin(\omega t)
+B_c\cos(2\omega t)+B_s\sin(2\omega t)
+\text{optional ambient term}.
\qquad\text{(18)}
$$

与时间无关的偏移、线性漂移、基波和二次谐波同时进入回归。基波复系数定义为

$$
c=A_c-iA_s,
\qquad
y_{\text{fund}}(t)=\mathrm{Re}\left[c\,e^{i\omega t}\right].
\qquad\text{(19)}
$$

软件取

$$
R_{\mathrm{obs}}
=\frac{c_{\mathrm{cold}}}{c_{\mathrm{hot}}}.
\qquad\text{(20)}
$$

之所以显式加入 $2\omega$ 项，是因为温度到阻值/数字量的转换、热源的轻微非正弦以及热系统非线性可能在二次谐波处产生分量；若不投影掉，它会通过有限周期、非整数周期或相位误差泄漏到基波估计。线性时间项用于吸收缓慢漂移；环境项默认关闭。显式加入二次谐波不是对任意高次谐波的完整消除，采样窗、周期整数化和非线性仍需要检查。

### 3.3 可选环境漂移项

若用户启用环境漂移校正，代码取同一原始环境通道，去掉其常数项和线性时间项后把残差作为附加回归列。也就是说，它不把环境通道本身当作与基波正交的“干净”参考，而是保留环境序列中可能慢变到基波频段的部分，让回归同时估计。原始环境数据、原始测量点和最终展示点都不被改写；启用与未启用的结果在元数据和报告中注明。环境项与基波/二次谐波可能相关，启用后应检查条件数和结果变化，不能把环境回归当作无代价的完美去除。

### 3.4 频点内重复性与权重

对每个周期测点，软件把有效样本按时间顺序等分为 4 个连续块，分别重复估计 $R$，然后计算

$$
\sigma_{\ln \lvert R\rvert}
=\frac{1}{\sqrt{4}}\operatorname{std}\left(\ln|R_b|\right),
\qquad
\sigma_{\phi}
=\frac{1}{\sqrt{4}}\operatorname{std}\left(\arg R_b\right),
\qquad\text{(21)}
$$

并设置幅值、相位噪声下限（约 $10^{-3}$ 和 $0.01^\circ$），防止“过于干净”的有限样本把权重推到无穷大。分块估计假设块间独立同分布；实际上相邻块的漂移、残余瞬态和自相关可能相关，因此这些 $\sigma$ 是重复性尺度，不是完整的系统误差预算。

## 4. 多频点联合反演

### 4.1 加权残差与目标函数

对第 $j$ 个频点，观测为复比值 $r_j$，模型为 $R_m(\omega_j;\eta)$，其中模式 A 的参数向量典型为 $\eta=(\alpha,\tau,H)$，拟合子集由频点数决定。软件在幅值对数域和相位域计算无量纲残差：

$$
e_{\ln,j}
=\frac{\ln|R_m(\omega_j)|-\ln|r_j|}{\sigma_{\ln \lvert R\rvert,j}},
\qquad
e_{\phi,j}
=\frac{\arg\left(R_m(\omega_j)/r_j\right)}{\sigma_{\phi,j}}.
\qquad\text{(22)}
$$

相位用 `atan2` 的主值表示模型/观测的相位差；幅值比接近 1 时以对数形式保持相对误差的对称性。目标函数

$$
\chi^2(\eta)
=\sum_j\left(e_{\ln,j}^2+e_{\phi,j}^2\right)
\qquad\text{(23)}
$$

以 $2N$ 个实数观测为基础（$N$ 个周期，每个周期给出幅值和相位）。参数自由度

$$
\nu=2N-p,
\qquad\text{(24)}
$$

其中 $p$ 为当前拟合的自由参数个数；软件报告 $\chi^2/\nu$。将相位和幅值按 $\sigma$ 归一化，意味着不同频点的噪声先验直接决定权重。

### 4.2 参数化与 Levenberg–Marquardt

数值优化在归一化参数空间进行：$\alpha,H$ 用对数参数以避免其数量级差异和保持正值；$\tau$ 用带符号的线性参数。正参数可写为

$$
\alpha=\alpha_{\mathrm{scale}}e^{u_\alpha},
\qquad
H=H_{\mathrm{scale}}e^{u_H},
\qquad\text{(25)}
$$

其中尺度约为 $\alpha_{\mathrm{scale}}=10^{-4}\,\mathrm{m^2/s}$、$H_{\mathrm{scale}}=100\,\mathrm{m^{-2}}$。给定参数下，软件用数值差分形成 Jacobian，按带阻尼的正规方程迭代：

$$
\left(J^{(k)T}J^{(k)}
+\lambda_k\operatorname{diag}(\operatorname{diag}(J^{(k)T}J^{(k)})+\epsilon)\right)
\Delta u^{(k)}
=-J^{(k)T}e^{(k)},
\qquad\text{(26)}
$$

接受使目标下降的步长并减小阻尼，否则增大阻尼重试。收敛要求步长相对参数足够小。由于模型是复双曲函数，H 或 $\tau$ 过大时可能出现溢出或非物理解；代码在产生非有限模型时返回拒绝，不把失败的迭代当成结果。

### 4.3 拟合变体与相位/幅值互校

每次分析同时产生以下结果：

1. **综合拟合（combined）**：同时使用 $\ln\lvert R\rvert$ 和相位。默认自由参数按频点数选择：$N=1$ 仅 $\alpha$；$N=2$ 为 $\alpha,\tau$；$N\ge3$ 为 $\alpha,\tau,H$。$L$ 始终不是自由参数。
2. **H=0 对照**：固定 $H=0$，拟合 $\alpha$ 和（当 $N\ge2$）$\tau$。用于判断侧壁损耗是否显著；结果与 H 自由结果并列，不自动择一。
3. **H 自由对照**：至少 3 个不同周期，拟合 $\alpha,\tau,H$；不足时返回明确的不可拟合原因。
4. **相位法与幅值法联合拟合**：分别只用相位残差或只用幅值对数残差拟合 $\alpha$，而把综合拟合得到的 $\tau,H$ 固定。这样每种方法每个频点只贡献一个实观测量，避免用相同频点同时拟合三个参数造成的虚假精度。两种方法的结果比值超过 5% 时给出警告。
5. **单点 H=0 反演**：用式 (14)–(15) 分别给出每点的 $\alpha_\phi,\alpha_A$ 与偏差，作为模型检查，不替代多频点估计。

判定与警告信息分开：秩亏、条件数过大、$\chi^2/\nu>4$、残差弯曲显著、相位滞后超过 180°、幅值比小于 0.05、相位/幅值偏差超过 5% 等会把结果标为失败或警告；H 收敛到 0 边界时会提示“等效绝热”，不强行报一个负数或非零 H。$H=0$ 与 H 自由两个模型都应报告，而不是只在两者中选择“更好看”的一个。

### 4.4 残差弯曲与参数可辨识性

除 $\chi^2$ 外，软件把相位残差对频率 $f$ 做二次多项式拟合，计算二次项与标准误的比值：

$$
z=\frac{|c_2|}{\operatorname{se}(c_2)}.
\qquad\text{(27)}
$$

当 $\nu$ 较大且 $z>3$ 时提示残差的系统弯曲，可能说明模型缺项（例如侧壁损耗随温度变化、传感器高阶滞后、非周期漂移或频段选择不当）。该检验从 $N\ge5$ 开始，且以归一化残差的方差至少为 1 作保守处理。

Jacobian 在归一化参数空间中求秩和条件数。软件把秩不足、条件数超过 $10^8$ 或 H 到达 0 边界的拟合分别标注；当 $\alpha$ 的误差来自病态方向而不是独立信息时，即使数值上收敛，也不应把其协方差当作可靠。

## 5. 不确定度、诊断与判据

### 5.1 统计与输入量的传播

设拟合得到的 $\alpha$ 标准差为 $\sigma_{\alpha,\mathrm{fit}}$，传感器间距不确定度为 $\mathrm dL$。仅考虑间距传播时

$$
\frac{\sigma_\alpha}{\alpha}
\approx
\sqrt{
\left(\frac{\sigma_{\alpha,\mathrm{fit}}}{\alpha}\right)^2
+\left(\frac{2\,\mathrm dL}{L}\right)^2
}.
\qquad\text{(28)}
$$

软件报告中的 `s_alpha` 即这一相对合成值。热导率由

$$
k=\alpha\rho c_p
\qquad\text{(29)}
$$

得到，代码中的合成相对不确定度写为

$$
\frac{\sigma_k}{k}
\approx
\sqrt{
\left(\frac{\sigma_\alpha}{\alpha}\right)^2
+(0.005)^2+(0.01)^2
},
\qquad\text{(30)}
$$

其中 $0.005$ 和 $0.01$ 分别对应默认采用的密度 0.5%、比热容 1% 相对输入不确定度。若用户的实际 $\rho,c_p$ 来源不同，这些默认分量需要替换，不能把界面数字当作自动完成的完整计量评定。

此外，软件可以生成一个“参考预算”：把每点相位噪声再叠加 $0.1^\circ$ 的相位系统项后重新拟合，作为相位测量系统误差影响的情景。该 0.1° 是软件声明的参考项，不是对所有仪器（尤其是未经校准的自制测温链）的充分系统误差保证；传感器增益差、绝对温度标定、采样时钟和几何误差仍需另行评估。

### 5.2 诊断阈值

当前实现的主要失败/警告条件包括：

| 条件 | 含义 |
| --- | --- |
| 拟合矩阵秩不足、条件数 $>10^8$ | 参数在给定频点组合下不可辨识或病态 |
| H 自由模型频点数 $<3$ | 不足以估计 $\alpha,\tau,H$ |
| $\chi^2/\nu>4$ | 归一化残差偏大，模型或噪声尺度不匹配 |
| 相位残差弯曲 $z>3$ | 存在系统频率依赖的模型缺项 |
| 单点相位滞后 $>180^\circ$ | 周期过短或 $\alpha,L$ 组合导致相位分辨困难 |
| 单点幅值比 $<0.05$ | 冷端信号过弱，信号/噪声和模型线性化风险增大 |
| 相位法/幅值法偏差 $>5\%$ | 两套独立观测量不一致，提示模型缺项或系统误差 |
| 加热端温度振幅 $>15^\circ$C | 超出软件提醒的小信号范围，非线性/物性变化风险增大 |
| H 收敛到 0 边界 | 可能是真实绝热，也可能是信息不足；应与 H=0 模型并列解释 |

这些阈值是**软件诊断规则**，不是物理定律。尤其 $\chi^2$ 使用的是分块重复性估计，若系统误差占主导，$\chi^2$ 可能接近 1 甚至偏小；反之分块之间的相关性也可能使 $\chi^2$ 被高估。结论应结合原始曲线、周期稳态、温度振幅、频点覆盖和模型对照。

### 5.3 原始数据与重算

软件遵循“原始数据优先”：每次测量保留原始时间序列与元数据，派生结果和报告单独保存；历史重算重新读取原始记录，不覆盖原始结果。报告中的周期、模型选择、相位/幅值偏差、警告、温度振幅和参数版本都应可追溯。由于模型可随软件版本改进，跨版本比较时应同时比较模型版本和诊断状态，而不是只比较最终 $\alpha$ 数值。

## 6. 模式 B：两端动态热导

### 6.1 集总热容模型

模式 B 的物理对象不是单根样品的轴向温度场，而是：

$$
\text{heater}
\;\longrightarrow\;G\;
\longrightarrow\;\text{cold reference block}
\;\longrightarrow\;K\;\longrightarrow\;\text{ambient}.
$$

冷端参考块（有效热容 $C_{\mathrm{ref}}$）满足

$$
C_{\mathrm{ref}}\frac{dT_c}{dt}
=G(T_h-T_c)-K(T_c-T_a).
\qquad\text{(31)}
$$

这里 $G$ 是样品、接触界面、夹持和冷端连接的总有效热导（W/K），$K$ 是冷端对环境的总漏热（W/K），不是材料热导率 $k$。在环境温度稳态、周期激励已稳定的条件下，取复振幅并忽略环境端的周期分量，得到

$$
\tilde T_c
=\frac{G}{G+K+i\omega C_{\mathrm{ref}}}\tilde T_h,
\qquad\text{(32)}
$$

计入冷/热传感器相对滞后后，模型为

$$
R_B(\omega)
=\frac{G}{G+K+i\omega C_{\mathrm{ref}}}
\frac{1}{1+i\omega\tau}.
\qquad\text{(33)}
$$

与模式 A 的 $1/\cosh(qL)$ 不同，模式 B 是集总节点的一阶复传递函数；把 $1/\cosh(qL)$ 套到完整热开关上会得到不同的边界条件和频率依赖，软件明确禁止混用。

### 6.1.1 两组等效解

把式 (33) 写成两个一阶环节：

$$
R_B(\omega)
=\frac{P}{(1+i\omega a)(1+i\omega\tau)},
\qquad
P=\frac{G}{G+K},\qquad
a=\frac{C_{\mathrm{ref}}}{G+K}.
\qquad\text{(33a)}
$$

当 $\tau>0$ 时，两个时间常数 $a$ 与 $\tau$ 可以对调而不改变任意频率下的 $R_B$：令

$$
S'=G'+K'=\frac{C_{\mathrm{ref}}}{\tau},\qquad
G'=P S',\qquad
K'=(1-P)S',\qquad
\tau'=\frac{C_{\mathrm{ref}}}{G+K}.
\qquad\text{(33b)}
$$

$K=0$ 时 $P=1$，退化为 $G'=C_{\mathrm{ref}}/\tau$、$\tau'=C_{\mathrm{ref}}/G$。这两个参数集给出的传递函数、幅频和相频曲线完全相同，噪声下的拟合残差也相同；这不是局部病态，条件数检查不能区分。当前软件在 $\tau>0$ 时同时报告两组解并警告，不把其中一组当作唯一结果；要唯一确定 $G,K$，必须独立标定传感器相对时差 $\tau$，或在同一对象上用两个不同且已知的 $C_{\mathrm{ref}}$ 做联合拟合。若 $\tau\le0$，使 $S'>0$ 的互换支不存在。

### 6.2 参数、标度与可辨识性

- 若 $C_{\mathrm{ref}}$ 已知，自由参数为 $G,K,\tau$。K=0 模型固定漏热为零，只拟合 $G,\tau$；这是绝热近似，不是把 K 测成零。
- 至少需要 2 个不同周期。两个周期的复比值给出 4 个实观测量，足以对 $G,K$（以及 $\tau$）给出带自由度的拟合；但若频率间隔过小、$K$ 很小或温度变化不足，$G$ 与 K 仍然会强相关。
- 若 $C_{\mathrm{ref}}$ 未知或填 0，代码以 $C_{\mathrm{ref}}=1$ J/K 进行归一化拟合，只报告 $G/C_{\mathrm{ref}}$ 与 $K/C_{\mathrm{ref}}$（单位 $1/\mathrm{s}$），不把无量纲化的值当成绝对 W/K。这是量纲上的严格限制，不能通过增加频率消除。
- H=0/模式 A 的 $L,\alpha$ 与模式 B 的 $G,K,C_{\mathrm{ref}}$ 是不同模型中的参数，数值不可互相替代。

### 6.3 不确定度与边界

已知 $C_{\mathrm{ref}}$ 时，回归本身给出 $G,K$ 的标准差；$C_{\mathrm{ref}}$ 的相对不确定度按比例传播：

$$
\sigma_G
=\sqrt{\sigma_{G,\mathrm{fit}}^2+
\left(G\frac{\sigma_{C_{\mathrm{ref}}}}{C_{\mathrm{ref}}}\right)^2},
\qquad\text{(34)}
$$

K 同理。软件另外给出 $k=2$ 的扩展不确定度（仅当前可量化分量），并把 K 收敛到 0 视为允许的边界解，但提示与 K=0 对照。若 $C_{\mathrm{ref}}$ 没有不确定度输入，结果中会明确提示其来源与“未标定”的风险，因为一个未校准的参考热容会把 G 成比例地平移。

### 6.4 旧版时域整体测量（兼容性说明）

仓库还保留 `core/switch_test.py` 的时域积分模型，服务于旧版“整体测量”记录的重算。它对

$$
C\frac{dT_c}{dt}
=G(T_h-T_c)-K(T_c-T_a)+Q
\qquad\text{(35)}
$$

在时间区间上积分，得到

$$
T_c(t)-T_c(0)
=\frac{G}{C}\int_0^t(T_h-T_c)\,dt
-\frac{K}{C}\int_0^t(T_c-T_a)\,dt
+\frac{1}{C}\int_0^t Q\,dt+\text{const.}.
\qquad\text{(36)}
$$

在 Q=0 的单状态记录中，对积分量做线性回归可估计 $G,K$；若进行已知功率 $Q$ 的冷端热容标定，则可用同样积分方程估计 C。该时域积分模型与当前频率域模式 B 不是同一个估计器：前者依赖时间积分、初始条件、较长时间记录和 Q 的标定，后者依赖稳态周期复传递函数。二者结果不应在没有说明的情况下互换或拼接。

## 7. 适用条件、误差来源与测量设计

### 7.1 模型成立的关键条件

- **一维轴向传热**：径向 Biot 数足够小、侧壁换热可由单一 $h$ 描述；若样品短粗、表面绝热不均或存在明显端部三维效应，$1/\cosh(qL)$ 会偏离实际。
- **周期稳态与线性化**：需要丢弃初始瞬态，并使热端振幅落在物性变化、自然对流和辐射非线性可接受的范围内。软件 15 °C 的警告不是安全或计量保证。
- **传感器位置与间距**：$L$ 必须由独立长度测量给出；$L$ 的相对误差以 2 倍进入 $\alpha$。热端、冷端传感器不应有共同漂移以外的显著增益差；传感器时间常数差可通过多频点 $\tau$ 吸收，但过大的滞后会使单参数近似失效。
- **侧壁损耗**：H=0 是绝热近似；H 自由模型需要足够频率覆盖。H 与 $\alpha,\tau$ 的相关性可通过条件数、H=0/H 自由对照和 $\chi^2$ 检查，但条件数低不等于模型正确。
- **环境与电源**：环境温度参与漂移回归时只校正模型中的慢变项；周期热源必须有稳定频率和足够幅度，电源、继电器和测温链的实际限制仍需按硬件手册检查。

### 7.2 周期选择

多频点联合拟合比单频点可靠，因为 $\tau,H$ 等参数只有在不同频率下的不同相位/幅值响应中才能分离。设计周期时应避免：

- 周期过短，冷端幅值比 $\lvert R\rvert<0.05$，相位滞后接近或超过 180°，信号被噪声淹没；
- 周期过长，温度漂移、环境变化和长时间稳态漂移占据主导，记录时间过长；
- 所有周期集中在过窄频段，H 或 $\tau$ 与 $\alpha$ 强相关，模型诊断给出高条件数或 H 边界；
- 依赖单频点相位法/幅值法一致性作为“无侧壁损耗”的充分证明。

H=0 只需较少频点即可检查 $\alpha,\tau$；H 自由需要至少 3 个不同周期。若仪器条件允许，推荐按对数间隔选择多个周期，并保留 H=0 与 H 自由两套结果、相位/幅值两套结果以及温度振幅记录。

### 7.3 典型误差来源

1. **几何误差**：间距 $L$、样品直径和传感器安装位置；$L$ 的影响最大且无法通过拟合消除。
2. **传感器动态误差**：时间常数差、增益差、响应非线性、滤波/采样延迟和温度到数字量的转换。
3. **模型误差**：侧壁换热随温度和位置变化、端部效应、接触热阻（模式 B 尤甚）、参考热容 C_ref 的组成或标定误差。
4. **环境与漂移**：环境温度变化、电源功率漂移、自然对流和周期稳态未建立。
5. **数值误差**：基波估计的窗长和整数周期、二次谐波/高次谐波混叠、频率相关权重、参数边界与局部极小值。
6. **统计误差**：分块数有限、块间相关、$\sigma$ 低估、只给随机重复性而缺少系统误差。

因此软件同时报告随机协方差、间距传播、参考相位情景、$\chi^2$、条件数、残差弯曲和模型对照；这些指标应一起看，而不是只读一个 $\alpha$ 或 $G$。

## 8. 代码映射与复现

| 处理环节 | 代码位置 | 作用 |
| --- | --- | --- |
| 正向模型（模式 A） | `thermal_inversion.py::model_ratio` | $1/\cosh(qL)/(1+i\omega\tau)$ |
| H=0 查表反演 | `thermal_inversion.py::invert`、`dual_alpha` | 相位法/幅值法 $\alpha$ |
| 基波投影 | `_fundamental_coefficient`、`ratio` | 含漂移、二次谐波、可选环境项的线性最小二乘 |
| 频点内重复性 | `point_stats` | 分块 $\sigma_{\ln\lvert R\rvert},\sigma_\phi$ |
| 联合拟合 | `fit_points`、`fit_methods` | LM、协方差、H=0/H 自由、相位/幅值互校、诊断 |
| 模式 B 正向模型 | `core/conductance.py::model_transfer` | $G/(G+K+i\omega C_{\mathrm{ref}})/(1+i\omega\tau)$ |
| 模式 B 拟合 | `core/conductance.py::analyse_points` | K=0/K 拟合、C_ref 未知时符号化、扩展不确定度 |
| 旧版时域整体测量 | `core/switch_test.py` | 积分线性回归与 C 标定，仅用于兼容/旧记录 |
| 原始数据与重算 | `core/replay.py`、`core/storage.py` | 从原始 CSV/元数据生成独立重算报告 |

软件提供合成数据的自测和 CI 测试，用于检查数学符号、参数量级、拟合收敛和报告字段。合成数据自测不覆盖真实电源、继电器、VISA/Modbus 通信、传感器标定和三维传热误差；真实仪器路径仍需实机验收。

## 9. 结论

周期热波动态法的数据处理可以分成三个层次：

1. **物理层**：一维含侧壁损耗的周期热传导给出复传递函数 $1/\cosh(qL)$；传感器共同滞后在比值中抵消，只保留相对滞后参数。
2. **估计层**：对每个周期提取基波复系数，以分块重复性估计幅值/相位噪声，再对多频点复比值做加权非线性最小二乘；H=0、H 自由、相位法、幅值法并列报告，避免用单一模型掩盖模型缺项。
3. **计量层**：$L$、$\rho$、$c_p$、传感器标定、侧壁损耗和环境漂移各有不同的可辨识性和误差传播；软件给出这些量的显式输入、诊断和不确定度，但仍需测量者判断其物理有效性。

对于两端动态热导，冷端参考热容把传递函数标定为 $G,K$；$G$ 含接触和路径热阻，不是材料热导率，$C_{\mathrm{ref}}$ 未知时只能得到比值。模式 A 与模式 B 的公式、参数、边界条件和物理解释均应保持区分。

在实际测量中，最可靠的结果来自“原始曲线可复查、周期稳态成立、$L$ 和 $C_{\mathrm{ref}}$ 可追溯、多个频点模型对照一致、诊断没有被忽略”的记录，而不是单个看起来精确的数字。
