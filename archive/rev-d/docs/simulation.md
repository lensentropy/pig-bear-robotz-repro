# 运动与导航仿真

## 1. 目录与模块

| 路径 | 作用 |
|---|---|
| `protocol/pigbear_protocol.py` | PigBear Link Protocol v1 纯标准库参考实现：CRC-16/CCITT-FALSE、6 种消息编解码、`StreamParser` |
| `protocol/test_vectors.json` | 由 `tests/make_test_vectors.py` 生成的黄金向量（CRC、6 条完整帧、7 条负向帧、6 个流式恢复场景） |
| `protocol/SPEC.md` | 协议 API、常量、缩放、错误码、向量结构与安全语义 |
| `sim/scenarios.py` | `Scenario` / `Injection` 与 10 个确定性预设场景 |
| `sim/environment.py` | 虚拟环境：温度、湿度、MQ-2 气体、电池、地形坡度；`AlarmThresholds` 默认阈值 |
| `sim/suspension.py` | 四路独立二阶主动悬挂执行器、pitch/roll 目标映射、几何倾角测量 |
| `sim/kinematics.py` | 四轮差速运动学：速度一阶滞后、轮速 rpm、平面位姿、场地边界 |
| `sim/safety.py` | 安全状态机：arm、ESTOP 锁存、500 ms 超时、故障锁存、限幅、ACK 约定 |
| `sim/robot_sim.py` | `RobotSimulator` 固定步长模型 + CLI（`python -m sim.robot_sim`） |
| `sim/server.py` | 真实 TCP 服务（固定步长线程 + `select` 事件循环；每客户端 HELLO/HEARTBEAT/TELEMETRY/ACK/EVENT） |
| `sim/demo.py` | 无界面闭环演示：内置仿真 + 上位机后端 + A* + DWA 到达目标 |
| `host/pigbear_host/navigation.py` | 栅格 A*（8 邻域、禁止切角、可选安全余量膨胀）+ DWA 局部避障 + `NavigationController` |
| `host/pigbear_host/*` | 真正的 PyQt5 监控上位机（见 [host.md](host.md)） |
| `tests/` | 84 个 pytest 用例：协议、仿真、导航、上位机后端、真实 TCP 端到端、离屏真实窗口 GUI |
| `ros2_ws/` | ROS 2 源码脚手架（**本机未安装 ROS 2，未构建、未运行**） |

## 2. 启动命令

在仓库根目录 `pig-bear-robotz-repro` 执行（`sim/__init__.py` 与 `host/pigbear_host/__init__.py` 会自动把 `protocol/` 等加入 `sys.path`，无需额外设置 PYTHONPATH）：

```powershell
# 默认监听 tcp://127.0.0.1:8765，场景 normal，seed 42，dt=0.01s，TELEMETRY 20Hz，HEARTBEAT 5Hz
python -m sim.robot_sim --port 8765
```

可选参数（`python -m sim.robot_sim --help`）：

| 参数 | 默认 | 说明 |
|---|---|---|
| `--host` / `--port` | `127.0.0.1` / `8765` | 绑定地址；`--port 0` 由系统分配临时端口并在启动日志打印实际端口 |
| `--scenario` | `normal` | `normal / demo / overtemp / gas / tilt / battery_low / humidity / motor_overcurrent / suspension_fault / estop` |
| `--seed` | 场景默认 `42` | 传感器噪声 RNG 种子（仅 `noise_std > 0` 时使用；默认无噪声） |
| `--dt` | `0.01` | 固定仿真步长（秒） |
| `--telemetry-hz` / `--heartbeat-hz` | `20` / `5` | 出站周期帧频率 |
| `--inject AT:KIND[:VALUE]` | 无 | 追加定时注入，可重复，例如 `--inject 1.5:overtemp:85 --inject 3:gas:900` |
| `--duration` | `0`（一直运行） | 运行指定秒数后自动退出（便于脚本 / CI） |
| `--quiet` | 关 | 不打印启动日志 |

