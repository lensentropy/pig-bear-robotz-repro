# PIG-BEAR 蓝板固件（STM32F103VET6）

> **当前层次：工程跑通（目标构建通过 + 宿主测试通过）。**
> 本轮交付的是可从源码构建、可在宿主上自动测试的固件工程；**真实硬件未上电、未烧录、未实测**。
> 文中所有数字均来自本机实际运行输出（初版 2026-12-28；Rev C 更新 2026-12-29），复跑命令见第 7、8 节。
> 实物外设、时钟/PWM 时序、启动、真实 CAN 电机均未验证，见第 9 节清单。
> **Rev C 修订说明（2026-12-29）**：蓝板物料/MQ-2 分压变更，并修复设计审查发现的固件错误：① `drivers.c` I2C 主机增加单字节接收路径（MPU6050 WHO_AM_I）与失败时的 STOP 清理；② USART2 BRR 改用 APB1/PCLK1；③ HSE/PLL 失败时先设置并保持 PPRE1=/2，按实际 PCLK1=4 MHz 记录；④ IWDG_PR 改为 3（/32），RLR=1249，并等待 PVU/RVU；⑤ CAN 发送由单邮箱改为 3 硬件邮箱 + 16 槽软件 FIFO，主循环服务发送队列，失联/解除武装时撤销未完成邮箱再发四轮停机帧；⑥ `BOARD_MQ2_RL_OHM` 由 10000 改为 **9803.9216 Ω**（10 kΩ‖(300 kΩ+200 kΩ)），测试加入该断言；⑦ PWM 时钟参数计算抽为 `board_pwm_config()` 纯函数，宿主测试覆盖 72MHz、8MHz HSI 降级与 16MHz 通用时钟。以上仅由 ARM 目标构建（0 warnings）和宿主测试（25/25、1351/1351）验证，**寄存器级行为未在真实 STM32 上执行**；物理板仍未 bring-up，完整 OPEN 项见 `docs/design-review-rev-c.md`。

## 1. 范围与产物

工作严格限定在 `pig-bear-robotz-repro/firmware/` 与本文件。未修改 `hardware/`、`host/`、`sim/`、`tests/`、`protocol/` 及根 `README`。

| 路径 | 内容 |
|---|---|
| `firmware/include/board.h` | 板级常量、固定引脚宏、硬件假设（分压比、PWM、时钟） |
| `firmware/include/protocol.h`, `firmware/src/protocol.c` | PigBear Link Protocol v1：CRC-16/CCITT-FALSE、六种消息编解码、流式解析与重同步 |
| `firmware/include/control.h`, `firmware/src/control.c` | 模式状态机、500 ms 断链停机、急停/未 ARM 限制、差速运动学、互补滤波、限幅、看门狗、四路悬挂 PID、TELEMETRY 换算 |
| `firmware/include/sensors.h`, `firmware/src/sensors.c` | MPU6050 / SHT30 / MQ-2 / 电池采样接口与纯换算函数 |
| `firmware/include/motor_can.h`, `firmware/src/motor_can.c` | CAN1 四轮转速命令帧（工程自定义帧格式，未实测） |
| `firmware/src/drivers.c` | 寄存器级 STM32F103 外设驱动：时钟、GPIO、SysTick、USART1/2、I2C1/2、ADC1、TIM3 PWM、SPI1、CAN1、IWDG |
| `firmware/src/board.c` | 固定引脚表 `g_board_pinout[]`（宿主测试可校验） |
| `firmware/src/main.c` | 超循环：200 Hz 控制 / 20 Hz TELEMETRY / 5 Hz HEARTBEAT，解析 COMMAND，发送 ACK/EVENT/HELLO |
| `firmware/src/startup_stm32f103vet6.c` | 向量表（16 异常 + 60 外设中断）与 `Reset_Handler`（.data 复制、.bss 清零、跳 main） |
| `firmware/src/string_compat.c`, `firmware/include/string.h` | 目标镜像自带的 `memcpy/memmove/memset/memcmp`（不链接 libc/libm） |
| `firmware/src/math_utils.c`, `firmware/include/math_utils.h` | 自写 `pb_sqrtf` / `pb_atan2f` / `pb_fabsf`，目标端不依赖 libm |
| `firmware/ldscripts/STM32F103VET6.ld` | 512 KiB Flash @0x08000000、64 KiB RAM @0x20000000 链接脚本 |
| `firmware/build.py` | 用 `python -m ziglang cc / ld.lld` 完成目标构建并产出 ELF/BIN/HEX/MAP/尺寸报告 |
| `firmware/tests/test_firmware.c`, `reference_protocol.py`, `run_tests.py` | 宿主原生 C 测试 + 独立 Python 协议参考实现交叉校验 |
| `firmware/build/pigbear_firmware.{elf,bin,hex,map}`, `firmware/build/size.txt` | 目标构建产物与尺寸统计 |
| `firmware/build/host/test_run_output.txt` | 最近一次宿主测试完整输出 |

## 2. 协议实现（严格对齐 `protocol/SPEC.md`）

- 帧格式：`AA 55 | VERSION(0x01) | TYPE | SEQ | LEN | PAYLOAD[LEN] | CRC16(lo,hi)`，多字节小端。
- CRC-16/CCITT-FALSE：poly `0x1021`、init `0xFFFF`、输入/输出不反转、xorout `0x0000`，覆盖 `VERSION..PAYLOAD` 的 `4+LEN` 字节；校验向量 `"123456789" → 0x29B1`（已测）。
- 负载长度固定：HELLO 8、TELEMETRY 38、HEARTBEAT 4、COMMAND 18、ACK 3、EVENT 7；最大负载 128。
- 流式解析器 `pb_parser_t`：
  - 逐字节送 (`pb_parser_feed_byte`) 或整块送 (`pb_parser_feed`) 均可；任意切分、粘包、帧前垃圾、重叠 `AA AA 55`、帧内出现 `AA 55` 均正确处理。
  - 非法前导/版本≠1/未知 TYPE/长度不符/CRC 错：只丢弃当前首字节并从下一字节重新寻找 `AA 55`（不会吞掉后续合法帧）；统计 `frames_ok / frames_rejected / bytes_discarded`。
  - 一次完整帧 `pb_decode_frame` 为严格模式：`frame_len` 必须恰好等于 `10+LEN`。
