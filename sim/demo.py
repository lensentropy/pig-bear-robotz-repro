"""Headless closed-loop A* + DWA demo over the real simulator TCP server.

Run from the repository root::

    python -m sim.demo
    python -m sim.demo --scenario normal --goal 4.0 2.2 --timeout 30
    python -m sim.demo --url tcp://127.0.0.1:8765      # attach to a running simulator

By default an in-process :class:`sim.server.RobotServer` is started on an
ephemeral loopback port (so it never clashes with a simulator already using
8765).  The host backend connects over TCP, enables AUTO mode, arms, sets the
A* goal on the demo arena map and sends DWA velocity commands at 10 Hz until
the robot reaches the goal or the timeout expires.  Exit code 0 = reached.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import List, Optional

_REPO = Path(__file__).resolve().parent.parent
for _p in (str(_REPO), str(_REPO / "host"), str(_REPO / "protocol")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from pigbear_host.client import RobotClient  # noqa: E402
from pigbear_host.navigation import DEFAULT_GOAL, NavigationController, default_demo_map  # noqa: E402


def run_demo(args: argparse.Namespace) -> int:
    server = None
    if args.url:
        client = RobotClient(navigation=NavigationController(default_demo_map()))
        if not client.connect_endpoint(args.url, timeout=3.0):
            print(f"[demo] connect failed: {client.last_error}", flush=True)
            return 2
        endpoint = args.url
    else:
        from sim.server import RobotServer

        server = RobotServer(host=args.host, port=args.port, scenario=args.scenario, seed=args.seed)
        server.start()
        endpoint = f"tcp://{args.host}:{server.port}"
        client = RobotClient(navigation=NavigationController(default_demo_map()))
        if not client.connect_tcp(args.host, server.port, timeout=2.0):
            print(f"[demo] connect failed: {client.last_error}", flush=True)
            server.stop()
            return 2
    print(f"[demo] connected {endpoint} (scenario={args.scenario}, seed={args.seed})", flush=True)
    try:
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and (client.hello is None or client.last_telemetry is None):
            client.tick()
            time.sleep(0.02)
        if client.hello is None or client.last_telemetry is None:
            print("[demo] no HELLO/TELEMETRY received", flush=True)
            return 2
        hello = client.hello
        print(f"[demo] HELLO firmware v{hello.fw_major}.{hello.fw_minor}.{hello.fw_patch} caps=0x{hello.capabilities:04X}", flush=True)

        goal = (float(args.goal[0]), float(args.goal[1]))
        client.set_mode(2)  # AUTO
        if not client.set_goal(*goal):
            print(f"[demo] goal {goal} is not reachable/free on the demo map", flush=True)
            return 2
        snapped = client.navigation.goal if client.navigation is not None else None
        print(f"[demo] goal requested {goal} -> A* grid goal {snapped}", flush=True)
        client.tick()
        if not client.request_arm():
            print("[demo] arm request failed", flush=True)
            return 2

        last_print = 0.0
        started = time.monotonic()
        reached = False
        step_s = 1.0 / max(1.0, args.rate)
        while time.monotonic() - started < args.timeout:
            client.tick()
            now = time.monotonic()
            tel = client.last_telemetry
            nav = client.navigation
            if tel is None or nav is None:
                time.sleep(step_s)
                continue
            if now - last_print >= args.print_every:
                last_print = now
                cmd = client.nav_command
                print(
                    f"[demo] t={tel.timestamp_ms / 1000.0:5.2f}s "
                    f"mode={tel.mode} pose=({client.pose[0]:+.2f},{client.pose[1]:+.2f},{client.pose[2]:+.2f}) "
                    f"nav={nav.status} path={len(nav.path)} v={cmd.linear_mps if cmd else 0.0:.2f} "
                    f"w={cmd.angular_rps if cmd else 0.0:+.2f} gas={tel.gas_ppm:.1f}ppm",
                    flush=True,
                )
            if tel.mode == 3:
                print("[demo] ESTOP latched — aborting", flush=True)
                break
            if nav.status == "reached" and nav.goal is not None:
                dist = ((client.pose[0] - nav.goal[0]) ** 2 + (client.pose[1] - nav.goal[1]) ** 2) ** 0.5
                if dist <= nav.config.goal_tolerance_m + 0.03:
                    reached = True
                    break
            time.sleep(step_s)
        tel = client.last_telemetry
        nav = client.navigation
        elapsed = time.monotonic() - started
        if tel is not None and nav is not None and nav.goal is not None:
            dist = ((client.pose[0] - nav.goal[0]) ** 2 + (client.pose[1] - nav.goal[1]) ** 2) ** 0.5
            print(
                f"[demo] result: {'REACHED' if reached else 'NOT REACHED'} goal=({nav.goal[0]:.2f},{nav.goal[1]:.2f}) "
                f"dist={dist:.3f}m elapsed={elapsed:.2f}s samples={len(client.records)} "
                f"nav_status={nav.status} replans={nav.replan_count} fault_flags=0x{tel.fault_flags:02X}",
                flush=True,
            )
        return 0 if reached else 3
    finally:
        client.disconnect("demo finished")
        if server is not None:
            server.stop()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m sim.demo", description="PigBear A* + DWA closed-loop navigation demo over TCP")
    parser.add_argument("--url", default=None, help="attach to a running sim, e.g. tcp://127.0.0.1:8765 (default: start in-process server)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0, help="in-process server port (0 = ephemeral)")
    parser.add_argument("--scenario", default="normal")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--goal", nargs=2, type=float, default=list(DEFAULT_GOAL), metavar=("X", "Y"), help="world goal in metres on the demo arena map")
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--rate", type=float, default=20.0, help="control loop rate in Hz")
    parser.add_argument("--print-every", type=float, default=1.0)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return run_demo(args)


if __name__ == "__main__":
    sys.exit(main())