示例：

```powershell
python -m sim.robot_sim --port 8765 --scenario overtemp --seed 42
python -m sim.robot_sim --port 0 --scenario demo --inject 2.0:tilt:9.0
python -m sim.demo                                      # A* + DWA 闭环演示（内置临时端口仿真）
python -m sim.demo --goal 4.0 2.2 --timeout 30 --print-every 2
python -m sim.demo --url tcp://127.0.0.1:8765           # 连接已在运行的仿真器
```

`[pigbear-sim] listening on tcp://127.0.0.1:<临时端口> scenario=normal seed=42 dt=0.01 telemetry=20.0Hz heartbeat=5.0Hz`。

```text
[demo] connected tcp://127.0.0.1:60472 (scenario=normal, seed=42)
[demo] HELLO firmware v0.3.0 caps=0x001F
[demo] goal requested (4.0, 2.2) -> A* grid goal (4.100000000000001, 2.3000000000000007)
[demo] t= 0.07s mode=0 pose=(+0.00,+0.00,+0.00) nav=track path=9 v=0.70 w=+0.34 gas=18.0ppm
[demo] t= 2.12s mode=2 pose=(+1.36,+0.18,+0.19) nav=track path=7 v=0.70 w=+0.34 gas=18.0ppm
...
[demo] result: REACHED goal=(4.10,2.30) dist=0.133m elapsed=8.37s samples=34 nav_status=reached replans=10 fault_flags=0x00
```

即真实 TCP + 固定步长仿真 + 上位机后端 + A* 全局路径 + DWA 局部避障在演示地图上 **8.37 s 到达目标，终点距离 0.133 m（容差 0.15 m），无故障锁存**。

## 3. 仿真模型

### 3.1 四轮差速运动学（`sim/kinematics.py`）

- 左右轮速：`v_L = v − ω·track/2`，`v_R = v + ω·track/2`；`wheel_rpm[i] = round(v_i / (2πr) · 60)`，顺序 FL/FR/RL/RR（左=FL/RL，右=FR/RR）。
- 机体速度对目标做时间常数 `τ = 0.06 s` 的一阶滞后（轮子加速过程）；位姿用中点法积分并归一化航向到 `[-π, π]`，超出虚拟场地时钳位在边界（场地边界仅限位，真实障碍避让由上位机 DWA 在栅格地图上完成）。
- 任何安全停机（未 arm、IDLE、ESTOP、故障撤销使能、看门狗超时）都在**同一仿真 tick 立刻硬停**：`v = ω = 0`，轮速 rpm 遥测立即为 0，位姿不再积分。

### 3.2 四路主动悬挂（`sim/suspension.py`）

- 每个执行器（FL/FR/RL/RR）独立二阶系统：`h'' + 2ζω_n·h' + ω_n²(h − r) = 0`，默认 `ω_n = 12 rad/s`、`ζ = 0.7`（欠阻尼，阶跃响应约 4.6% 超调），固定步长半隐式 Euler + 确定性子步（`ω_n·h ≤ 1/20`），物理限位 10–130 mm，初始高度 60 mm。
- 目标映射：`base_i = clamp(suspension_target_mm[i], 20, 120)`；`pitch_target_deg` / `roll_target_deg` 限幅 ±15°，提供几何调平偏置
  `delta_FL = +0.5·wheelbase·tan(pitch) + 0.5·track·tan(roll)`（FR 取 `+pitch −roll`，RL 取 `−pitch +roll`，RR 取 `−pitch −roll`），有效目标 `r_i = clamp(base_i + delta_i, 20, 120)`。
- 测量倾角为实际高度刚性平面几何 + 地形坡度：
  `pitch = terrain_pitch + atan2(front_avg − rear_avg, wheelbase)`（正 = 抬头），
  `roll = terrain_roll + atan2(left_avg − right_avg, track)`（正 = 左侧抬高）。
  因此对称 60 mm + `pitch_target=5°` 稳态四轮约 `[75.75, 75.75, 44.25, 44.25] mm`、测得俯仰约 `5.0°`；地形坡度直接叠加到测量倾角上。