- 六种消息的 typed encode/decode 均已实现；保留字段发送置 0、接收忽略。
- 固件版本对齐 `protocol/test_vectors.json` 的规范 HELLO：`fw 0.3.0`、`capabilities=0x001F`、`max_payload=128`，HELLO(seq=0) 与其 `aa550101000801010003001f00808099` **逐字节一致**。
- 与 host 侧 `protocol/test_vectors.json` 的全部 6 条规范帧做了双向校验：C 解析器能解析、C 解码字段一致、C 重编码逐字节相同（见 `test_host_canonical_vectors`）。
- HELLO 发送时机：上电启动发送一次；收到主机第一条合法帧时再补发一次（方便晚连接的主机识别固件）。

### 2.1 ACK 约定（与 host/sim 约定一致）

| 情形 | ACK status | detail |
|---|---|---|
| 命令被接受/执行 | `0 OK` | 0 |
| mode_target > 3 | `3 INVALID` | 1（非法模式） |
| 非 ESTOP 且收到 `mode=MANUAL/AUTO` 但**没有 arm 位**且携带任何非零速度/姿态/高度目标 | `3 INVALID` | 2（运动目标必须带 arm） |
| 非 ESTOP 命令但急停仍锁存（未带 `clear_estop`） | `2 ESTOP_ACTIVE` | 0 |
| 请求 arm 但存在阻断故障 | `4 FAULT` | 当前 `fault_flags` 位掩码（可能含多个故障位） |
| `1 BUSY` | 本固件不发送（保留） | — |
| 收到 `mode_target=ESTOP` 的命令本身 | `0 OK` | 0；同时置位急停锁存并上报 `EVENT 0x0005` |

说明：`mode_target=IDLE` 总是停机去使能（忽略运动字段，ACK OK）；`MANUAL/AUTO` 无 arm 位且无运动目标 → ACK OK、模式切换但保持未使能；带保留 flag 位会被忽略。

### 2.2 安全语义摘要

- **ESTOP 最高优先级**：任何带 `mode_target=ESTOP` 的命令（即使同时带 arm/clear_estop/clear_faults 与运动目标）都会锁存急停、去使能、零轮速、悬挂 PWM 回中；锁存后所有非 ESTOP 命令返回 `ESTOP_ACTIVE`；只有非 ESTOP 命令携带 `clear_estop` 才能解除（可与 arm 同帧）。急停期间更早的旧事件不再复发，重复 ESTOP 不重复上报事件。
- **未 ARM 不输出**：未使能时 `wheel_rpm_out` 全 0、`susp_pwm` 全 0（对应 PWM 50% 中位）；任何非零速度/角速度/姿态/高度目标在未 ARM 时返回 INVALID/2 并保持零输出。带 arm 位的 IDLE 命令也不使能。
- **500 ms 断链**：任意合法 COMMAND 刷新链路计时；自上次合法 COMMAND **超过** 500 ms（`>500`，500 ms 整不触发）时：进入 IDLE、去使能、目标清零、锁存 `fault bit4 LINK_TIMEOUT`、上报 `EVENT level=1 code=0x0004 value=超时毫秒差`（单次）。
- **断链恢复（与 host/sim 约定一致）**：新的合法 COMMAND 结束超时状态并重新计时，但 `LINK_TIMEOUT` 位保持锁存；必须 `clear_faults + arm` 才能重新驱动（仅 arm 返回 ACK FAULT）。重新使能后若再次超过 500 ms 无 COMMAND 会再次触发。
- **上电默认**：IDLE、未使能、未急停、无故障位（若未接 IMU 则首个控制节拍后置 IMU 故障并禁止 arm）。

## 3. 架构与任务时序

```
USART1 RX (中断环形缓冲 512B)
   └─ pb_parser_feed_byte ──► COMMAND 帧 ──► control_apply_command() ──► ACK 帧 (TX 环形缓冲 512B, TXE 中断)
                                              │
MPU6050 (I2C1 200Hz) ──► control_set_imu ─────┤
SHT30 (I2C2, 非阻塞 20Hz: 启动 + 25ms 后取) ─► control_set_environment ─► control_tick() 200Hz
MQ-2/VBAT (ADC1 200Hz) ─► control_set_environment ─►   │
悬挂高度反馈（本板无通道，固定 valid=false） ─► control_set_suspension_feedback
                                                       ├─► wheel_rpm_out[4] ─► motor_can_send_wheels() (CAN1)
                                                       ├─► susp_pwm[4] ──────► hw_pwm_set_suspension() (TIM3)
                                                       └─► 事件队列 ─────────► EVENT 帧
control_fill_telemetry ─► TELEMETRY 帧 20 Hz
HEARTBEAT 帧 5 Hz（uptime_ms）
IWDG：主循环每次迭代喂狗（~1 s 硬件看门狗）；软件看门狗：control_tick 检查上次 kick 距今 >1000 ms
```

- **200 Hz 控制**（`CTRL_CONTROL_PERIOD_MS=5`）：main 以 `next_ctrl += 5` 调度，单次最多追赶 4 拍；每拍读取 IMU + ADC、按相位触发/读取 SHT30、`control_tick()`、`control_watchdog_kick()`、输出 CAN/PWM、排空事件队列。
- **20 Hz TELEMETRY**（每 50 ms）：38 字节负载（时间戳、姿态、偏航角速度、四路高度、电池、温湿度、气体、四轮转速、模式、故障位、RSSI=0、reserved=0）。
- **5 Hz HEARTBEAT**（每 200 ms）：uptime_ms。
- 发送走中断驱动的 512 字节 TX 环（避免 4 ms 级阻塞破坏 5 ms 控制节拍）；环满时丢弃当前帧（周期帧自然恢复；ACK 丢失由主机超时发现）。
- `control.c` 不访问硬件、不用堆、不用 libm、无 64 位除法（全部 32 位整数 + 单精度软浮点），因此同一份逻辑既可在目标上跑也可在宿主测试。
- 目标端软浮点/ARM EABI 辅助函数来自 zig 自带的 `libcompiler_rt.a`（map 中可见 `__aeabi_fmul/__aeabi_fadd/__aeabi_fdiv/__aeabi_f2iz` 等，无 `sqrtf/atan2f/printf/malloc` 依赖）。

