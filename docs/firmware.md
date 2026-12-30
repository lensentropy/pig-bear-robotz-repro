# STM32F103VET6

## 1. 控制参数

四轮差速，轴距 360 mm，轮距 320 mm，轮径 120 mm。调平外环通过 control_attitude_loop_set_enabled 切换，目标中位 70 mm。

## 2. 协议实现（`protocol/SPEC.md`）

- 帧格式：`AA 55 | VERSION(0x01) | TYPE | SEQ | LEN | PAYLOAD[LEN] | CRC16(lo,hi)`，多字节小端。
- CRC-16/CCITT-FALSE：poly `0x1021`、init `0xFFFF`、输入/输出不反转、xorout `0x0000`，覆盖 `VERSION..PAYLOAD` 的 `4+LEN` 字节；校验向量 `"123456789" → 0x29B1`。
- 负载长度固定：HELLO 8、TELEMETRY 38、HEARTBEAT 4、COMMAND 18、ACK 3、EVENT 7；最大负载 128。
- 流式解析器 `pb_parser_t`：
  - 逐字节送 (`pb_parser_feed_byte`) 或整块送 (`pb_parser_feed`) 均可；任意切分、粘包、帧前垃圾、重叠 `AA AA 55`、帧内出现 `AA 55` 均正确处理。
  - 非法前导/版本≠1/未知 TYPE/长度不符/CRC 错：只丢弃当前首字节并从下一字节重新寻找 `AA 55`（不会吞掉后续合法帧）；统计 `frames_ok / frames_rejected / bytes_discarded`。
  - 一次完整帧 `pb_decode_frame` 为严格模式：`frame_len` 必须恰好等于 `10+LEN`。
- 六种消息按类型编解码；保留字段发送置 0、接收忽略。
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

- 目标端软浮点/ARM EABI 辅助函数来自 zig 自带的 `libcompiler_rt.a`（map 中可见 `__aeabi_fmul/__aeabi_fadd/__aeabi_fdiv/__aeabi_f2iz` 等，无 `sqrtf/atan2f/printf/malloc` 依赖）。

## 4. 板级与引脚分配

MCU：STM32F103VET6（LQFP100，Cortex-M3，512 KiB Flash，64 KiB SRAM）。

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

### 4.1 板级参数

| 项目 | 固件取值 / 行为 | 说明 |
|---|---|---|
| 电池分压 `BOARD_VBAT_DIVIDER` | `6.0` | **Rev C 实际：100 kΩ 上 / 20 kΩ 下**，`(100+20)/20 = 6.0`；`Vbat = Vadc × 6`，3.3 V 满量程对应 19.8 V |
| MQ-2 模拟分压 `BOARD_MQ2_DIVIDER` | `2.5` | **Rev C 实际：300 kΩ 串联 + 200 kΩ 对地**，AOUT→ADC 比例 `20/50 = 0.4`，固件 `ADC→AOUT` 回算倍率 `2.5`（`AOUT = Vadc × 2.5`，5 V AOUT 对应 ADC 2.0 V） |
| MQ-2 换算 | `Rs = RL_eff×(Vcc−Vout)/Vout`，`RL_eff = 10k‖(300k+200k) = 9803.9216 Ω`、`Vcc=5 V`、标称 `R0=10 kΩ`；`ppm = 300×(R0/Rs)²` | **未标定的近似占位曲线**，实板必须用标准气体标定；固件 `BOARD_MQ2_RL_OHM=9803.9216f` 已与 Rev C 硬件一致 |
| 悬挂 PWM 语义 | 20 kHz（PSC=2, ARR=1199）；有符号指令 −1000..+1000 permille → CCR 120..1080（占空比 10%..90%，中位 50% CCR=600）；保护范围 0..1199 | 面向"50% 中位、占空比双向偏移"的 H 桥/双向执行器驱动；若实际驱动器是单向前进或其他语义，改 `drivers.c` 映射并重编 |
| 悬挂反馈 | control_set_suspension_feedback | valid=false 时置位 bit7，PWM 中位 |
| 轮径 / 轮距 | `CTRL_WHEEL_RADIUS_M=0.060`（Ø120 mm）、`CTRL_TRACK_WIDTH_M=0.320`（320 mm） | 在 `control.h` 改 |
| MPU6050 安装方向 | 芯片 X=车头、Y=车身左、Z=向上；±4 g（8192 LSB/g）、±500 °/s（65.5 LSB/(°/s)）、DLPF ~44 Hz、输出 200 Hz、PWR_MGMT_1=0x01 | 若贴装方向不同需改 `sensors.c` 的轴映射；`pitch + = 抬头`、`roll + = 右侧下倾` |
| SHT30 | 地址 0x44（7-bit），单次高重复性无时钟拉伸命令 `0x2400`；启动后 25 ms 非阻塞读取；CRC8（poly 0x31）校验 | 读取失败保留上次值、`temp_valid=false` |
| 安全阈值 | 倾角 >30.00°、温度 >70.00 °C、气体 >1000.0 ppm、电池 <10000 mV（警告事件，带 10500 mV 回差恢复）、看门狗 1000 ms、指令超时 500 ms | 均为固件默认值，**未在实机整定** |
| 四轮/悬挂顺序 | FL, FR, RL, RR（索引 0..3） | 轮速左右分组：左=FL/RL，右=FR/RR |
| 电机 CAN 协议 | 见第 6 节 | 仓库无真实电机控制器协议文档，此格式为工程内部定义 |

