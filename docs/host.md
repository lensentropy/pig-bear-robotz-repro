# 上位机（PyQt5 监控与导航闭环）与导航（host-eng 交付：task-2）

> **当前层次：工程跑通（真实 PyQt5 控件 + 真实 TCP 仿真器联调 + 自动化测试），非实机验证。**
> 运行环境：Windows，`C:\ProgramData\anaconda3\python.exe` 3.13.5，PyQt5 5.15.2、pytest 8.3.4、pyserial 3.5、numpy 2.1.3。
> **本文与截图中的遥测均来自仿真器 `sim.robot_sim`（`demo` 场景，注入的是警告带气体浓度），不是实机数据；真实串口、实板、ROS 2 均未测。**

## 1. 启动命令

在仓库根目录 `pig-bear-robotz-repro` 下（推荐，自动处理 `sys.path`）：

```powershell
# 1) 启动仿真器（另开一个终端；默认 tcp://127.0.0.1:8765）
C:\ProgramData\anaconda3\python.exe -m sim.robot_sim --port 8765

# 2) 启动真实 PyQt5 上位机
C:\ProgramData\anaconda3\python.exe -m host.pigbear_host
# 或启动即自动连接 TCP：
C:\ProgramData\anaconda3\python.exe -m host.pigbear_host --connect --host 127.0.0.1 --port 8765
# 或预填/自动连接串口（本机无串口硬件，未实测成功路径）：
C:\ProgramData\anaconda3\python.exe -m host.pigbear_host --serial COM3 --baud 115200 --connect-serial
```

等价入口（都在写范围内）：

```powershell
# 设置 PYTHONPATH 后以 pigbear_host 包名运行
$env:PYTHONPATH = "host;protocol"
C:\ProgramData\anaconda3\python.exe -m pigbear_host
# 便捷脚本
C:\ProgramData\anaconda3\python.exe host\run_host.py --connect
```

> **无显示 / 离屏运行字体提示**：在 Windows 上使用 `QT_QPA_PLATFORM=offscreen` 时，conda 自带 PyQt5 的 offscreen 插件默认去 `C:\ProgramData\anaconda3\Library\lib\fonts` 找字体（不存在），会导致中文 / 所有文字不渲染。`host/pigbear_host/gui.py` 在 Windows 下若未设置 `QT_QPA_FONTDIR` 会自动指向 `%WINDIR%\Fonts`；`tests/conftest.py` 也显式设置 `QT_QPA_PLATFORM=offscreen` 与 `QT_QPA_FONTDIR=C:\Windows\Fonts`。在正常桌面平台（windows 插件）直接运行不需要该设置。

## 2. 界面与截图

![PIG-BEAR 上位机真实窗口截图（离屏测试对线程仿真器 demo 场景实时运行后 QWidget.grab 保存）](screenshots/host_dashboard.png)

> 上图由 `tests/test_gui.py::test_dashboard_live_sim_controls_export_and_screenshot` 真实运行 `MainWindow`（`QT_QPA_PLATFORM=offscreen`，1520×940），连接线程版 `RobotServer(scenario="demo")` 真实 TCP 端口，点击/操作真实控件（连接 TCP → MANUAL → ARM → 设置速度/悬挂/俯仰 → AUTO → 在地图上用鼠标左键点击设目标）后，调用 **`QWidget.grab().save("docs/screenshots/host_dashboard.png")`** 直接保存的窗口图像（PNG，约 220 KB，1520×940）。图像非伪造、非 HTML 截图；测试同时断言 PNG 非空、尺寸正确、采样颜色数 > 60、地图子控件也是真实渲染。画面中的 `MQ-2 气体 340 ppm` 警告来自 `demo` 场景在 1.2 s 时注入的 340 ppm 气体（仅警告带，不锁存故障、不撤防），不是实测环境值。

界面布局（三栏 + 顶栏）：

