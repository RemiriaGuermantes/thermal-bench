# 电源配置文件

软件自带两个内置配置：**模拟电源**（电流源，±1 A、合规 0.1–30 V、
方波/正弦）和**模拟继电器**（开关量，仅开关和周期）。真实电源/继电器
通过本目录顶层的 `*.json` 文件描述。`examples/` 子目录里的模板
**不会自动载入**，以免程序一启动就连接模板里的示例地址。

## 快速使用

1. 从 `examples/` 复制一个最接近的模板到本目录（`power_profiles/`）顶层。
2. 重命名文件，修改 `id`、`label`、`short_name`、传输参数、命令/寄存器
   映射和电流范围。
3. 在软件的「电源控制」页点 **重新载入配置**，然后从下拉框选择配置并连接。
4. 如果载入失败，软件会列出出错文件名和原因；修正后重新载入。

配置文件必须是 UTF-8 JSON。可在界面中直接点「打开配置目录」。修改配置前
请先断开电源。

> 示例中的地址、端口、量程、SCPI 命令和 Modbus 寄存器都是**占位示例**，
> 不代表任何具体仪器。必须以实际设备手册为准。

## 支持的接口与协议

| 层 | 支持 |
| --- | --- |
| 传输 | 原始 TCP、串口（pyserial）、VISA（pyvisa + NI-VISA/pyvisa-py 等后端） |
| 协议 | SCPI、Modbus RTU |
| 波形 | 通用硬件适配器为**软件切换的 50% 方波**；内置模拟器还支持正弦 |
| 电流设置 | SCPI/Modbus 均按 16 位寄存器或仪器指令写入 |

硬件适配器的正弦波需要设备专用驱动；这里不复制任何厂商专用波形命令。
方波由程序每半个周期改变电流设定值生成，适合本软件的低频周期热测量，
不适合高频应用。

## 顶层字段

```json
{
  "id": "my_source",
  "label": "我的电流源",
  "short_name": "MySource",
  "description": "可选的界面说明",
  "mode": "current",
  "transport": { "...": "..." },
  "protocol": { "...": "..." },
  "capabilities": { "...": "..." }
}
```

- `id`：唯一标识，不能是保留值 `sim`、`sim_switch`，不能在多个文件中重复。
- `label`：界面显示名，必须唯一。
- `short_name`：写入采集元数据和状态短名称。
- `description`：可选的说明文字。
- `mode`：`current`（电流源，默认）或 `switch`（开关量/继电器）。
- `transport`、`protocol`、`capabilities` 见下。

`switch` 模式只开放开关量输出和周期，不显示幅值、偏置、合规电压和
波形；通用适配器按周期软件翻转输出（每半周期一次），持续输出需手动关断。

## 传输（transport）

### TCP

```json
{
  "type": "tcp",
  "host": "192.0.2.10",
  "port": 5025,
  "timeout": 2.0,
  "terminator": "\n"
}
```

`terminator` 可省略，默认换行。TCP 响应按换行结束读取。

### 串口

```json
{
  "type": "serial",
  "port": "COM3",
  "baudrate": 115200,
  "bytesize": 8,
  "parity": "N",
  "stopbits": 1,
  "timeout": 1.0,
  "terminator": "\n"
}
```

`parity` 支持 `N/E/O/M/S`，`stopbits` 支持 1、1.5、2。SCPI 串口响应按
换行结束读取。Modbus RTU 也走此传输，但忽略 `terminator`。

### VISA

```json
{
  "type": "visa",
  "resource": "GPIB0::5::INSTR",
  "timeout_ms": 2000,
  "terminator": "\n"
}
```

需要安装 `pyvisa` 和一个可用的 VISA 后端（如 NI-VISA 或 `pyvisa-py`）。
VISA 资源名由 VISA 后端枚举得到。

## SCPI 协议

```json
{
  "type": "scpi",
  "idn_query": "*IDN?",
  "output_on_values": ["1", "ON"],
  "commands": {
    "clear": ["*CLS"],
    "setup": ["SOUR:FUNC CURR"],
    "set_current": "SOUR:CURR {current}",
    "output_on": "OUTP ON",
    "output_off": "OUTP OFF",
    "output_query": "OUTP?"
  }
}
```

- 必填命令：`output_on`、`output_off`、`output_query`；电流源模式还必须提供
  `set_current`。开关量模式不需要 `set_current`。
- 可选命令：`clear`、`setup`、`set_compliance`、`abort`。
- 每个命令可以是字符串或字符串列表，列表会按顺序发送。
- `setup` 在每次连接/重连时、发送 `clear` 并查询 IDN 之后、查询输出状态
  之前执行一次，适合放源模式、量程、远程控制等初始化命令。它不接受占位符。
  如果想复用已流出的设置，请确保这些命令是幂等的；不要在 `setup` 中打开输出。