## 4. 板级与引脚分配

MCU：STM32F103VET6（LQFP100，Cortex-M3，512 KiB Flash，64 KiB SRAM）。
时钟：8 MHz HSE × PLL9 → SYSCLK 72 MHz；APB1 36 MHz（TIM3 定时器时钟 72 MHz）；APB2 72 MHz；ADC 预分频 /6 = 12 MHz；**Rev C 蓝板未安装 32.768 kHz LSE/纽扣电池，RTC 不使用，固件不使能也不依赖 LSE**；BOOT0 下拉（主 Flash 启动）。HSE 起振超时则退回 8 MHz HSI（APB1 4 MHz）安全状态（仅代码路径，未实测）。

| 功能 | 引脚 | 固件配置 |
|---|---|---|
| SWD | PA13 SWDIO / PA14 SWCLK | 保持复位默认，不复用 |
| USB FS | PA11 DM / PA12 DP | 预留，无 USB 栈 |
| CAN1（SN65HVD230 3.3 V） | PB9 TX / PB8 RX | AFIO CAN_REMAP=10；AF-PP / 浮空输入；500 kbit/s（BTR=0x002D0003：BRP 4、TS1 14tq、TS2 3tq、SJW 1tq）；过滤器 0 全收 |
| I2C1 MPU6050 | PB6 SCL / PB7 SDA | AF 开漏，100 kHz |
| I2C2 SHT30 | PB10 SCL / PB11 SDA | AF 开漏，100 kHz |
| USART1 ESP32/调试 | PA9 TX / PA10 RX | 115200 8N1，AF-PP / 浮空输入，RXNE 中断 + TXE 中断 |
| USART2 GPS | PA2 TX / PA3 RX | 9600 8N1，仅引脚/UART 初始化，无 NMEA 解析 |
| SPI1 LCD | PA5 SCK / PA7 MOSI / PA4 CS / PB0 DC / PB1 RST / PB5 BL | SCK/MOSI AF-PP，SPI1 主机 /8（9 MHz）模式 0，其余 GPIO；**仅总线与引脚初始化，无面板驱动** |
| ADC | PA0 MQ2_ADC (ADC1_IN0) / PA1 VBAT_ADC (ADC1_IN1) | 模拟输入，12 bit，239.5 周期采样，软件触发单次 |
| 悬挂 PWM | PC6 FL / PC7 FR / PC8 RL / PC9 RR | TIM3 全重映射 (AFIO_MAPR TIM3_REMAP=11)，AF-PP，20 kHz，PWM1+预装载，4 通道 |
| 按键 | PB12 KEY1 / PB13 KEY2 | 上拉输入，低有效，仅提供 `hw_key_pressed()` 接口 |
| 状态灯 | PC13 | 推挽输出，低电平点亮：有故障常亮，否则 1 Hz 闪烁 |
| 其余 | HSE 8 MHz、BOOT0 下拉；Rev C **未安装** LSE 32.768 kHz/纽扣电池 | LSE 保留为板级参考常量，RTC 未用，固件不依赖 LSE |

固定分配同时写入 `firmware/include/board.h` 与 `firmware/src/board.c: g_board_pinout[]`；宿主测试逐项校验 29 个信号并检查无重复引脚。

### 4.1 固件对硬件设计的假设（**已按 lead 的 Rev C 蓝板定稿对齐；后续改板需同步改 `board.h` 并重编**）

| 项目 | 固件取值 / 行为 | 说明 |
|---|---|---|
| 电池分压 `BOARD_VBAT_DIVIDER` | `6.0` | **Rev C 实际：100 kΩ 上 / 20 kΩ 下**，`(100+20)/20 = 6.0`；`Vbat = Vadc × 6`，3.3 V 满量程对应 19.8 V |
| MQ-2 模拟分压 `BOARD_MQ2_DIVIDER` | `2.5` | **Rev C 实际：300 kΩ 串联 + 200 kΩ 对地**，AOUT→ADC 比例 `20/50 = 0.4`，固件 `ADC→AOUT` 回算倍率 `2.5`（`AOUT = Vadc × 2.5`，5 V AOUT 对应 ADC 2.0 V） |
| MQ-2 换算 | `Rs = RL_eff×(Vcc−Vout)/Vout`，`RL_eff = 10k‖(300k+200k) = 9803.9216 Ω`、`Vcc=5 V`、标称 `R0=10 kΩ`；`ppm = 300×(R0/Rs)²` | **未标定的近似占位曲线**，实板必须用标准气体标定；固件 `BOARD_MQ2_RL_OHM=9803.9216f` 已与 Rev C 硬件一致 |
| 悬挂 PWM 语义 | 20 kHz（PSC=2, ARR=1199）；有符号指令 −1000..+1000 permille → CCR 120..1080（占空比 10%..90%，中位 50% CCR=600）；保护范围 0..1199 | 面向"50% 中位、占空比双向偏移"的 H 桥/双向执行器驱动；若实际驱动器是单向前进或其他语义，改 `drivers.c` 映射并重编 |
| 悬挂高度反馈 | **固定引脚中没有高度反馈通道** | 目标端把 `control_set_suspension_feedback(..., valid=false)`：PID 保留并已宿主验证，但实板处于故障保护：`fault bit7` 置位、四路 PWM 保持中位 50%，**轮速驱动不受影响**；接入反馈后 `clear_faults` 即可启用闭环 |
| 轮径 / 轮距 | `CTRL_WHEEL_RADIUS_M=0.0325`（Ø65 mm）、`CTRL_TRACK_WIDTH_M=0.160`（160 mm） | 未实测的几何假设，可在 `control.h` 改 |
| MPU6050 安装方向 | 芯片 X=车头、Y=车身左、Z=向上；±4 g（8192 LSB/g）、±500 °/s（65.5 LSB/(°/s)）、DLPF ~44 Hz、输出 200 Hz、PWR_MGMT_1=0x01 | 若贴装方向不同需改 `sensors.c` 的轴映射；`pitch + = 抬头`、`roll + = 右侧下倾` |
| SHT30 | 地址 0x44（7-bit），单次高重复性无时钟拉伸命令 `0x2400`；启动后 25 ms 非阻塞读取；CRC8（poly 0x31）校验 | 读取失败保留上次值、`temp_valid=false` |
| 安全阈值 | 倾角 >30.00°、温度 >70.00 °C、气体 >1000.0 ppm、电池 <10000 mV（警告事件，带 10500 mV 回差恢复）、看门狗 1000 ms、指令超时 500 ms | 均为固件默认值，**未在实机整定** |
| 四轮/悬挂顺序 | FL, FR, RL, RR（索引 0..3） | 轮速左右分组：左=FL/RL，右=FR/RR |
| 电机 CAN 协议 | 见第 6 节 | 仓库无真实电机控制器协议文档，此格式为工程内部定义 |