| 区域 | 内容 |
|---|---|
| 顶栏 | 标题、副标题、连接状态药丸（`● 已连接` / `● 链路超时` / `● 未连接`）、固件 / RX 帧数 / 已发命令 / 解析错误计数 |
| 连接条 | TCP 主机 + 端口、`连接 TCP`、`断开`；串口名（COM3）+ 波特率（115200）、`连接串口`；`导出 CSV`、`导出 HTML 报告` |
| 左栏上：地图卡片 | `MapView`（QPainter 自绘）：占用栅格与四个障碍块、1 m 网格线、坐标刻度、里程计轨迹（绿色）、A* 全局路径（青色折线 + 节点）、DWA 预测轨迹（橙色虚线 + 终点圆）、目标十字标记、机器人车体/四轮/朝向箭头与位姿晕圈、模式/导航/A*+DWA 状态与速度覆盖标签、图例；左键点击地图设置目标；`清除目标` 按钮 |
| 左栏下：历史曲线卡片 | `HistoryPlot`（QPainter 自绘实时折线 + 面积渐变，Y 轴刻度、当前值、时间跨度）；指标下拉可选 `MQ-2 气体 (ppm)`、`温度 (°C)`、`湿度 (%RH)`、`电池电压 (V)`、`最大倾角 (°)`（默认气体） |
| 中栏：安全控制与运动指令 | 模式下拉 `IDLE 待机 / MANUAL 手动 / AUTO 自动`；`ARM 使能`（绿色高亮切换）；`急停 ESTOP`（红色）；`解除急停`、`清除故障`；机器人实际状态标签（模式 · 已使能/未使能 · 故障字）；线速度设定（±1.5 m/s，0.01 精度）、角速度设定（±2.0 rad/s）；俯仰/横滚目标（±15°）；四个悬挂目标输入 `FL 前左 / FR 前右 / RL 后左 / RR 后右`（20.0–120.0 mm，0.1 mm 精度，默认 60.0） |
| 中栏：遥测面板 | 11 个 `MetricTile`：温度、湿度、MQ-2 气体、电池、位姿 X、位姿 Y、航向角 θ、俯仰、横滚、轮速 FL/FR/RL/RR、悬挂高度 FL/FR/RL/RR；超阈值时数值着色为警告黄 / 错误红 |
| 中栏：车身姿态与主动悬挂 | `SuspensionView`（QPainter 自绘）：人工地平仪（按俯仰平移、按横滚旋转，含俯仰梯线）+ 四路悬挂柱状条（实际高度渐变填充、目标高度黄色刻度线、20/120 mm 限位点线、FL/FR/RL/RR 数值） |
| 右栏：报警与事件 | `QListWidget`：当前活动告警（实时派生，前缀 `▲/●`）在上，协议 EVENT 与上位机操作/拒绝/连接事件紧随（最新优先，按级别着色） |
| 右栏：历史记录（最近 8 条） | `QTableWidget`：时间、模式、X、Y、温度、气体、电池、故障字，每 5 Hz 采样一条（四舍五入展示），自动刷新 |
| 右栏：固件与链路 | 固件版本、协议版本、链路描述、能力位中文说明、RX / 命令计数、最近 ACK 状态与 seq/detail、解析错误 |
| 底部状态栏 | 操作结果与连接状态提示（例如“已导出 CSV：xxx.csv（N 条采样）”“已断开连接 — 上位机停止发送指令；机器人由服务端断链保护与 500 ms 看门狗保底停机”） |

### 操作流程（SOP）

1. 另开终端启动仿真器（`python -m sim.robot_sim --port 8765`），上位机顶部填入 `127.0.0.1:8765` 点击 `连接 TCP`（或 `--connect` 自动连接）。连接成功后状态药丸变绿 `● 已连接`，报警列表出现“HELLO 已握手”“已连接”，遥测面板从 `—` 变为实时数值。
2. **手动**：模式选 `MANUAL 手动`，设置线速度/角速度、俯仰/横滚、四路悬挂目标；点击 `ARM 使能`（按钮高亮绿色 `已使能 ✓`，机器人状态显示 `MANUAL · 已使能`）。未 ARM 时上位机只发送全零 IDLE 指令，机器人不动。再次点击 `ARM` 按钮（`已使能 ✓`）撤销使能，机器人回 IDLE。
3. **自动导航**：在地图上左键点击任意空白处设置目标（自动吸附到具备 0.20 m 安全余量的最近可通行栅格，状态栏显示目标栅格中心）；模式选 `AUTO 自动` 并 `ARM 使能`。上位机在每条 COMMAND 中发送 DWA 计算出的线/角速度；地图实时显示 A* 全局路径与 DWA 预测轨迹；到达目标（0.15 m 容差）后导航状态变 `已到达目标` 并输出零速度（仍保持使能，等待后续目标或切回 IDLE）。`清除目标` 可取消导航并发送零速度。
4. **急停**：任何时候点击红色 `急停 ESTOP`：上位机立即发送 `mode_target=ESTOP` 并置本机 `estop_latched`；机器人立即零轮速并锁存急停、上报 EVENT `急停`。此后需点击 `解除急停`（发送 `clear_estop`），机器人回 IDLE 且未使能，必须重新 `ARM`。若机器人因外部原因进入 ESTOP（例如仿真 `estop` 场景注入），上位机从遥测识别并显示红色 `ESTOP`，同样通过 `解除急停` 清除。
5. **清故障**：点击 `清除故障` 发送一次 `clear_faults`。若故障源仍在（例如温度仍 >70 °C、电池仍欠压），机器人会立即重新锁存并拒绝 ARM；只有条件消失后再清除并重新 ARM 才能恢复（E2E 测试覆盖过温与气体脉冲恢复）。
6. **断开**：点击 `断开` 后上位机停止周期 HEARTBEAT/COMMAND、清除本机使能意图与急停锁存，状态药丸变红 `● 未连接`，地图中央出现“已断开连接 — 机器人由服务端 500 ms 看门狗保底”覆盖提示，状态栏与报警列表记录“连接已断开”。服务端在最后一个客户端断开时立即将机器人置为安全（撤销使能、零速度；若原处于使能态则锁存链路超时故障位）；即使网络半开，500 ms 看门狗也会使机器人停机。
7. **导出**：随时点击 `导出 CSV` 或 `导出 HTML 报告`，选择保存路径（测试中通过替换 `QFileDialog` 验证真实按钮逻辑）。导出文件内容只来自本次会话实际收到的遥测 / 事件历史记录。