- 悬挂目标在未使能时保持上一次被接受的值（不塌回 0）；上电默认 60 mm。

### 3.3 虚拟环境（`sim/environment.py`）

- 固定步长精确指数趋近：`x += (target − x)·(1 − exp(−dt/τ))`，确定性只依赖固定 dt 与场景参数；默认 `noise_std = 0`，噪声仅在显式设置时用 `random.Random(seed)` 生成（同 seed 同序列）。
- 温度：环境目标 + 轻度自热 `1.2·(v/1.5)² + 0.15·(|ω|/2)² °C`；场景默认 `temp_tau_s=0.9`（overtemp 场景 0.35）。
- 湿度：独立一阶通道，`humidity_tau_s` 默认 1.5 s。
- MQ-2 气体：一阶趋近目标浓度（默认 `gas_tau_s=0.5`，gas 场景 0.3）；无实际气体动力学/温湿度交叉灵敏度。
- 电池：默认 12400 mV；连续耗电 `0.02 + 1.2·|v|/1.5 + 0.08·|ω|/2 mV/s`；注入 `battery_low` 时改为按 `τ=0.25 s` 一阶跌落到指定电压。
- 倾角来源见 3.2；地形坡度由场景 / `tilt` / `roll` 注入设置。

### 3.4 默认报警阈值（`AlarmThresholds`，可由构造参数覆盖）

| 量 | 警告（level=1） | 错误（level=2） | 协议动作 |
|---|---|---|---|
| 温度 | ≥ 55 °C | ≥ 70 °C | 错误：fault bit2，EVENT `0x0001`，撤销使能并锁存；警告仅 EVENT（level 1） |
| MQ-2 气体 | ≥ 300 ppm | ≥ 600 ppm | 错误：fault bit3，EVENT `0x0002`，撤销使能并锁存；警告仅 EVENT |
| 车身倾角 max(\|pitch\|,\|roll\|) | ≥ 8° | ≥ 12° | 错误：fault bit5，EVENT `0x0003`，撤销使能并锁存；警告仅 EVENT |
| 电池 | ≤ 11.2 V（11200 mV） | ≤ 10.5 V（10500 mV） | EVENT `0x0007`；错误同时阻断 ARM（协议无电池故障位），不置 fault bit |
| 湿度 | ≥ 85 %RH | ≥ 95 %RH | 仅**上位机提示**（协议无湿度事件码 / 故障位；`EnvironmentModel.humidity_alarm()` 可查询） |
| 电机过流（仅注入） | — | 注入 8500 mA（阈值常量 8000 mA） | fault bit1，EVENT `0x0006`，撤销使能 |
| 悬挂 / IMU / 看门狗故障（仅注入） | — | — | 分别 fault bit7 / bit0 / bit6，无对应 EVENT 码，撤销使能 |

### 3.5 场景预设与注入（`sim/scenarios.py`）