**Rev C 硬件定稿对齐记录（初版 2026-12-28；Rev C 更新 2026-12-29）：**

1. 电池采样为 **100 kΩ 上 / 20 kΩ 下**，分压比 **6.0**（原稿 11.0 作废）；`BOARD_VBAT_DIVIDER` 已改为 `6.0f`，测试期望回算为：raw 1000@3.3 V → 4835 mV、满量程 raw 4095 → 19800 mV、raw 0 → 0 mV。
2. MQ-2 采样为 **300 kΩ 串联 + 200 kΩ 对地**，AOUT→ADC 比例 0.4，ADC 回算 AOUT 倍率 **2.5**；`BOARD_MQ2_DIVIDER=2.5f`，外部有效负载 `BOARD_MQ2_RL_OHM=9803.9216f`。Rev C 测试期望：raw 2048@3.3 V → AOUT 4126.007 mV → Rs 2076.718 Ω → 按标称 R0=10 kΩ 计算 ppm≈6956.10（不是实测浓度；R0 仍需标准气体标定）。
3. Rev C **未安装 32.768 kHz LSE/纽扣电池**，RTC 不使用；`board.h` 注释已改为 "NOT fitted on the Rev C blue board"，固件不使能、不依赖 LSE（`BOARD_LSE_HZ` 仅作板级参考常量保留，无代码引用其时钟功能）。

其余引脚、AFIO 重映射、TIM3 PWM 语义、CAN 帧格式与硬件定稿完全一致，未改动。

## 5. 控制与安全设计

### 5.1 模式与故障

- 模式：`0 IDLE`、`1 MANUAL`、`2 AUTO`、`3 ESTOP`。
- 故障位（与 TELEMETRY `fault_flags` 一致）：
  - bit0 IMU：MPU6050 无响应/读取失败（阻断 arm；无对应 EVENT 码，仅故障位）。
  - bit1 电机过流：预留位，v1 未接入真实电机电流反馈（无代码会置位）。
  - bit2 超温：温度 >70 °C，`EVENT 0x0001 level=2 value=0.01°C`（已测 75.00 °C → 7500）。
  - bit3 气体超限：>1000 ppm，`EVENT 0x0002 level=2 value=0.1 ppm`（已测 1500.0 ppm → 15000）。
  - bit4 链路超时：>500 ms 无合法 COMMAND，`EVENT 0x0004 level=1 value=ms`；锁存到 `clear_faults`。
  - bit5 倾角超限：|pitch| 或 |roll| >30°，`EVENT 0x0003 level=2 value=0.01°`。
  - bit6 看门狗：`control_tick` 距上次 `control_watchdog_kick` >1000 ms（无独立 EVENT 码，仅故障位 + 安全停机）。
  - bit7 悬挂反馈故障：高度反馈无效；**只关闭悬挂输出（PWM 中位）**，不阻断轮速。
- 可恢复故障清理由 `clear_faults` 完成；对仍然存在的超温/气体/倾角/IMU 条件，同一命令的 arm 评估会立即重新锁存并返回 `ACK FAULT`（不会"清一下就带病上电"）。电瓶欠压仅上报 `EVENT 0x0007 level=1 value=mV`（带 10.5 V 回差），不置故障位、不阻止 arm。
- 使能时的阻断故障 = `IMU | MOTOR_OC | OVER_TEMP | GAS | LINK_TIMEOUT | TILT | WATCHDOG`；任何阻断故障在 MANUAL/AUTO 出现都会立即进入 IDLE 安全停机（去使能、零轮速、PWM 中位、PID 复位）。
- 软件看门狗超时后重新 `kick` 只恢复节拍，不清故障；需 `clear_faults + arm` 才能重新运动。

### 5.2 指令缩放与限幅（在 `control_apply_command()` 内再次执行，不信任上位机）

| 字段 | 协议单位 | 固件限幅 | 换算/说明 |
|---|---|---|---|
| `linear_mmps` | 0.001 m/s | ±1.500 m/s | `/1000` 后限幅 |
| `angular_mrps` | 0.001 rad/s | ±2.000 rad/s | `/1000` 后限幅 |
| `pitch_cdeg` / `roll_cdeg` | 0.01° | ±30.00°（与倾角保护阈值一致） | `/100` |
| `suspension_dmm[4]` | 0.1 mm | 非零值限幅到 **20.0..120.0 mm**；`0` 表示无显式目标 → 保持当前反馈高度（限幅到 20..120；当前值不在范围内则用 60.0 mm） | `/10` |

### 5.3 差速运动学

`v_L = v − ω·W/2`，`v_R = v + ω·W/2`；`rpm = v/(2πr)·60 = v·30/(π·r)`；`FL=RL=v_L`、`FR=RR=v_R`，四舍五入到整数 rpm（int16 饱和）。`W=0.160 m`、`r=0.0325 m` → 系数 `K=30/(π·0.0325)=293.8245 rpm/(m/s)`。
实测算例（宿主测试断言）：0.5 m/s → 147 rpm 四轮；+0.5 rad/s 原地转 → FL/RL −12、FR/RR +12；−0.5 m/s,+0.5 rad/s → −159/−135/−159/−135；限幅后 1.5 m/s, −2.0 rad/s → +488/+394/+488/+394；−1.5 m/s,+2.0 rad/s → −488/−394/−488/−394。