## 3. 架构与模块

| 文件 | 职责 |
|---|---|
| `host/pigbear_host/__init__.py` | 包入口：把仓库 `protocol/` 加入 `sys.path`，版本号 |
| `host/pigbear_host/__main__.py`, `host/run_host.py` | `python -m host.pigbear_host` / `python -m pigbear_host` / 便捷脚本入口 |
| `host/pigbear_host/transport.py` | 统一传输接口：`TcpTransport`（非阻塞 socket、写超时、对端关闭识别为 `TransportError`）、`SerialTransport`（pyserial 懒加载，115200 8N1，非阻塞读）、`parse_endpoint` 支持 `tcp://host:port`、`serial://COM3?baud=115200`、`serial:///dev/ttyUSB0`、裸 `COM3` |
| `host/pigbear_host/client.py` | `RobotClient`：无 Qt 依赖的后端；`poll(now)` 增量读取 + `StreamParser`；`tick(now)` 定期发 HEARTBEAT 5 Hz / COMMAND 10 Hz；HELLO/TELEMETRY/HEARTBEAT/ACK/EVENT 处理；航位推算；告警历史与事件日志；CSV/HTML 导出；AUTO 模式调用导航控制器 |
| `host/pigbear_host/alarms.py` | 告警标签 / 事件名称 / 故障位中文 / ACK 状态名；`active_alarms()` 将当前遥测评估为分级活动告警（错误在前，故障位与量测告警去重） |
| `host/pigbear_host/navigation.py` | 栅格 `GridMap`、`astar_cells` / `astar`、`clearance_cells_for`、`nearest_free_cell`、`pose_is_free`、`trajectory_is_safe`、`clearance_to_obstacles`、`DWAConfig`、`DWAPlanner`、`NavigationController`、`default_demo_map()`、`DEFAULT_GOAL=(4.0,2.2)`；纯 Python，无 Qt/numpy 依赖 |
| `host/pigbear_host/report.py` | `CSV_COLUMNS` 定义、`export_csv()`（UTF-8 BOM）、`build_html_report()`（自包含 HTML + 内联 SVG 曲线 + 转义 + 统计卡片 + 活动告警 + 事件表 + 最新状态 + 真实性声明） |
| `host/pigbear_host/widgets.py` | QPainter 自绘控件：`MapView`、`SuspensionView`、`HistoryPlot`、`MetricTile` |
| `host/pigbear_host/gui.py` | `MainWindow`（真实 QMainWindow / 控件树 / QTimer 30 ms 控制循环 / 信号槽）、`main()` CLI；`host/pigbear_host/__main__.py` 调用 |
| 阈值（`alarms.py:HostThresholds`） | 默认 55/70 °C，300/600 ppm，8/12°，11.2/10.5 V，85/95 %RH；与仿真器 `AlarmThresholds` 默认一致，未实机整定 |

