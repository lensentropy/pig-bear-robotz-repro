# 仿真与回放

| 项目 | 入口 | 数据 |
|---|---|---|
| 差速底盘闭环 | `python -m sim.demo` | A* 路径及 DWA 局部速度 |
| 激光巡检 | `python -m sim.inspection` | [六站轨迹](../sim/inspection/route.csv) |
| 悬挂 | `python controls/study.py` | [工况指标](../controls/python_results/metrics.csv) |
| MATLAB | `controls/run_study.m` | [响应曲线](../controls/response.png) |
| 视觉与 UWB | `python -m docking` | [含扰动轨迹](../docking/results/trajectory.csv) |
| 无扰动对照 | `python -m docking --clean --out-dir docking/results/clean` | [对照轨迹](../docking/results/clean/trajectory.csv) |
| 电源与传动 | `python electrical/sizing.py` | [选型参数](../electrical/assumptions.json) · [计算表](../electrical/results.csv) |

巡检轨迹中 x、y 为仿真真值，est 为激光修正结果，odom 为里程计推算。xy_error_m 表示同一时刻估计位置与真值之间的距离。导航停止半径单独设置为 0.08 m。

悬挂工况中 active 为 0、1、2 时，分别代表固定悬挂、串级控制、带行程分配的串级控制。