### 5.4 姿态互补滤波

- 输入：`control_set_imu()` 提供机体系比力（g）与角速度（dps，控制系方向）；MPU6050 寄存器换算：`accel/8192`、`gyro/65.5`；`gyro_roll=+raw_x`、`gyro_pitch=−raw_y`、`gyro_yaw=+raw_z`。
- 加速度合法判据：`0.75 g < |a| < 1.25 g`；不合法时只做陀螺积分（`acc_usable=false`）。
- 公式：`pitch_acc = atan2(ax, sqrt(ay²+az²))`、`roll_acc = atan2(ay, az)`；首次合法加速度样本直接对齐，之后 `angle = α(angle + gyro·dt) + (1−α)·angle_acc`，`α = τ/(τ+dt)`，`τ=0.5 s`，dt=5 ms → α≈0.9901。
- 方向已验证：ax=+sin10°, az=cos10° → pitch +10°（+ax 抬头）；ay=−sin15°, az=cos15° → roll −15°（+ay 右侧下倾）；`gyro_pitch=+20 dps` 使 pitch 增大，`gyro_roll=−10 dps` 使 roll 减小；0.5 s 后混合实测输出 pitch=+6.303°、roll=−3.151°（断言区间 5.5..7.0 / −3.6..−2.7）；+10° 首帧对齐后改用水平加速度，1.0 s 后衰减到 **1.367°**（测试打印），再 4 s 后 <0.05°（断言）。
- 倾角保护：滤波后的 |pitch| 或 |roll| >30° 持续成立即锁存 TILT 并安全停机；40° 抬头阶跃在 **t=700 ms** 越过阈值（pitch=30.07°，EVENT 0x0003 value=3007，测试打印）。

### 5.5 四路独立悬挂 PID（单级位置 PID + 微分先行 + 条件积分抗饱和，输出限幅）

- 位置误差直接生成带符号 PWM（permille −1000..+1000，对应 CCR 120..1080）；每轮独立 `ctrl_pid_t`。
- 增益（`control.h`）：`Kp=20.0 permille/mm`、`Ki=10.0 (permille/mm)/s`、`Kd=0.50 permille/(mm/s)`，输出限幅 ±1000；微分作用在测量值上（`−Kd·d(meas)/dt`，限幅 ±250），避免目标阶跃微分冲击。
- 条件积分抗饱和：`cand = P + I_try + D` 超过上限且误差为正（或低于下限且误差为负）时不累加积分；饱和期间积分保持 0（已测 400 步大误差：输出精确 +1000/−1000 且 `integral≈0`），误差撤除立即回到 0；非饱和时纯积分 10 步累积 5.0（`0+10·10·0.005·10`）。
- 闭环仿真（宿主测试，一阶执行器 `vmax=60 mm/s, τ=30 ms`，dt=5 ms，8 s；实际打印见测试日志）：60→80 mm 终值 **79.959 mm**（最大 83.912 mm，峰值输出 401.00，末态输出 −1.81）；80→50 mm 终值 **50.064 mm**（峰值负输出 −603.29，末态 +2.70）；全程输出在 ±1000 内。另一大误差阶跃（sp=1000, meas=0）首拍即饱和到 +1000。
- 悬挂反馈无效时：PWM 全 0（中位），PID 复位，`fault bit7` 置位；轮速仍按指令输出（已测）。

### 5.6 看门狗

- 硬件 IWDG：LSI ~40 kHz /32 → 1250 Hz，RLR=1249 → 约 1 s 超时；`board_init()` 末尾启动，main 超循环每轮 `hw_watchdog_feed()`（`IWDG_KR=0xAAAA`）。超时复位后回到固件上电默认状态（IDLE/未使能）。**真实 LSI 频率与复位行为未实测。**
- 软件看门狗（宿主已测）：main 每拍控制循环调用 `control_watchdog_kick()`；`control_tick()` 若发现距上次 kick >1000 ms（例如控制任务 300 ms 后停喂、指令仍持续到达至 1300 ms）→ 在 1305 ms 触发 `watchdog_trips=1`、置 `fault bit6`、强制 IDLE/未使能/零输出/悬挂中位；重新 kick 后节拍恢复但必须 `clear_faults+arm` 才能再次驱动（已测恢复后 147 rpm）。正常每 5 ms kick 时 300 ms 内不误触发。

## 6. CAN1 电机命令帧（工程内部定义，未在真实电机上验证）

仓库没有真实电机控制器的 CAN 协议资料；以下为 `motor_can.c/h` 内部定义，隔离在单文件中便于替换：

- 标准 11-bit 数据帧，DLC=8，500 kbit/s，CAN1（PB9 TX / PB8 RX，SN65HVD230 3.3 V）。
- ID = `0x200 + wheel_idx`（0=FL、1=FR、2=RL、3=RR）。

| 字节 | 字段 |
|---|---|
| 0..1 | `int16` 小端 目标轮速 rpm（符号表示方向） |
| 2 | `u8` 使能：1=驱动使能，0=停止/滑行；安全停机与未 ARM 时发送 0 |
| 3 | 保留 0 |
| 4..5 | `u16` 小端 相电流限值 mA，默认 3000（0x0BB8） |
| 6..7 | 保留 0 |

- 已测算例：wheel 1、rpm=−250、enable=1 → ID 0x201，字节 `06 FF 01 00 B8 0B 00 00`；wheel 0、rpm=147 → ID 0x200，字节 `93 00 01 00 B8 0B 00 00`；wheel 3 停止帧 → ID 0x203，字节 `00 00 00 00 B8 0B 00 00`。
- CAN 发送为软件队列 + 3 个硬件邮箱：`hw_can1_send()` 将帧放入 16 槽 FIFO（满时覆盖最旧帧以保留新样本），`hw_can1_tx_service()` 把队列搬到空闲邮箱（TME0..2）；main 每轮调用服务。`motor_can_send_wheels()` 在 armed→disarmed/失联停机跳变时调用 `hw_can1_cancel_tx()` 清空队列并请求中止未完成的邮箱，再发送四轮停机帧。主机不等待 ACK。若总线无收发器，邮箱可能停留在错误状态、队列会覆盖旧帧，但这属于未实测边界。**总线上是否有真实电机、500 kbit/s 位定时/120Ω 终端/SN65HVD230 电平、电机协议匹配均未实测；无电机反馈解析，`wheel_rpm` 遥测输出的是指令 rpm（开环估计），不是编码器实测。**