**GUI 依赖隔离**：`client.py`、`report.py`、`alarms.py`、`transport.py`、`navigation.py` 都不导入 PyQt5；`tests/conftest.py` 也不导入任何 GUI。只有 `widgets.py`、`gui.py` 和 `tests/test_gui.py` 导入 PyQt5（`test_gui.py` 使用 `pytest.importorskip("PyQt5")`），因此在没有 Qt/PyQt5 的无显示环境里，其余 82 个测试仍能运行；GUI 用例会明确 skip 而不是崩溃。本机 PyQt5 可用，最终 84 个用例全部通过、无跳过。

## 4. 通信、安全与断链行为

- **同一编解码**：TCP 与串口都只产出 / 消费字节流，统一由 `pigbear_protocol.encode_message()` 与 `StreamParser` 处理；`RobotClient` 不感知底层传输类型差异。测试全部用真实 TCP（子进程或线程服务），串口仅验证缺失端口报错与端点解析。
- **周期发送**：连接后每 0.2 s（5 Hz）发 `HEARTBEAT(uptime_ms=host monotonic ms & 0xFFFFFFFF)`，每 0.1 s（10 Hz）发 `COMMAND`（`command_interval_s=0.1`，远小于 500 ms 机器人超时）。
- **未使能指令**：`arm_requested=False` 或模式为 IDLE 时，`_build_command()` 固定发送 `mode_target=IDLE(0)`、`command_flags` 仅可能含 `clear_faults/clear_estop`、速度 0、俯仰/横滚 0、四个悬挂目标全 0（符合“非零高度目标必须带 arm”的 SPEC 规则）。只有 `arm_requested=True` 且模式为 MANUAL/AUTO 时才设置 `ARM` 位并携带实际速度与悬挂 / 姿态目标。
- **ARM 流程**：`request_arm()` 要求已连接、未处于急停锁存、模式为 MANUAL/AUTO；立即发送一条带 `ARM` 的 COMMAND。收到非 OK 的 ACK（FAULT / INVALID / ESTOP_ACTIVE）时客户端自动取消 `arm_requested` 并记录“命令被拒绝”事件（相同拒绝 key 1 s 内去重，避免刷屏）。收到 `ESTOP_ACTIVE` 时同步置本机 `estop_latched`。
- **ESTOP**：`emergency_stop()` 立即使 `estop_latched=True`、撤销使能意图、发 `mode_target=ESTOP` 的 COMMAND；之后周期 COMMAND 持续发 ESTOP（幂等）。`clear_estop()` 清本机锁存、发一次 `clear_estop`（`mode_target=IDLE`、不 arm）并设置 0.5 s 宽限窗口以忽略清除前在途的旧 ESTOP 遥测，避免误重新锁存；若机器人仍在 ESTOP，0.5 s 后的遥测会重新置位本机锁存。解除后需要重新 ARM。
- **遥测感知**：`_apply_telemetry()` 中若遥测 mode==ESTOP 且不在宽限期且本机未锁存，则置位 `estop_latched`、撤销 `arm_requested`、记录警告。`is_robot_armed` 以遥测 mode ∈ {MANUAL, AUTO} 为准；`arm_requested` 仅是主机意图，界面 ARM 按钮高亮当且仅当二者之一为真。
- **链路状态**：`connected` 表示 socket/串口已打开；`status` 取值 `disconnected / connected / link_stale`。`poll()` 中若距上次收到任何合法帧超过 `link_timeout_s=1.0 s`，标记 `link_stale`、记录“链路超时”事件、撤销 `arm_requested`；底层 500 ms 机器人超时会先一步使其停机。收到新帧后恢复 `connected`。
- **断开处理**：`disconnect()` 关闭传输、清空 arm/清故障/解除急停 pending、清 `estop_latched`、清零指令记录、记录“连接已断开”事件；UI 每 30 ms 刷新状态药丸为红色 `● 未连接`、地图覆盖提示、状态栏消息。重连时 `_reset_session()` 重置解析器、序号、遥测、航位推算、模式目标为 IDLE（不会自动恢复使能）。
- **ACK/序号**：发送序号 `_tx_seq` 0..255 回绕，接收 ACK 记录 `(acked_seq, status, detail)` 存入 `acks`（最多 200 条）；解析错误计数来自 `StreamParser.stats`。对端关闭（recv 返回 `b""`）视为连接断开并记录事件，不会抛未捕获异常。

## 5. 航位推算（重要限制）

协议 `TELEMETRY` 只有 `pitch, roll, yaw_rate, suspension[4], battery, temp, humidity, gas, wheel_rpm[4], mode, fault_flags, rssi`，**没有 x / y / yaw 字段**。上位机显示的位姿是本地航位推算估计：

