# 测热导台 · 热测量、计算与电源控制

[English summary](README.en.md) · [GitHub](https://github.com/RemiriaGuermantes/thermal-bench) · **v0.1.1（2026-12-22）**

面向棒材动态法热扩散率/热导测量与两端动态热导测量的 Windows / Linux
桌面程序。通用 Modbus 温度采集、数据拟合、实验记录、报告、标定链和可配置
电源控制（电流源或开关量/继电器）都在同一个 Tkinter 界面里。

> **当前版本：0.1.1（2026-12-22）。**
> 软件采用 GNU GPL v3.0 only；技术文档采用 CC BY-SA 4.0。Windows/Linux
> 便携包见 [Releases](https://github.com/RemiriaGuermantes/thermal-bench/releases/tag/v0.1.1)。
> 实际电源、继电器和测温模块仍需在目标设备上验收。

![主界面，夜间主题（模拟数据）](docs/images/sample-dark.png)

## 下载

0.1.1 发布包：

- **Windows x64 便携包**：解压到可写目录后运行 `thermal-bench.exe`，不需要安装 Python。
- **Linux x64 便携包**：解压到可写目录后运行 `./thermal-bench`，需要 X11 桌面（Wayland 走 XWayland）；不需要安装 Python。
- 两个包都包含 [LICENSE](LICENSE)、[LICENSING.md](LICENSING.md)、
  [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)、字体 OFL 文本和第三方许可，
  并在应用内提供「关于」法律声明窗口。
- 0.1.1 未做 Windows Authenticode 代码签名；Windows 可能显示未知发布者提示。
  下载后请核对发布页附带的 `.sha256` 校验文件。

从源码运行或自行构建见下文。

## 主要功能

- **通用测温设备**：可同时配置多台 Modbus RTU 测温模块。程序内置一个
  可选的 PT1000 四通道配置，但不会强制预选；其他寄存器布局通过
  `temperature_profiles/` 中的 JSON 配置描述，设备页可直接新建、编辑和
  重新载入配置。
- **通道角色**：每台设备只识别前四路，可在设备页把通道分配为加热端、
  冷端、环境、自定义或未使用。加热端/冷端/环境/自定义全局各最多一个；
  自定义通道只用于实时监测。测量按角色映射取数，不再固定假定 CH1/CH2
  或自动选择冷端，环境端可以不指定。
- **单一样品（模式 A）**：棒材多频点动态法，输出热扩散率 α 与导热系数
  k = α·ρ·cp；同时给出相位/幅值/综合结果、H=0 与 H 拟合对照、不能拟合
  时的明确说明和不确定度/诊断信息。模型要求冷端传感器位于样品实际绝热端；
  传感器后方不得再有导热样品段或热沉。
- **整体测量（模式 B）**：两端动态热导 G（W/K）与漏热 K；同时给出
  K=0 与 K 拟合结果，C_ref 未知时保留为符号比例。τ>0 时参考块等效时间
  常数与传感器时差可互换，报告会并列给出两组等效解并警告，不自动择一。
- **环境漂移**：环境角色的曲线始终记录；可选的拟合漂移校正默认关闭，
  只在分析中使用，不改写原始数据。
- **可配置电源**：通过 JSON 配置支持 SCPI（TCP、串口、可选 VISA）和
  Modbus RTU，内置模拟电源（±1 A，合规 0.1–30 V，默认 20 V，支持方波/
  正弦）和模拟继电器（开关量，仅开关与周期）。电流源模式可调幅值、
  偏置、合规电压和波形；开关量模式只开放开关与周期，周期在所有模式中
  始终可调。
- **测量与电源的边界**：测量页只读取电源的周期和持续输出状态，不启动、
  不停止电源；连接、持续输出和关断都在「电源控制」页完成。真实电源模式
  下开始实测需要已连接且持续输出；模拟温度源不受真实电源限制。
- **实验管理**：原始 CSV、meta/result、报告、历史会话、重算和参数修改
  后重算，原始数据始终是唯一数据源。
- **标定链**：记录已知 α 的参考样品，计算测量偏差，交叉核对历史数据。
- **语言与字体**：界面和报告支持简体中文、繁體中文、English、Deutsch；
  右上角切换后重启生效。中文界面使用思源宋体，英文/德文界面全部使用
  Cardo Bold。
- **界面**：日间/夜间主题、页面纵向滚动；窗口缩小时仍能访问完整控件。
- **依赖轻量与离线**：纯 Python，无 Web 服务；核心逻辑有离线测试。

## 快速开始

要求：Python 3.12+ 和 Tk 8.6。Windows 使用 Windows 10/11；Linux 使用
X11 会话（Wayland 桌面可通过 XWayland 运行）。Linux 的 UI 分支、字体加载、
文件夹打开和 CI 冒烟已随本仓库提供；具体发行版、Tk 版本、串口设备和
显示服务器仍需在目标机器验收。

Windows：

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe thermal_gui.py
```

也可以双击 [run_gui.bat](run_gui.bat)。它会优先使用 `.venv`、其次
`py -3`，最后退回 `python`。

Linux（Debian/Ubuntu）：

```bash
sudo apt-get update
sudo apt-get install -y python3 python3-venv python3-tk xdg-utils
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
./run_gui.sh
```

Linux 启动脚本见 [run_gui.sh](run_gui.sh)；如果它没有执行权限，可用
`bash run_gui.sh`。其他发行版安装
Python 3、venv、Tk 和 `xdg-utils`（例如 Fedora 的 `python3-tkinter`，
Arch 的 `python` 和 `tk`）。Linux 串口通常是 `/dev/ttyUSB0` 或
`/dev/ttyACM0`；通常需要把用户加入 `dialout` 组（或配置 udev 规则）并
重新登录。没有显示环境时请使用桌面会话；CI 用 `xvfb-run` 运行无显示
启动冒烟。Linux 发布包是 tar.gz 便携包，不是系统安装器；解压后运行。
源码运行同样请放在可写目录，数据写入规则见下文。

需要 VISA 时安装可选依赖和你选择的 VISA 后端：

```powershell
# Windows
.\.venv\Scripts\python.exe -m pip install -r requirements-optional.txt
```

```bash
# Linux
.venv/bin/python -m pip install -r requirements-optional.txt
```

没有硬件时，可在「设备」页勾选「使用模拟数据」，电源页使用内置的
「模拟电源」或「模拟继电器」。真实测温设备需要先在设备页配置串口、
Modbus 寄存器布局和通道角色；内置 PT1000 只是可选配置。实测数据写入
`experiments/`，模拟数据写入 `simulations/`，两者不混放。

## 测温设备与通道角色

温度采集通过 [core/temperature_devices.py](core/temperature_devices.py)
和 [temperature_profiles/](temperature_profiles/) 配置。每台物理设备最多
识别前四路；`channel_count` 可以大于 4，超出部分忽略。

- 设备页可自动扫描串口，也可手动填写串口、配置和从站地址添加。
- 「新建配置」打开可编辑的 JSON 模板，保存时自动校验、写入
  `temperature_profiles/` 并载入；选择一个自定义配置后可「编辑配置」。
  内置 PT1000 不能直接修改。
- 全局角色为加热端、冷端、环境、自定义、未使用；每种角色最多绑定一个
  通道。测量只需要加热端和冷端；没有环境角色时环境温度留空。
- 程序不再根据 CH2/CH3 自动识别冷端，也不再把 CH4 固定为环境。内置
  PT1000 配置只是提供一种常用映射；用户可在设备页重新分配。

字段、示例和故障码说明见
[temperature_profiles/README.txt](temperature_profiles/README.txt) 和
[temperature_profiles/examples/](temperature_profiles/examples/)。

## 电源接口

电源子系统在 [core/power/](core/power/)、[power_profiles/](power_profiles/)
和 [ui/power_tab.py](ui/power_tab.py)。内置模拟电源和模拟继电器用于启动
和测试；真实设备通过 `power_profiles/*.json` 描述。

| 接口/协议 | 支持方式 |
| --- | --- |
| SCPI | TCP、串口、VISA；命令模板由配置提供 |
| Modbus RTU | 串口；03/04 寄存器读取、01 线圈读取、05/06 写入 |
| 模式 | `current` 电流源；`switch` 开关量/继电器（仅开关和周期） |
| 波形 | 通用硬件适配器：软件切换的 50% 方波；模拟电源还支持正弦 |
| 测试 | 假传输/假客户端离线测试；不需要真实仪器 |

快速用法：

1. 从 [power_profiles/examples/](power_profiles/examples/) 复制一个模板到
   `power_profiles/` 顶层；
2. 按仪器/继电器手册修改 `id`、`label`、`mode`、接口、SCPI 命令或 Modbus
   寄存器；
3. 在「电源控制」页点「重新载入配置」，选择配置并连接。

示例中的地址、端口、量程和命令都是占位符，不代表任何具体设备。配置文件
细节和限制见 [power_profiles/README.md](power_profiles/README.md) 与
[电源接口文档](docs/power-interface.md)。

![电源控制页（模拟电源）](docs/images/power-dark.png)

重要限制：

- 真实 SCPI/Modbus 电源或继电器在本版本只支持**软件开关**的方波/通断；
  正弦需要设备专用驱动。开关量模式同样由软件按周期翻转输出。
- 未配置 `set_compliance`（或 Modbus 无对应寄存器）时，合规电压只做软件
  范围校验，不会发送给仪器；请务必确认设备自身的限压/限流保护。
- SCPI-over-TCP 和 Modbus RTU 通常没有认证/加密，只应部署在受控的
  实验室网络或总线中。
- 电源软件不能替代过流、过温、急停、联锁和绝缘等硬件保护。
- 页眉只显示已连接/未连接及输出状态；连接后电源页显示实际 IDN。没有
  假定具体电源型号，也没有按型号自动选择的逻辑。

## 语言与字体

- 界面与报告支持 **简体中文 / 繁體中文 / English / Deutsch**。语言在
  窗口右上角切换，确认后程序自动重启；偏好保存在 `ui_language.json`。
- 繁體中文采用台灣常用用語（例如「裝置」「檔案」「資料」）。
- 翻译目录在 [core/](core/) 的 `i18n_zh-Hant.json`、`i18n_en.json`、
  `i18n_de.json`；显示翻译由 [core/i18n.py](core/i18n.py) 和
  [ui/i18n_ui.py](ui/i18n_ui.py) 完成。报告生成时会把百分号模板和报告
  文本一并翻译。
- 简体中文/繁體中文界面使用随仓库携带的思源宋体；英文/德文界面全部使用
  Cardo Bold（标签、按钮、表格、对话框、报告预览、事件日志和配置 JSON
  编辑器）。用户自己保存的中文名称在英德界面由系统字体回退显示。
- 字体不需要用户安装：Windows 用 GDI `FR_PRIVATE` 临时注册；Linux 在创建
  Tk 之前生成私有 fontconfig 配置（默认位于 `~/.cache/thermal-bench/`，
  写入失败时回退到临时目录），把 `fonts/` 纳入当前进程；如果环境中已经
  设置 `FONTCONFIG_FILE`，程序保留该配置。中文界面的 JSON 编辑器在
  Windows 使用 Consolas，Linux 使用 DejaVu Sans Mono。
- 程序名称、页面标题、报告标题和电源状态不再写死到某个仪器型号。

## 硬件与数据采集

测温设备可以是多台 Modbus RTU 模块：通过 JSON 配置串口参数、功能码
（03/04）、寄存器地址、数据类型、字序/字节序、缩放、偏置和断线码。
设备页也支持显式切换的模拟温度源，方便无硬件启动、演示和测试；模拟
数据源不会在用户未选择的情况下替代实测源。

内置的 PT1000 四通道配置只是可选模板，不再被强制预选，也不再是唯一
支持的寄存器布局。

## 文档

- [架构与数据流](docs/architecture.md)
- [测量方法与角色/环境处理](docs/measurement.md)
- [动态法数据处理算法说明](docs/dynamic-method.md)
- [电源接口、协议与软件波形限制](docs/power-interface.md)
- [电源配置文件说明](power_profiles/README.md)
- [测温设备配置说明](temperature_profiles/README.txt)
- [参与贡献](CONTRIBUTING.md)
- [安全与漏洞报告](SECURITY.md)
- [第三方依赖与字体许可](THIRD_PARTY_NOTICES.md)

## 构建便携包

Windows 或 Linux 上安装运行时与构建依赖后执行：

```powershell
# Windows（0.1.1 发布包版本锁定见 requirements-release.txt）
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-release.txt -r requirements-build.txt
.\.venv\Scripts\python.exe tools/build_binary.py
```

```bash
# Linux
.venv/bin/python -m pip install -r requirements.txt -r requirements-release.txt -r requirements-build.txt
.venv/bin/python tools/build_binary.py
```

输出在 `release/`：Windows 为 `thermal-bench-0.1.1-windows-x64.zip`，Linux 为
`thermal-bench-0.1.1-linux-x64.tar.gz`，并附 `.sha256` 校验文件。压缩包包含
可执行文件、许可证、第三方许可文本、字体许可、文档和配置模板，不包含
本机实验数据或自定义配置。发布标签 `v*` 会触发
[.github/workflows/release.yml](.github/workflows/release.yml) 构建并创建
GitHub Release；手动 `workflow_dispatch` 只构建并上传 artifact。

## 测试

```powershell
# Windows
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

```bash
# Linux
.venv/bin/python -m unittest discover -s tests -v
# GUI 启动冒烟（需要 X11；CI 中由 xvfb-run 提供）
# 本地无显示环境：sudo apt-get install -y xvfb
xvfb-run -a -s "-screen 0 1600x1200x24" .venv/bin/python tools/smoke_gui.py
```

默认测试不需要测温模块或电源。测试覆盖通用电源（配置加载、SCPI/Modbus
假传输、开关量模式、会话超时、重连、输出丢失/合规检测）、通用测温配置与
角色映射、报告、标定、存储、界面字体常量、平台文件夹打开、Linux
fontconfig 配置以及简体/繁体/英文/德文目录。GPL/CC 许可文本和第三方依赖
审计记录见 [LICENSING.md](LICENSING.md) 与
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。真实 TCP/串口/VISA、真实
电源和真实测温模块仍需在目标机器上验证。

## 数据位置

源码运行时，数据写在项目根目录；打包运行时，数据写在 exe 所在目录：

```text
experiments/              实测会话
simulations/              模拟会话
temperature_devices.json  测温设备、串口地址与角色映射（运行时，已忽略）
temperature_profiles/*.json  本地自定义测温配置（已忽略）
temperature_profiles/examples/  随仓库提供模板
power_profiles/*.json     本地电源配置（已忽略，避免误提交地址）
power_profiles/examples/  随仓库提供模板
sample_presets.json       自定义材料预设（已忽略）
calibration_chain.json    标定链数据（已忽略）
ui_theme.json             主题偏好（已忽略）
ui_language.json          界面语言偏好（已忽略）
```

每个实验目录包含 `meta.json`、`raw_T*.csv`、`prompts_T*.csv`、
`result.json`、`report.txt`（重算时另有 `recalc_report.txt`）。

## 术语与模型约定

- 温度角色为**加热端 / 冷端 / 环境 / 自定义 / 未使用**，由设备页的
  全局角色映射决定；不再固定为 CH1/CH2/CH3/CH4。
- 模式 A 和模式 B 使用不同物理模型，结果不能互相替代。
- 测量页不启动、不停止电源；电源输出由「电源控制」页持续输出或周期
  开关控制。真实电源模式下需持续输出才能开始实测。
- 不提供半无限大样品的谐波法；当前只使用文档中的两种周期方法。
- 软件不查询/显示硬件 INTERLOCK 状态；独立硬件联锁仍需闭合。
- `C_ref` 是模式 B 的参考热容；未知时不能给出绝对 G/K。

## 许可证

- 软件源码、测试、配置示例和程序资产：**GNU GPL v3.0 only**
  （`GPL-3.0-only`），全文见 [LICENSE](LICENSE)。
- 技术文档和文档图片：**CC BY-SA 4.0**（`CC-BY-SA-4.0`），全文见
  [LICENSE-CC-BY-SA-4.0](LICENSE-CC-BY-SA-4.0)。
- 字体：SIL OFL 1.1；第三方 Python 依赖：各自许可。详见
  [LICENSING.md](LICENSING.md)、[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)
  和 [third_party_licenses/](third_party_licenses/) 的许可全文。
- 版权所有 © 2026 RemiriaGuermantes。维护者：
  [RemiriaGuermantes](https://github.com/RemiriaGuermantes)，联系邮箱
  [DeGuermantesCSQ@outlook.com](mailto:DeGuermantesCSQ@outlook.com)。

0.1.1 的源码和便携包均包含应用内「关于」法律声明窗口。真实仪器/硬件路径
仍未完成实机验收。

## 安全声明

本工具是实验室采集与分析软件，不是经认证的安全控制器。即使软件显示
“已关断”或“输出丢失”，也必须按设备手册确认电源和热源的物理状态。
实验前请独立设置限流、限压、过温保护和紧急停机；软件和本文档不能替代
合格的实验安全流程。详见 [SECURITY.md](SECURITY.md)。

## 贡献

欢迎提交测量、界面、文档、测试和通用电源/测温适配器方面的改进。请先
阅读 [CONTRIBUTING.md](CONTRIBUTING.md)，不要在 issue、提交或配置中放入
凭据、私人地址或实验数据。

## 字体与依赖

界面使用随仓库携带的思源宋体 CN VF 与 Cardo，许可证文本在
[fonts/](fonts/)。运行时依赖见 [requirements.txt](requirements.txt)，
摘要见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