| 场景 | 默认注入（模拟时间 `at_s`） | 预期结果 |
|---|---|---|
| `normal` | 无 | 24.5 °C / 48 %RH / 18 ppm / 12.4 V 基线 |
| `demo` | 1.2 s：气体升至 340 ppm | 约 2.0 s 进入警告带，仅 level=1 的 `0x0002`，无故障位、不撤销使能（GUI 截图用） |
| `overtemp` | 0.8 s：温度目标 85 °C | 警告 → 错误 EVENT `0x0001`，约 1.28 s 锁存 bit2，正在驱动的机器人自动撤销使能并硬停 |
| `gas` | 0.8 s：气体目标 900 ppm | 警告 → 错误 EVENT `0x0002`，约 1.12 s 锁存 bit3 |
| `tilt` | 0.8 s：地形俯仰 +16° | 立即超 12° → EVENT `0x0003`，锁存 bit5 |
| `battery_low` | 0.8 s：电池跌至 10.2 V | 约 1.0 s 警告、约 1.62 s 错误 EVENT `0x0007`；ARM 被 FAULT 阻断，无故障位 |
| `humidity` | 0.8 s：湿度目标 92 %RH | 仅 `humidity_alarm()` 警告，无协议 EVENT / fault bit |
| `motor_overcurrent` | 0.8 s：注入 8500 mA | bit1，EVENT `0x0006`（value=8500），自动停机；`clear_faults+arm` 可恢复 |
| `suspension_fault` | 0.8 s：bit7 | 锁存 bit7，无 EVENT；`clear_faults+arm` 可恢复 |
| `estop` | 0.8 s：触发 ESTOP | 锁存急停，EVENT `0x0005`，立即零轮速 |

`--inject AT:KIND[:VALUE]` 支持 kind：`overtemp`、`gas`、`humidity`、`tilt`、`roll`、`battery_low`、`estop`、`motor_overcurrent`、`suspension_fault`、`imu_fault`、`watchdog`。测试中还构造了自定义 `Scenario`（例如气体脉冲 900→18 ppm 用于验证“清除故障后恢复”、带噪声场景验证 seed 确定性）。

## 4. 安全状态机（`sim/safety.py` + `RobotSimulator`）

- **上电**：`IDLE(0)`、未使能、未急停、无故障；遥测初始悬挂 60 mm、轮速 0、温度 24.5 °C（normal）、电池 12400 mV。
- **未 ARM 不动**：`COMMAND` 只有带 `arm` 位且 `mode_target ∈ {MANUAL, AUTO}` 才会被接受；纯 IDLE（全零目标）被接受并保持停机，悬挂保持上次目标。仿真器约定 MANUAL/AUTO 缺 `arm` 一律回 `INVALID`，detail=2（固件对“缺 arm 且全零目标”的 MANUAL/AUTO 回 OK 保持未使能；上位机未使能时只发 IDLE，因此两端互操作一致）。
- **使能是电平触发**：已使能期间每条 COMMAND 都必须带 `arm`；后续某条不含 `arm` 即撤销使能回 IDLE（速度目标清零，滑行/衰减入 IDLE；IDLE 后同 tick 硬停）。
- **ESTOP 最高优先级**：`mode_target=3` 即使同时带 `arm/clear_estop/clear_faults` 与运动目标也先锁存急停（重复 ESTOP 不重复 EVENT）；之后所有未带 `clear_estop` 的非 ESTOP 命令回 `ESTOP_ACTIVE(2)`；`clear_estop` 清除后为 IDLE 且未使能，可同帧附带 ARM（仍按常规检查故障）。ESTOP 期间 `last_cmd_time` 也刷新，但看门狗仅在使能 / MANUAL / AUTO 状态生效。
- **500 ms 看门狗**：任意 CRC 合法 COMMAND 刷新链路计时；在已使能 / MANUAL / AUTO 下，`now − last_cmd_time > 0.5 s` 时（严格大于，0.50 s 整不触发）目标速度清零、撤销使能、回 IDLE、锁存 `fault bit4`、发一次 EVENT `0x0004`（value=超时毫秒差）。之后必须 `clear_faults + arm` 才能恢复。
- **故障锁存**：超温 / 气体 / 倾角 / 电池错误 / 注入故障置位对应 fault bit，立即撤销使能并零目标，发对应 EVENT（若存在事件码）；`clear_faults` 清除锁存，但当前仍存在的物理超限条件会在同一命令处理中重新锁存并阻止 ARM（测试覆盖过温持续时 `clear_faults+arm` 仍 FAULT）。电池错误无对应 bit，命令携带 `clear_faults` 也无法解除，只有电压恢复才能重新使能。
- **断链保底**：最后一个 TCP 客户端断开时服务端立刻调用 `robot.on_link_lost()`：若处于使能态则撤销使能、零目标、锁存 bit4 并发 EVENT `0x0004`；若本来就未使能则保持安全。多个客户端时单客户端断开不立即停机，但 500 ms 无 COMMAND 看门狗仍会保护。
- **限幅（机器人侧强制）**：线速度 ±1.5 m/s、角速度 ±2.0 rad/s、悬挂目标 20–120 mm、俯仰/横滚目标 ±15°；`clear_faults` 与 `arm` 位同帧可用。ACK `detail`：OK=0；ESTOP_ACTIVE=0；INVALID=1 非法模式 / 2 缺 arm；FAULT=当前故障位掩码（仅电池错误阻断时为 0）。