- `v_est = mean(wheel_rpm) · 2π·wheel_radius_m / 60`；`ω_est = radians(yaw_rate_dps)`；
- 按遥测 `timestamp_ms` 差（钳位在 `max_odometry_dt_s=0.5 s`，时间戳回绕/回退不积分）用中点法积分 `x, y, θ` 并归一化 θ；
- 默认几何 `wheel_radius_m=0.060`、`track_width_m=0.32` 与仿真器一致，是**仿真假设值**；实机需按实际轮径 / 固件几何（`docs/firmware.md` 当前为 `r=0.0325 m, track=0.160 m`）通过 `RobotClient(wheel_radius_m=..., track_width_m=...)` 标定，且存在量化误差与打滑漂移，不能当作外部定位真值。重连后位姿从原点重新积分。轨迹历史（绿色）来自该估计。

## 6. 导航：A* 与 DWA（`host/pigbear_host/navigation.py`）

### 6.1 栅格与 A*

- `GridMap(width, height, resolution, origin_x, origin_y, grid)`：`grid[y][x] True` 为障碍，`y` 向上；`world_to_grid` 用 `floor((x-origin)/res)`；`grid_to_world` 返回格中心。`from_ascii` 首行是最高 y 行（便于画图）。`default_demo_map()`：12 m × 8 m、60×40 格、0.2 m/格、原点 (-6,-4)，1 格边界墙 + 4 个障碍块：A `gx12..16, gy8..14`、B `gx24..28, gy24..31`、C `gx34..37, gy10..18`、D `gx40..46, gy26..31`；机器人在 (0,0)，`DEFAULT_GOAL=(4.0,2.2)` 吸附到栅格中心 `(4.10, 2.30)`。
- A*：8 邻域，直线代价 1、对角 √2，octile 启发式 `(dx+dy)+(√2−2)·min(dx,dy)`；对角移动要求两个相邻正交格均可通行（**禁止切角**）。支持安全余量膨胀：`clearance_cells = ceil(clearance_m / resolution + 0.5)`，对障碍做 Chebyshev 膨胀（`0.20 m` 半径在 `0.2 m` 栅格上膨胀 2 格）。目标格必须在膨胀后地图中可通行；起点格若落在膨胀带但本身不是障碍仍可作为搜索根（避免机器人靠墙后无法重规划）。
- `astar_cells()` 返回格序列；`astar()` 返回世界坐标路径并可选合并共线点（`simplify_path`），路径不存在 / 起点或终点被占返回 `None`。`NavigationController.set_goal()` 用 `nearest_free_cell()`（BFS，最多 12 格）把点击位置吸附到膨胀后最近可通行格；附近没有则返回 False、状态 `invalid_goal`。

### 6.2 DWA

`DWAConfig` 默认：`max_speed_mps=0.70`、`linear_speed_samples=7`、`max_angular_rps=1.20`、`angular_samples=15`、`predict_time_s=1.2`、`sim_dt_s=0.05`、`robot_radius_m=0.20`、`heading_lookahead_m=0.9`、`goal_tolerance_m=0.15`、`clearance_cap_m=0.60`、`stop_distance_m=0.12`；权重 `heading=1.6, velocity=0.8, clearance=0.5, path=0.8, progress=0.8`，角速度轻微惩罚 `0.05·|ω|/ω_max`。

1. 初始位姿若碰撞（`pose_is_free=False`）→ 返回 `DWACommand(0,0,[],score=-inf,safe=False,kind="start_in_collision")`，轨迹为空（不含碰撞姿态，供上层必须停车的信号）。
2. 到目标距离 ≤ `goal_tolerance_m` → `reached`：零速度、轨迹仅当前位姿、`safe=True`。
3. 目标点选择：无路径时直接朝 `goal`；有 A* 路径时取距当前位置最近路径点之后第一个距离 ≥ `heading_lookahead_m` 的路径点（路径末端或接近目标时用 goal）。
4. 采样：`v ∈ linspace(0, v_cap, 7)`（`v_cap=min(max_speed, max(stop_distance, 1.1·goal_dist, 0.10))`，近目标自动减速），`ω ∈ linspace(−1.2, 1.2, 15)`，共 105 条恒定 `(v,ω)` 圆弧；每条按 0.05 s 预测 1.2 s（25 个姿态）。
5. 碰撞检查：每个预测姿态用半径 0.20 m 圆对障碍格（圆-矩形最近距离 ≤ 半径，含相切）及地图外边界做检查；任一姿态碰撞 / 越界即丢弃该候选。
6. 评分（只对通过碰撞检查的候选）：航向分 `exp(−2·angle_err²)`（末姿态到目标点方向）、速度分 `v/v_max`、净空分（沿轨迹采样 4 个姿态的 `clearance_to_obstacles` 减去半径归一化到 `clearance_cap`）、路径贴合分 `exp(−dev/0.35)`（末姿态到路径折线距离）、进度分（目标点距离减少量归一化），以及很小的角速度惩罚；同分偏向接近中速直行。
7. 若所有候选都碰撞 → `stop`：`v=ω=0`、轨迹仅当前安全位姿、`safe=True`。**任何情况下返回的轨迹都不含碰撞姿态**（`tests/test_navigation.py` 对固定边界 / 墙前 / 围死与 18 张随机地图共 30+ 次规划逐条断言 `trajectory_is_safe`）。