## 7. 目标构建（thumb-freestanding-eabi）

工具链：本机 `C:\ProgramData\anaconda3\python.exe -m ziglang`（ziglang 0.17.1，`zig cc --version` 输出 `clang version 22.1.8`）。不下载 HAL、不用 libc/libm，`-nostdlib -ffreestanding -Os -mcpu=cortex_m3`，入口 `Reset_Handler`。

```powershell
cd C:\Users\Administrator\Documents\deepseek-harness\default-workspace\pig-bear-robotz-repro
C:\ProgramData\anaconda3\python.exe firmware\build.py
```

流程：`zig cc -c` 编译 10 个目标 C 文件 → 取 zig 缓存中为 `thumb-freestanding-eabi` 生成的 `libcompiler_rt.a`（脚本自动按 `-rtlib=compiler-rt` 触发/定位）→ `zig ld.lld -m armelf -T ldscripts/STM32F103VET6.ld -Map=... --gc-sections` 链接 → 脚本解析 ELF 程序头生成 `.bin` 与 Intel HEX `.hex`，并读 ELF 节头写 `build/size.txt`。

**实测结果（`build/size.txt`，2026-12-29 10:52:32，Rev C 驱动/队列/PWM 降级修订后重建）：**

- 编译告警：**0**；链接无未定义符号（map 中无 `undefined`）。
- 入口 `Reset_Handler = 0x08000159`（thumb 位），ELF machine=40 (EM_ARM)。
- 向量表校验（从 `.bin` 前 304 字节读出）：初始 MSP = `0x20010000`，Reset = `0x08000159`，SysTick_Handler = `0x0800020F`，USART1_IRQHandler（向量索引 53）= `0x08000243`；与 `.map` 符号地址一致。

| 节 | VMA | 大小 (B) |
|---|---|---:|
| `.isr_vector` | 0x08000000 | 304 |
| `.text` | 0x08000154 | 13408 |
| `.ARM.exidx` | 0x08003528 | 64 |
| `.data` | 0x20000000 | 16 |
| `.bss` | 0x20000010 | 1812 |

- **FLASH 镜像（`.bin`）：13828 / 524288 字节（2.64%）**
- **RAM 静态：16 (.data) + 1812 (.bss) = 1832 / 65536 字节（2.80%，size.txt 报 RAM .bss 1816 含 4B heap 对齐）**，链接脚本额外断言保留 ≥4 KiB 栈。
- 产物：`firmware/build/pigbear_firmware.elf`、`.bin`、`.hex`、`.map`、`size.txt`；中间对象 `firmware/build/obj/*.o`（`_compiler_rt_trigger.*` 为探测 zig 运行时库的临时文件）。
- SHA-256（2026-12-29 10:52:32 本次构建）：
  - `pigbear_firmware.elf`：`048ca5a106c542a12933fef8da1e60e42b2f58dcad23b400c1362253175f9a74`
  - `pigbear_firmware.bin`：`3525a68e351a7817ba2275a44a04daa9486a3ecba3d3002189e16b0863036bd9`
  - `pigbear_firmware.hex`：`f9dcd29c5f53da06502fd533e823a8bd952510db6a78625c47d937b2be683adc`
  - `pigbear_firmware.map`：`59a63cf3dfc47db39db4281ea514bed4612d885af23ee54f2d2f71c81bc11222`

> 说明：Rev C 驱动/队列/MQ-2/PWM 纯函数抽取后于 2026-12-29 12:20:38 重新构建复核（二进制内容与哈希一致）；`.text` 13408 B、FLASH 13828 B、静态 RAM 1832 B；旧构建哈希不再适用。目标构建仅证明可编译链接，**不能代替实板验证**。

## 8. 宿主原生测试

```powershell
cd C:\Users\Administrator\Documents\deepseek-harness\default-workspace\pig-bear-robotz-repro
C:\ProgramData\anaconda3\python.exe firmware\tests\run_tests.py
```

脚本用 `python -m ziglang cc -std=c11 -O2 -Wall -Wextra` 把 `tests/test_firmware.c` 与 `protocol.c / math_utils.c / control.c / sensors.c / motor_can.c / drivers.c / board.c` 编译为 `firmware/build/host/test_firmware.exe` 并运行（不编译 `main.c`/启动文件/`string_compat.c`），随后运行 `--emit-frames` 让 C 编码器输出 6 种帧，与 `tests/reference_protocol.py`（按 `protocol/SPEC.md` 独立编写的纯 Python 参考实现）逐字节比对，并在 `protocol/test_vectors.json` 存在时校验其 CRC 向量与规范 HELLO 帧。完整日志保存到 `firmware/build/host/test_run_output.txt`。

**实测输出关键行（最后一次运行，退出码 0；完整日志见 `firmware/build/host/test_run_output.txt`）：**

```
[host-test] built build/host/test_firmware.exe (355328 bytes)
Summary: 25/25 test cases passed, 1351/1351 checks passed, 0 checks failed
[host-test] test binary exit code: 0
  [tilt] tripped at t=700 ms, pitch=30.07 deg, tilted_event=yes value=3007
  [filter] pitch after 1.0 s flat decay = 1.367 deg (from +10)
  [filter] blended after 0.5 s: pitch=6.303 deg (gyro +20dps), roll=-3.151 deg (gyro -10dps)
  [pid plant] 60->80 mm after 8 s: h=79.959 mm, max h=83.912 mm, peak u=401.00, final u=-1.81
  [pid plant] 80->50 mm after 8 s: h=50.064 mm, peak negative u=-603.29, final u=2.70
[cross-check] C encoder vs independent Python reference (tests/reference_protocol.py):
  PASS HELLO      len=16 aa550101000801010003001f00808099
  PASS HEARTBEAT  len=12 aa55010301042c010000852d
  PASS TELEMETRY  len=46 aa5501020226e803000083fffa00ceff58028a02bc02ee02182ef609b815d20493006dff94006cff0221c4009564
  PASS COMMAND    len=26 aa55010403120101f40106ff83ff0a0058022003e803b004e08c
  PASS ACK        len=11 aa55010504030302004627
  PASS EVENT      len=15 aa550106050702040078ecffff86a6
[cross-check] protocol/test_vectors.json (11407 bytes):
  PASS crc16(<empty>) = 0xFFFF
  PASS crc16(313233343536373839) = 0x29B1
  PASS crc16(41) = 0xB915
  PASS crc16(000102030405060708090a0b0c0d0e0f) = 0x3B37
  PASS HELLO seq=0 byte-identical to host canonical vector: aa550101000801010003001f00808099
[host-test] RESULT: ALL PASS
```