- 占位符：`set_current` 可用 `{current}`（A）和 `{current_mA}`（mA）；
  `set_compliance` 可用 `{compliance}`（V）。未知占位符会在载入时被拒绝。
- `idn_query` 默认 `*IDN?`。若仪器不支持，设为 `null` 可跳过，但
  `output_query` 仍必须能反映真实输出状态。
- `output_on_values` 是判定输出打开的响应字符串，默认 `["1", "ON"]`；
  其他非零数字响应也按打开的数值判断。
- 可选 `compliance_query` 与 `compliance_on_values` 用于读取合规状态；
  未提供时界面合规定位只作软件校验，不会显示硬件合规状态。
- **未提供 `set_compliance` 时，合规电压只做软件范围校验，不会发给仪器。**
  若仪器支持限压/合规设置，必须在 `commands` 中补充对应命令。
- 指令模板必须与仪器手册一致。没有“万能 SCPI 指令集”。

示例：

```json
"set_current": ["SOUR:FUNC CURR", "SOUR:CURR {current}"]
```

## Modbus RTU 协议

只支持串口；SCPI 与 Modbus RTU 不能在同一配置中混用。

```json
{
  "type": "modbus_rtu",
  "unit_id": 1,
  "registers": {
    "set_current": {
      "address": 100,
      "scale": 0.001,
      "signed": true
    },
    "set_output": {
      "address": 101,
      "function": 6,
      "on": 1,
      "off": 0
    },
    "read_output": {
      "address": 102,
      "function": 3,
      "on_values": [1],
      "mask": 65535
    }
  }
}
```

- 读取：`read_output.function` 可为 01（线圈）、03（保持寄存器）或
  04（输入寄存器）。
- 写入：功能码 06（单寄存器）或 05（单线圈）；`set_current` 固定使用
  功能码 06。
- 电流源模式必须提供 `set_current`；开关量模式可省略，只使用
  `set_output` / `read_output`。
- 可选的 `protocol.setup` 是连接/重连时执行一次的寄存器写入列表，适合
  设置源模式、量程或远程状态；它也会在读取输出状态之前执行：

  ```json
  "setup": [
    {"address": 10, "value": 2, "function": 6},
    {"address": 11, "value": 1, "function": 5}
  ]
  ```
  这些写入必须幂等，且不要在这里打开输出。命令失败会中止连接。
- `set_current.scale` 是每 1 个计数值对应的安培数；例如 0.001 表示
  1 mA/LSB。`signed` 决定按 16 位有符号还是无符号编码。
- `set_output.on/off` 对功能码 05 应填 0/1；对功能码 06 填寄存器值。
- `read_output.mask` 会先与读回值按位与，再与 `on_values` 比较。
- 当前只支持单个 16 位寄存器/线圈读写；32 位寄存器组合、广播地址等
  尚未实现。需要时请扩展 `core/power/transports.py` 并补测试。
- Modbus 的 `set_compliance` 尚未支持。若配置不写该键，合规电压只是
  软件校验值。需要硬件限压时必须增加寄存器映射和控制器逻辑。

## 能力（capabilities）

```json
{
  "min_current": -0.1,
  "max_current": 0.1,
  "min_compliance": 0.1,
  "max_compliance": 30.0,
  "waveforms": ["square"],
  "min_frequency": 0.001,
  "max_frequency": 0.5,
  "max_duration": 999999.999
}
```

- 电流源模式的 `max_current` 必填，`min_current` 默认 `-max_current`。
  两者共同决定方波的高、低电平必须落在的电流区间。单极性源（例如
  `min_current: 0`）必须把偏置设在范围内部并让幅值不超过上下边界；
  否则高/低电平会越界，建议电流计算也会拒绝该偏置。
- 开关量模式可省略电流和合规范围；即使填写，也不会显示或使用。
- `waveforms` 对真实电源必须为 `["square"]`；正弦只有在实现设备专用
  驱动后才可能支持。内置模拟电源不受此限制。
- 周期范围由 `min_frequency`/`max_frequency` 推导，默认 **2–1000 s**。
- `max_duration` 默认约 11.6 天。测量页还会按周期数自行限制输出时长。
- 这些数值只用于软件校验，不能替代电源自身的过流/过温/合规保护。

## 安全与网络

- SCPI-over-TCP 和 Modbus RTU 通常**没有认证或加密**。只应部署在受控、
  隔离的实验室网络/总线上，不要把端口暴露到公网。
- 首次接通请使用低电流、断开热负载或串入限流装置；确认输出极性、
  量程和输出状态后再接实验样品。
- 软件有自动关断和通信丢失检测，但不能替代独立的硬件急停、熔断、
  过温保护和电源本身的联锁。
- 修改配置不会自动重新连接；软件在连接时会读取输出状态并在界面提示。

更完整的实现说明和限制见 [`docs/power-interface.md`](../docs/power-interface.md)。