`NavigationController`：`set_goal()` / `clear_goal()` / `update(pose, now)`；`replan_interval_s=0.8`，路径为空或到达间隔时用 A* 重规划（从当前位姿起点；若位姿栅格落在障碍膨胀带内且 A* 失败，则先把根栅格吸附到最近具备安全余量的可通行格，再把当前位姿接到路径起点），然后调用 `DWAPlanner.plan()`。记录 `path`、`last_command`、`replan_count`、`status`（`idle / goal_set / track / reached / no_path / invalid_goal` 等）。在演示地图上闭环仿真 83 个 0.1 s 步（约 8.3 s）到达目标，全程最小净空 0.273 m。`python -m sim.demo` 通过真实 TCP 仿真器复现：`REACHED ... dist=0.133m elapsed=8.37s ... replans=10 fault_flags=0x00`（见 [simulation.md](simulation.md) 第 2 节）。

### 6.3 AUTO 模式中的接入

`RobotClient._build_command()` 在 `mode_target=AUTO(2)` 且 `arm_requested` 为真时：若 `navigation.goal` 已设置，每次 COMMAND（10 Hz）调用 `navigation.update((pose_x, pose_y, pose_yaw), now)`，把返回的 `linear_mps / angular_rps` 钳位后写入 `Command` 且带 `ARM` 位，悬挂目标与俯仰/横滚目标仍按 UI 设定发送；若未设目标则保持使能、速度 0。`commanded` 记录实际发 commanded 的速度并写入 CSV。仿真器 AUTO 模式与 MANUAL 同样执行速度限幅与安全状态机（仿真器不内含导航；导航在上位机或 ROS 2 节点侧闭环）。`tests/test_e2e.py::test_e2e_subprocess_host_backend_manual_auto_exports_and_disconnect` 与 `tests/test_gui.py` 都实际验证了 AUTO 闭环下机器人位姿前进且 DWA 轨迹安全。

## 7. 导出：CSV 与 HTML 巡检报告

- **CSV**（`export_csv()` / `RobotClient.export_csv(path)`）：UTF-8 with BOM（Excel 可直接打开中文），表头固定 32 列：
  `wall_time, host_monotonic_s, timestamp_ms, mode, mode_name, armed, x_m, y_m, yaw_rad, yaw_deg, pitch_deg, roll_deg, yaw_rate_dps, susp_fl_mm, susp_fr_mm, susp_rl_mm, susp_rr_mm, battery_mv, battery_v, temperature_c, humidity_pct, gas_ppm, rpm_fl, rpm_fr, rpm_rl, rpm_rr, fault_flags, est_v_mps, est_w_rps, cmd_v_mps, cmd_w_rps, nav_status`。
  历史采样周期 `record_interval_s=0.2 s`（5 Hz），默认最多保留 20000 条（超出丢弃最旧）。空历史也写出表头。
- **HTML 巡检报告**（`build_html_report()` / `RobotClient.export_html_report(path)`）：单文件自包含（无外链 CSS/JS/图片，`http(s)://` 不出现），包含：
  - 标题与生成时间、链路描述、固件版本、样本数；
  - 6 个统计卡片：采样点数、记录跨度、最高温度、最高 MQ-2 气体、最低电池、峰值倾角；
  - 当前状态与活动告警表（错误/警告计数）；
  - 四张内联 SVG 历史曲线：温度、MQ-2 气体、电池电压、湿度（含当前值、起始/时长标注、网格线）；
  - 事件与告警记录表（最近 400 条倒序，级别徽标、时间、来源、事件名、代码、触发值、说明）；
  - 数据说明与真实性声明（仿真结果不替代实机测试）。
  所有动态文本经 `html.escape` 转义（测试注入 `<script>alert(1)</script>` 验证输出为 `&lt;script&gt;...`），空数据也有“暂无采样数据 / 本次会话没有事件记录”占位。
