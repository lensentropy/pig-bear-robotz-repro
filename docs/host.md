# 巡检控制台

| 环境 | 命令 |
|---|---|
| Python 依赖 | `python -m pip install -r requirements.txt` |
| 本机仿真 | `python host/run_host.py --simulate` |
| 独立仿真服务 | `python -m sim.robot_sim --scenario demo --port 8765` |
| TCP | `python host/run_host.py --connect --host 127.0.0.1 --port 8765` |
| 串口 | `python host/run_host.py --connect-serial --serial COM3 --baud 115200` |

本机仿真使用回环地址和临时端口。断开后可切换场景。新连接清空上一会话的曲线、事件和控制目标，需保留数据时先导出 CSV 或 HTML。

手动模式下设置速度和四角高度。自动模式下点击地图选点，无法通行的点会移到邻近栅格。两种模式都需手动使能。遥测超过 500 ms 未更新时撤销使能，心跳和应答不延长遥测有效期。

控制台地图采用轮速和偏航角速度推算轨迹。Rev G 固件回传指令轮速，外部编码器尚未接入。激光定位使用独立的 ROS 2 管线。