## 5. TCP 服务（`sim/server.py`）

- 单后台线程用 `select` 同时处理监听 socket 与客户端 socket；固定仿真步长 `dt` 按墙钟推进（每次循环最多追 100 拍，长时间卡顿后丢弃积压并把节拍对齐到当前墙钟）。
- 每个客户端连接后立刻收到 **HELLO（该连接序号 0）**，之后按 20 Hz 发 **TELEMETRY**、5 Hz 发 **HEARTBEAT**；出站帧使用每连接独立递增 SEQ（0..255 回绕），`StreamParser` 处理任意分片输入。
- 收到合法 COMMAND：调用 `robot.handle_command(cmd, frame.seq)` 并回复 `ACK(acked_seq=frame.seq, status, detail)`；EVENT 广播给所有在线客户端；未知 / 非 COMMAND 客户端帧忽略。
- 事件产生在 tick 内时先于该 tick 的 TELEMETRY 发送。
- `RobotServer(host, port=0, scenario=..., seed=..., config=RobotConfig(...), telemetry_hz=..., heartbeat_hz=...)` 可在线程内直接启动，`server.port` 返回实际端口；`server.start()/stop()`；`snapshot()` 提供调试信息。默认 CLI 端口 8765。
- 服务只绑定本机回环，无认证 / 加密，按 SPEC 仅用于本机 / 实验室演示，不应暴露到不可信网络。

## 6. 导航闭环数据流

```text
AUTO 模式 + ARM（host / ROS2 导航节点）
  host/pigbear_host/client.py  RobotClient
    ├─ 20 Hz 读 TELEMETRY → 由 wheel_rpm/半径 与 yaw_rate 航位推算 pose (x,y,θ)（协议无 x/y/yaw 字段！）
    ├─ NavigationController.update(pose, now)
    │    ├─ A*：每 0.8 s 或路径为空时在 60×40 @0.2 m 栅格上重规划（robot_radius=0.20 m → 障碍膨胀 2 格）
    │    └─ DWA：7 个线速度 × 15 个角速度采样，1.2 s 前向预测轨迹，逐姿态圆-栅格/边界碰撞检查，安全弧打分
    └─ 10 Hz COMMAND(mode_target=AUTO, flags=ARM, linear/angular = DWA 输出) → TCP → RobotSimulator
         └─ 500 ms 看门狗；未收到/被拒绝则自动安全停机
```

DWA 安全保证（`host/pigbear_host/navigation.py`）：每条候选轨迹在 `predict_time_s=1.2 s`、`sim_dt=0.05 s` 的每个姿态上用半径 `0.20 m` 的圆对障碍栅格和地图边界做碰撞检测；有碰撞的候选直接丢弃；全部候选碰撞时返回 `v=ω=0` 的 `stop`（轨迹仅当前安全位姿）。若起始位姿本身已碰撞，返回 `safe=False, trajectory=[]` 的空碰撞扩展，绝不返回含碰撞姿态的轨迹。`tests/test_navigation.py::test_dwa_never_returns_colliding_trajectory_on_random_maps` 对 18 张随机地图逐条断言 `trajectory_is_safe`。