- 实际导出验证：E2E 测试用真实 `RobotClient` 记录的 ≥15 条遥测导出 CSV（逐行校验表头、行数、`max x_m > 0.3`、气体 >0）与 HTML（含 `PIG-BEAR 巡检报告`、`<svg`、`MQ-2`、`HELLO 已握手`、链路端口字符串、长度 >5 KB）；GUI 测试通过真实 `导出 CSV` / `导出 HTML 报告` 按钮点击（`QFileDialog.getSaveFileName` 在测试中替换为临时目录）验证落盘与状态栏提示。

## 8. 测试命令与真实结果

```powershell
cd C:\Users\Administrator\Documents\deepseek-harness\default-workspace\pig-bear-robotz-repro
C:\ProgramData\anaconda3\python.exe -m pytest tests -q
```

**最终实际输出（2026-12-28，本机）**：`84 passed in 28.78s`（0 failed，0 skipped）。

| 测试文件 | 用例数 | 与上位机/导航相关的内容 |
|---|---:|---|
| `tests/test_gui.py` | 2 | `MainWindow` 真实控件静态检查（范围/默认值/按钮/控件类型）；连接线程 `RobotServer(demo)` 真实 TCP：连接按钮、状态药丸、遥测面板刷新、模式下拉、ARM 按钮、线速度/悬挂/俯仰输入控件、地图鼠标左键设目标、AUTO 闭环与路径/DWA 轨迹、告警列表 MQ-2 警告、历史曲线指标切换、真实导出按钮（CSV/HTML）、`window.grab()` 保存 `docs/screenshots/host_dashboard.png` 并校验 PNG、急停按钮、解除急停按钮、断开按钮与服务端安全状态 |
| `tests/test_e2e.py` | 6 | 子进程 `python -m sim.robot_sim` 原始协议（HELLO/HEARTBEAT/TELEMETRY/ACK/EVENT）握手、ARM 驱动、IDLE 停止；子进程 + `RobotClient` 手动驱动位移、AUTO 闭环、CSV/HTML 导出、带使能断链后新客户端看到 IDLE + 零轮速 + bit4；线程服务 ESTOP 立即停车/二次客户端 ESTOP_ACTIVE/解除/再使能；500 ms 看门狗（超时事件、值 480–700 ms、首次 IDLE 遥测在最后命令后 450–700 ms、故障位 4、`clear_faults+arm` 恢复）；过温场景（警告/错误 EVENT、`temperature>70`、撤防、持续条件 clear 后再锁存）；气体脉冲场景（警告/错误、锁存、回落、清除、恢复驱动） |
| `tests/test_host_core.py` | 9 | 航位推算（轮速 + 偏航角速度中点积分、回退/重启时间戳不积分）、告警去重排序、CSV/HTML 报告、TCP/串口端点解析、串口缺失端口 `TransportError`、连接失败不抛异常 |
| `tests/test_navigation.py` | 20 | A* 与 DWA 全部行为（见第 6 节；含位姿落在障碍膨胀带时从当前位姿恢复规划的回归用例） |
| `tests/test_protocol.py` | 26 | 协议编解码与流式解析 |
| `tests/test_sim.py` | 21 | 仿真模型与安全状态机 |
| **合计** | **84** | **84 passed / 0 failed / 0 skipped** |

> 首次执行 `python -m pytest tests -q` 时不需要手动设置 `QT_QPA_PLATFORM`/`QT_QPA_FONTDIR`：`tests/conftest.py` 已设置（无显示环境用 offscreen）。若在已有桌面 Qt 环境中运行，`gui.py` 在 Windows 下也会自动补充 `QT_QPA_FONTDIR`。

## 9. 限制、未测项与已知差异（如实声明）

