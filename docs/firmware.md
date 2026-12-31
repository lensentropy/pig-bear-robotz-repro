# STM32F103VET6 · Rev G

| 构建 | 输出目录 |
|---|---|
| `python firmware/build.py --rev-g` | `firmware/build/rev-g` |
| `python firmware/build.py --rev-g --leveling` | `firmware/build/rev-g-leveling` |

构建工具为 `requirements-dev.txt` 中的 Zig。两种配置都启用高度反馈与触点输入。第二种增加俯仰、横滚外环。调平前按 FL、FR、RL、RR 核对传感器零点、行程与电缸运动方向。

| 接口 | 引脚 | 参数 |
|---|---|---|
| MPU6050 | PB6 / PB7 | I²C1，100 kHz |
| SHT30、ADS1015 | PB10 / PB11 | I²C2，400 kHz，ADS1015 地址 0x48 |
| MQ-2、电池电压 | PA0 / PA1 | 分压还原系数 2.5、6.0 |
| 悬挂 | PC6 至 PC9 | TIM3，20 kHz，中位占空比 50% |
| 急停、驱动就绪 | PE0 / PE1 | 触点闭合为低，动力由外部接触器切断 |
| UART1 | PA9 / PA10 | 115200 8N1，ESP32 GPIO21 单向接收 |
| CAN1 | PB9 TX / PB8 RX | 500 kbit/s，标准帧 |

高度采集按 0.33–2.97 V 映射到 20–120 mm。高度反馈失效时，悬挂回中并撤销行走使能。触点断开时锁存急停。故障恢复后在待机状态分别解除急停、清除故障，再使能。

电机命令使用项目帧格式，ID 为 0x200 至 0x203，按四角顺序发送。8 字节负载中，第 0–1 字节为有符号目标 rpm，第 2 字节为使能，第 4–5 字节为限流值 mA，其余填零。多字节字段均为小端。外置驱动器需匹配对应的帧格式和电流上限。

[通信协议](../protocol/SPEC.md) · [接线表](../boards/rev-g/wiring.csv) · [引脚表](../firmware/include/board.h)