**Rev C 硬件定稿对齐记录（初版 2026-12-28；Rev C 更新 2026-12-29）：**

其余引脚、AFIO 重映射、TIM3 PWM 语义、CAN 帧格式与硬件定稿完全一致，未改动。

## 5. 控制与安全设计

### 5.1 模式与故障

- 模式：`0 IDLE`、`1 MANUAL`、`2 AUTO`、`3 ESTOP`。
- 故障位（与 TELEMETRY `fault_flags` 一致）：
  - bit0 IMU：MPU6050 无响应/读取失败（阻断 arm；无对应 EVENT 码，仅故障位）。
  - bit1 电机过流：预留位，v1 未接入真实电机电流反馈（无代码会置位）。
  - bit2 超温：温度 >70 °C，`EVENT 0x0001 level=2 value=0.01°C`。
  - bit3 气体超限：>1000 ppm，`EVENT 0x0002 level=2 value=0.1 ppm`。
  - bit4 链路超时：>500 ms 无合法 COMMAND，`EVENT 0x0004 level=1 value=ms`；锁存到 `clear_faults`。
  - bit5 倾角超限：|pitch| 或 |roll| >30°，`EVENT 0x0003 level=2 value=0.01°`。
  - bit6 看门狗：`control_tick` 距上次 `control_watchdog_kick` >1000 ms（无独立 EVENT 码，仅故障位 + 安全停机）。
  - bit7 悬挂反馈故障：高度反馈无效；**只关闭悬挂输出（PWM 中位）**，不阻断轮速。
- 可恢复故障清理由 `clear_faults` 完成；对仍然存在的超温/气体/倾角/IMU 条件，同一命令的 arm 评估会立即重新锁存并返回 `ACK FAULT`（不会"清一下就带病上电"）。电瓶欠压仅上报 `EVENT 0x0007 level=1 value=mV`（带 10.5 V 回差），不置故障位、不阻止 arm。
- 使能时的阻断故障 = `IMU | MOTOR_OC | OVER_TEMP | GAS | LINK_TIMEOUT | TILT | WATCHDOG`；任何阻断故障在 MANUAL/AUTO 出现都会立即进入 IDLE 安全停机（去使能、零轮速、PWM 中位、PID 复位）。
- 软件看门狗超时后重新 `kick` 只恢复节拍，不清故障；需 `clear_faults + arm` 才能重新运动。