25 个测试用例覆盖：

1. `test_crc_vectors` — `"123456789"=0x29B1`、空串 `0xFFFF`、`00→0xE1F0`。
2. `test_encode_golden_hello_heartbeat` — HELLO/HEARTBEAT 黄金帧、字段、小端。
3. `test_encode_golden_telemetry` — TELEMETRY 38 字节负载逐字段、黄金帧、SPEC 示例 `F6 09`/`83 FF` 偏移校验。
4. `test_encode_golden_command_ack_event` — COMMAND/ACK/EVENT 黄金帧、`F4 01`、编码器输入校验（LEN=129、未知类型、错长度、小缓冲、NULL）。
5. `test_decode_rejects_malformed` — 坏 CRC/翻转/截断/尾随字节/坏前导/坏版本、typed decoder 类型长度检查。
6. `test_host_canonical_vectors` — 解析 `protocol/test_vectors.json` 6 条规范帧并逐字节重编码一致。
7. `test_parser_byte_by_byte` — 6 帧逐字节、TELEMETRY 全部 45 个二段切分点。
8. `test_parser_coalesced_and_noisy` — 3 字节分块/整块粘包、10 字节垃圾、假前导、重叠 `AA AA 55` 重同步与统计。
9. `test_parser_rejects_bad_candidates` — 坏 CRC、版本 2、未知 TYPE 0x7F、COMMAND 错 LEN=17、LEN=129、截断头（5 字节）后合法帧恢复、负载内含 `AA 55` 完整还原。
10. `test_boot_defaults` — 上电 IDLE/未使能/零输出/零故障。
11. `test_unarmed_restrictions` — 未 ARM 的线速度/角速度/悬挂目标 → INVALID/2 且零输出；零目标 MANUAL 未使能；IDLE 忽略 arm；非法模式 INVALID/1；撤 arm 立即去使能停机。
12. `test_arm_clamps_kinematics_and_suspension` — 线速度/角速度/姿态/高度限幅（含 20/120 边界与 0→保持当前高度）、四组差速运动学整数 rpm、悬挂 PID 方向、纯运动学函数精确值、保留 flag 位忽略、AUTO 模式。
13. `test_estop_priority` — ESTOP 最高优先级（带 arm/clear 也无效）、锁存、`EVENT 0x0005`、ESTOP_ACTIVE 拒绝、重复 ESTOP、clear_estop 单独/与 arm 同帧恢复、重新带 arm 使能。
14. `test_link_timeout_and_rearm` — 500 ms 整不触发、505 ms 触发安全停机 + bit4 + EVENT 0x0004(value=505)、单次上报、无 COMMAND 不超时、新 COMMAND 结束超时但需 clear_faults+arm、二次超时重新触发。
15. `test_environment_and_tilt_faults` — 超温/气体触发安全停机 + 事件 + 阻断 arm + clear_faults 不能绕过活故障 + 恢复 + 阈值边界；倾角滤波收敛 >30° 触发 + 事件 + 恢复；IMU 无效 fault bit0；电瓶欠压仅 warning、回差重复上报。
16. `test_watchdog_timeout_recovery` — 正常 kick 不误触发、300→1305 ms 停喂触发 bit6/安全停机、链路保持、恢复需 clear_faults+arm。
17. `test_suspension_feedback_invalid` — 反馈无效仅置 bit7 + PWM 中位、轮速不受阻；恢复反馈 + clear_faults 后 PID 重新生效。
18. `test_complementary_filter` — 首帧对齐、±pitch/±roll 方向、互补衰减、陀螺单独积分、0 g/2 g 判无效、混合响应。
19. `test_pid_clamp_antiwindup_convergence` — 首拍 802.0、正负饱和 ±1000、无积分饱和、纯积分累积 5.0、微分先行阻尼、闭环 60→80→50 mm 收敛与输出限幅。
20. `test_telemetry_conversion` — 姿态/偏航/高度/温度/湿度/气体/轮速/故障/模式缩放与协议往返。
21. `test_sensor_conversions` — MPU 换算、SHT30 CRC8(`BE EF→92`)、温度 `0x6666→25.0°C`、湿度 `0x8000→50%`、ADC、`BOARD_VBAT_DIVIDER=6.0`、电池 raw 1000→**4835 mV** / raw 4095→19800 mV / raw 0→0 mV、`BOARD_MQ2_DIVIDER=2.5`、MQ-2 raw 2048→AOUT 4126.007 mV→Rs 2118.253 Ω→标称 ppm 6685.989（另断言 ratio 1→300 ppm、2→75 ppm 等）。
22. `test_math_utils` — 自写 sqrt/atan2 精度与象限、fabsf。
23. `test_motor_can_frames` — 四轮 ID、rpm 小端、enable、电流限值、停止帧。
24. `test_board_pinout_table` — 29 个固定引脚逐项匹配且无重复。

## 9. 已验证 / 未验证清单

### 已验证（有产物 + 可复跑命令）

- [x] PigBear Link Protocol v1 编解码、CRC、流式解析（分片/粘包/垃圾/错误重同步），与独立 Python 参考和 host `protocol/test_vectors.json` 逐字节一致。
- [x] 目标交叉编译与链接：`thumb-freestanding-eabi` / `cortex_m3`，ELF/BIN/HEX/MAP 产物，向量表/入口/MSP 与 map 一致，0 告警。
- [x] 宿主测试 25/25 用例、1351/1351 断言通过（含 Rev C 分压常数 6.0 / 2.5 的期望回算，以及 72MHz/8MHz HSI 降级/16MHz 通用时钟的 PWM 参数与 20kHz 边界检查）。
- [x] 安全状态机：ESTOP 优先/锁存/清除、未 ARM 限制、500 ms 断链停机与 clear_faults+arm 重使能、超温/气体/倾角/IMU 故障、看门狗停喂触发与恢复、悬挂反馈无效降级、参数限幅。
- [x] 差速运动学、互补滤波方向与衰减、单级位置 PID 限幅/抗饱和/闭环收敛、遥测缩放、传感器纯换算、CAN 帧构造、引脚表。