1. **无实板 / 真实串口未测**：上位机只连接过仿真器 TCP。`SerialTransport` 使用 pyserial 懒加载，没有任何真实串口硬件测试；仅测试了不存在端口（`COM254`）打开时抛 `TransportError`、端点解析正确。真实串口链路稳定性、拔插断线检测、波特率/字节时序、与 STM32 固件的真实联机均未验证。`pyserial` 不可用时 `SerialTransport.open()` 会给出明确 `TransportError`。
2. **仿真数据非实机**：截图与所有 E2E/GUI 联调数据来自 `sim.robot_sim`（`normal` / `demo` / 注入场景），不代表真实温度、湿度、MQ-2、电池、主动悬挂或电机响应。
3. **位姿是航位推算估计**：见第 5 节；`r=0.060 m, track=0.32 m` 是仿真默认，实机轮径/轮距需按固件硬件假设（`r=0.0325 m, track=0.160 m`）在 `RobotClient` 构造参数中覆盖并标定；长时间漂移与打滑无法仅靠现有遥测修正，真机应接入外部定位/里程计融合。
4. **报警阈值未整定**：上位机 `HostThresholds`（温度 55/70 °C、气体 300/600 ppm、倾角 8/12°、电池 11.2/10.5 V、湿度 85/95 %RH）为演示默认值，与固件默认（如气体 1000 ppm、倾角 30°、电池 10.0 V）不同，均非硬件标定值；湿度只有上位机提示，协议无对应事件码 / fault bit。
5. **导航为运动学平面模型**：A*/DWA 假设圆形足迹半径 0.20 m、无打滑、无加速度/动力学约束、无动态障碍；DWA 按恒速圆弧预测，未做轨迹跟踪控制器（直接以速度命令下发）。默认演示地图与仿真器场地边界一致，但仿真器本身不做障碍块物理碰撞（绕过上位机直接向仿真器发速度不会被障碍块挡住，只会被场地边界钳位）；障碍避让由导航算法与上位机闭环负责。
6. **ROS 2 未测**：本机没有 ROS 2，`ros2_ws/` 仅是源码脚手架，未构建、未运行（只做了 `py_compile` 语法检查），详见 [../ros2_ws/README.md](../ros2_ws/README.md)。
7. **ACK 细节差异**：仿真器对 MANUAL/AUTO 缺 `arm` 一律回 `INVALID(2)`；固件对缺 `arm` 且全零目标的 MANUAL/AUTO 回 `OK` 但保持未使能（见 `docs/firmware.md`）。上位机未使能时只发 IDLE，因此两者互操作不受影响；若你直接写测试脚本对固件发 MANUAL 且无 arm，请以固件 ACK 表为准。
8. **离线环境默认字体**：Windows 离屏 Qt 使用 conda PyQt5 时必须能发现系统字体（见第 1 节说明），否则文字不渲染；这是测试/GUI 环境问题，不是业务逻辑问题。截图生成于本机已修复字体发现的 offscreen 平台。
9. **非真实模态对话框测试**：导出测试用替换 `QFileDialog` 方式验证按钮到保存路径的完整逻辑，没有自动化操作 Windows 原生文件选择对话框本身；正常桌面运行会弹出系统保存对话框。

## 10. 写入文件清单（host-eng / task-2）

- `protocol/pigbear_protocol.py`、`protocol/test_vectors.json`、`protocol/README.md`
- `sim/__init__.py`、`sim/scenarios.py`、`sim/environment.py`、`sim/suspension.py`、`sim/kinematics.py`、`sim/safety.py`、`sim/robot_sim.py`、`sim/server.py`、`sim/demo.py`
- `host/__init__.py`、`host/run_host.py`、`host/pigbear_host/{__init__.py,__main__.py,transport.py,alarms.py,client.py,navigation.py,report.py,widgets.py,gui.py}`
- `tests/conftest.py`、`tests/nethelp.py`、`tests/make_test_vectors.py`、`tests/test_protocol.py`、`tests/test_sim.py`、`tests/test_navigation.py`、`tests/test_host_core.py`、`tests/test_e2e.py`、`tests/test_gui.py`
- `docs/host.md`、`docs/simulation.md`、`docs/screenshots/host_dashboard.png`
- `ros2_ws/README.md`、`ros2_ws/src/pigbear_robot_ros/{package.xml,setup.py,setup.cfg,resource/pigbear_robot_ros,launch/pigbear_demo.launch.py,pigbear_robot_ros/{__init__.py,path_setup.py,telemetry_bridge.py,nav_node.py}}`

未修改 `protocol/SPEC.md`、`firmware/`、`hardware/`、根 `README` 或根配置。


> **2026-12-29 上传快照复核说明：** 本次在当前容器中重跑 `python -m pytest tests -q` 得到82 passed、1 skipped；跳过项为PyQt5 GUI测试模块（容器未安装PyQt5）。此前84 passed是2026-12-28 Windows环境的记录，两者测试环境不同，并不相互覆盖。详见 [`verification.md`](verification.md)。