### 5.2 指令缩放与限幅

| 字段 | 协议单位 | 固件限幅 | 换算/说明 |
|---|---|---|---|
| `linear_mmps` | 0.001 m/s | ±1.500 m/s | `/1000` 后限幅 |
| `angular_mrps` | 0.001 rad/s | ±2.000 rad/s | `/1000` 后限幅 |
| `pitch_cdeg` / `roll_cdeg` | 0.01° | ±30.00°（与倾角保护阈值一致） | `/100` |
| `suspension_dmm[4]` | 0.1 mm | 非零值限幅到 **20.0..120.0 mm**；`0` 表示无显式目标 → 保持当前反馈高度（限幅到 20..120；当前值不在范围内则用 70.0 mm） | `/10` |

### 5.3 差速运动学

`v_L = v − ω·W/2`，`v_R = v + ω·W/2`；`rpm = v/(2πr)·60 = v·30/(π·r)`；`FL=RL=v_L`、`FR=RR=v_R`，四舍五入到整数 rpm（int16 饱和）。`W=0.320 m`、`r=0.060 m` → 系数 `K=30/(π·0.060)=159.1549 rpm/(m/s)`。

### 5.4 姿态互补滤波

- 输入：`control_set_imu()` 提供机体系比力（g）与角速度（dps，控制系方向）；MPU6050 寄存器换算：`accel/8192`、`gyro/65.5`；`gyro_roll=+raw_x`、`gyro_pitch=−raw_y`、`gyro_yaw=+raw_z`。
- 加速度合法判据：`0.75 g < |a| < 1.25 g`；不合法时只做陀螺积分（`acc_usable=false`）。
- 公式：`pitch_acc = atan2(ax, sqrt(ay²+az²))`、`roll_acc = atan2(ay, az)`；首次合法加速度样本直接对齐，之后 `angle = α(angle + gyro·dt) + (1−α)·angle_acc`，`α = τ/(τ+dt)`，`τ=0.5 s`，dt=5 ms → α≈0.9901。
- 倾角保护：俯仰角或横滚角的绝对值超过 30° 时锁存 TILT 并停机。

### 5.5 串级悬挂控制

姿态外环将俯仰和横滚误差转换为四角高度偏置。叠加偏置超过 50 mm 时，按轴距和轮距分配可用行程，位置内环独立输出四路 PWM。

- 位置误差直接生成带符号 PWM（permille −1000..+1000，对应 CCR 120..1080）；每轮独立 `ctrl_pid_t`。
- 增益（`control.h`）：`Kp=20.0 permille/mm`、`Ki=10.0 (permille/mm)/s`、`Kd=0.50 permille/(mm/s)`，输出限幅 ±1000；微分作用在测量值上（`−Kd·d(meas)/dt`，限幅 ±250），避免目标阶跃微分冲击。
- 条件积分抗饱和：`cand = P + I_try + D` 超过上限且误差为正（或低于下限且误差为负）时不累加积分；饱和期间积分保持 0，误差撤除立即回到 0；非饱和时纯积分 10 步累积 5.0（`0+10·10·0.005·10`）。
- 悬挂反馈无效时：PWM 全 0（中位），PID 复位，`fault bit7` 置位；轮速仍按指令输出。

### 5.6 看门狗

控制任务每 5 ms 更新计时，超过 1000 ms 进入停机状态。

- 软件看门狗：main 每拍控制循环调用 `control_watchdog_kick()`；`control_tick()` 若发现距上次 kick >1000 ms（例如控制任务 300 ms 后停喂、指令仍持续到达至 1300 ms）→ 在 1305 ms 触发 `watchdog_trips=1`、置 `fault bit6`、强制 IDLE/未使能/零输出/悬挂中位；重新 kick 后节拍恢复但必须 `clear_faults+arm` 才能再次驱动。正常每 5 ms kick 时 300 ms 内不误触发。

## 6. CAN1 电机命令帧（项目帧格式）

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