### 未验证（仅代码存在或纯属假设）

- [ ] **实板运行**：未上电、未烧录、未接调试器；启动流程、链接后镜像在芯片上的真实执行均未验证。
- [ ] **时钟与启动**：HSE 8 MHz 起振等待超时/回退、PLL 72 MHz 锁定、Flash 2 等待周期、SysTick 1 ms、APB 分频仅按参考手册编写。
- [ ] **GPIO 复用/外设寄存器级驱动**：I2C1/I2C2 的 START/重复 START/BTF 读时序、USART1 RX/TX 中断环、ADC 校准/转换、SPI1、AFIO 重映射（CAN1、TIM3）均未用示波器/逻辑分析仪或实板验证。
- [ ] **PWM 时序**：TIM3 20 kHz/50% 中位/10%..90% 映射只按公式计算，未实测频率、占空比、极性和执行器方向。
- [ ] **传感器实读**：MPU6050（WHO_AM_I=0x68、DLPF/量程配置、轴方向、零偏）、SHT30（0x2400 单次测量、25 ms 后读、CRC）、MQ-2（Rev C 300k+200k 分压系数 2.5、R0/曲线未标定）、电池分压（Rev C 100k/20k = 6:1）均未实测；LSE/纽扣电池 Rev C 未安装，固件不依赖 LSE。
- [ ] **悬挂闭环实机**：目标端目前无高度反馈通道 → PWM 固定中位 + bit7；PID 仅宿主仿真（一阶模型）验证，未接真实执行器/负载/高度传感。
- [ ] **CAN 电机**：SN65HVD230 收发、500 kbit/s 位定时、终端电阻、电机控制器是否接受第 6 节自定义帧、轮速方向/极对数、电机过流反馈均未验证；遥测轮速为指令值开环估计。
- [ ] **硬件看门狗 IWDG**：LSI 频率公差、约 1 s 超时、复位后的实际重启恢复未验证；软件看门狗为宿主验证。
- [ ] **LCD / GPS / USB / 按键**：仅引脚和 SPI1/USART2 初始化；无 LCD 面板协议、无 NMEA 解析、无 USB 栈、按键仅有读取接口；未验证。
- [ ] **真实机器人运动学/几何与安全阈值**：65 mm 轮径、160 mm 轮距、30°/70 °C/1000 ppm/10 V 等默认参数未实测整定；主机通信经 ESP32 透传的吞吐/延迟、512 B TX 环在实链路上的丢帧率未验证。

## 10. 与 host/sim 的接口对齐说明（供 lead 集成）

- **固件版本/HELLO**：`fw 0.3.0`、caps `0x1F`、robot_class 1、max_payload 128；HELLO seq=0 与 host 规范向量 `aa550101000801010003001f00808099` 完全一致。
- **握手**：固件上电发一次 HELLO，收到主机第一条合法帧时再发一次；主机无需等待特定时机。
- **ACK 约定**：OK=0/detail 0；INVALID=3（detail 1 非法模式、2 MANUAL/AUTO 非零运动目标未带 arm）；FAULT=4（detail=`fault_flags`）；ESTOP_ACTIVE=2（detail 0）；ESTOP 命令本身 ACK OK 并上报 EVENT 0x0005。与 host-eng 消息所述约定一致。
- **超时语义**：任意合法 COMMAND 刷新 500 ms 计时；超时锁存 fault bit4 + EVENT 0x0004(level 1)；恢复需要 `clear_faults + arm`（仅带 arm 会被 ACK FAULT 拒绝）。与 host/sim 一致。
- **悬挂反馈**：固件目标端因固定引脚无高度反馈通道而以 `valid=false` 运行（PWM 中位 + fault bit7，不影响轮速）。若 sim 在收到 arm 命令后期望悬挂闭环动作，需要 lead 明确实板高度反馈来源（例如 CAN 执行器反馈）并在 `main.c` 提供 `control_set_suspension_feedback(..., true)`；否则实板只驱动四轮、悬挂保持中位。
- **硬件配合点（已与 Rev C 定稿对齐）**：VBAT 分压 **100k/20k = 6:1**、MQ-2 分压 **300k 串联 + 200k 对地（AOUT→ADC 0.4，ADC 回算 ×2.5）**、悬挂 PWM 为 50% 中位 ±40% 偏移的 20 kHz 信号、CAN 电机帧格式见第 6 节、Rev C **不装 32.768 kHz LSE/纽扣电池**（固件不依赖 LSE）；若后续原理图再改，改 `board.h`/`motor_can.c` 后重跑第 7、8 节命令即可。

## 11. 已知限制与后续工作

1. 将目标镜像在真实蓝板（STM32F103VET6）上烧录并做 bring-up：时钟、SWD、USART1 收发、I2C 传感器识别、ADC 标定、TIM3 PWM 测量、CAN 收发器波形逐项记录实测结果；当前所有"通过"仅指目标构建与宿主测试。
2. 明确悬挂高度反馈的硬件来源并接入 `control_set_suspension_feedback()`；在真实执行器上整定 PID 增益与限幅/中位映射。
3. 取得真实电机控制器 CAN 协议与轮速/电流反馈后替换第 6 节自定义帧，接入轮速遥测与电机过流故障位 bit1、`EVENT 0x0006`（目前预留未置位）。
4. 用标准气体与精密电源标定 MQ-2 的 R0/曲线与电池分压；在实机上整定倾角/超温/气体阈值。
5. 可选：LCD 面板驱动、GPS NMEA 解析、USB、按键功能；若需要主机晚连接后主动查询版本，可在协议层新增请求（当前仅上电与首帧两次 HELLO）。
