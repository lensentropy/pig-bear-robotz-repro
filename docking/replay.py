from __future__ import annotations

import argparse
import csv
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

import numpy as np

from .fusion import (
    DEFAULT_ANCHORS,
    Anchor,
    DockingEKF,
    FusionConfig,
    UpdateReport,
    UwbObservation,
    VisionObservation,
)
from .vision import CameraIntrinsics, TAG_SIZE_M, project_tag_corners, solve_tag_pose

SYNTHETIC_CAMERA = CameraIntrinsics(fx=500.0, fy=500.0, cx=640.0, cy=480.0)
SYNTHETIC_HEIGHT_M = 1.55

@dataclass(frozen=True)
class ScenarioConfig:
    seed: int = 7
    duration_s: float = 18.0
    truth_dt_s: float = 0.02
    vision_dt_s: float = 0.05
    uwb_dt_s: float = 0.10
    pixel_noise_std_px: float = 0.8
    uwb_noise_std_m: float = 0.03
    vision_std_m: float = 0.03

    vision_dropout_s: tuple[float, float] | None = (11.0, 12.5)
    vision_outlier_times_s: tuple[float, ...] = (7.25,)
    uwb_outlier_window_s: tuple[float, float] | None = (6.0, 6.6)
    uwb_outlier_anchor: str = "A1"
    uwb_outlier_bias_m: float = 3.5
    vision_outlier_bias_m: tuple[float, float] = (2.5, -1.5)

@dataclass(frozen=True)
class SyntheticScenario:
    config: ScenarioConfig
    anchors: tuple[Anchor, ...]
    truth_times_s: np.ndarray
    truth_xy_m: np.ndarray
    vision: tuple[VisionObservation, ...]
    uwb: tuple[UwbObservation, ...]

@dataclass
class ReplayResult:
    records: list[dict]
    stats: dict
    ekf: DockingEKF

def truth_pose(time_s: float) -> tuple[float, float]:
    """Smooth damped approach to the tag followed by a small hover offset."""
    t = float(time_s)
    decay = math.exp(-0.28 * t)
    x = 1.2 * decay * math.cos(0.5 * t) + 0.03 * math.sin(1.3 * t)
    y = 0.8 * decay * math.sin(0.7 * t + 0.8) + 0.03 * math.cos(1.1 * t)
    return x, y

def _in_window(time_s: float, window: tuple[float, float] | None) -> bool:
    return window is not None and window[0] <= time_s < window[1]

def _near_any(time_s: float, values: Iterable[float], tol: float = 1e-9) -> bool:
    return any(abs(time_s - float(v)) <= tol for v in values)

def ranges_from_position(
    xy: Sequence[float], anchors: Sequence[Anchor] = DEFAULT_ANCHORS
) -> dict[str, float]:
    x, y = float(xy[0]), float(xy[1])
    return {
        a.id: math.hypot(x - a.x, y - a.y)
        for a in anchors
    }

def generate_scenario(
    config: ScenarioConfig | None = None,
    anchors: tuple[Anchor, ...] = DEFAULT_ANCHORS,
) -> SyntheticScenario:
    cfg = config or ScenarioConfig()
    rng = np.random.default_rng(cfg.seed)
    n_truth = int(round(cfg.duration_s / cfg.truth_dt_s)) + 1
    truth_times = np.round(np.arange(n_truth) * cfg.truth_dt_s, 9)
    truth_xy = np.array([truth_pose(float(t)) for t in truth_times], dtype=float)

    vision: list[VisionObservation] = []
    n_vision = int(round(cfg.duration_s / cfg.vision_dt_s)) + 1
    for k in range(n_vision):
        t = round(k * cfg.vision_dt_s, 9)
        if _in_window(t, cfg.vision_dropout_s):
            continue
        x, y = truth_pose(t)
        pixels = project_tag_corners(
            (x, y), SYNTHETIC_HEIGHT_M, SYNTHETIC_CAMERA, TAG_SIZE_M
        )
        pixels = pixels + rng.normal(0.0, cfg.pixel_noise_std_px, size=pixels.shape)
        pose = solve_tag_pose(pixels, SYNTHETIC_CAMERA, TAG_SIZE_M)
        if pose is None:
            continue
        obs_x, obs_y = pose.x_m, pose.y_m
        if _near_any(t, cfg.vision_outlier_times_s):
            obs_x += cfg.vision_outlier_bias_m[0]
            obs_y += cfg.vision_outlier_bias_m[1]
        vision.append(
            VisionObservation(t, obs_x, obs_y, std_m=cfg.vision_std_m)
        )

    uwb: list[UwbObservation] = []
    n_uwb = int(round(cfg.duration_s / cfg.uwb_dt_s)) + 1
    for k in range(n_uwb):
        t = round(k * cfg.uwb_dt_s, 9)
        x, y = truth_pose(t)
        ranges: dict[str, float] = {}
        for anchor in anchors:
            dist = math.hypot(x - anchor.x, y - anchor.y)
            rng_m = dist + rng.normal(0.0, cfg.uwb_noise_std_m)
            if (
                anchor.id == cfg.uwb_outlier_anchor
                and _in_window(t, cfg.uwb_outlier_window_s)
            ):
                rng_m += cfg.uwb_outlier_bias_m
            ranges[anchor.id] = max(0.0, float(rng_m))
        uwb.append(UwbObservation(t, ranges))
    return SyntheticScenario(
        config=cfg,
        anchors=tuple(anchors),
        truth_times_s=truth_times,
        truth_xy_m=truth_xy,
        vision=tuple(vision),
        uwb=tuple(uwb),
    )

def replay_trajectory(
    truth_times_s: Sequence[float] | np.ndarray,
    truth_xy_m: Sequence[Sequence[float]] | np.ndarray,
    vision: Iterable[VisionObservation],
    uwb: Iterable[UwbObservation],
    config: FusionConfig | None = None,
    anchors: Sequence[Anchor] = DEFAULT_ANCHORS,
) -> ReplayResult:
    """Replay timestamped observations; truth samples are used for records."""
    try:
        truth_times = np.asarray(truth_times_s, dtype=float)
        truth_xy = np.asarray(truth_xy_m, dtype=float)
    except (TypeError, ValueError) as exc:
        raise ValueError("truth inputs must be numeric") from exc
    if truth_xy.size == 0:
        truth_xy = truth_xy.reshape(0, 2)
    if (
        truth_times.ndim != 1
        or truth_xy.ndim != 2
        or truth_xy.shape[1] != 2
        or truth_times.shape[0] != truth_xy.shape[0]
    ):
        raise ValueError("truth_times_s and truth_xy_m shape mismatch")
    if not (np.all(np.isfinite(truth_times)) and np.all(np.isfinite(truth_xy))):
        raise ValueError("truth inputs must be finite")

    def obs_time_key(obs: object) -> float | None:
        try:
            t = float(getattr(obs, "time_s"))
        except (AttributeError, TypeError, ValueError, OverflowError):
            return None
        return round(t, 9) if math.isfinite(t) else None

    vision_by_time: dict[float, list[VisionObservation]] = {}
    invalid_vision = 0
    for obs in () if vision is None else vision:
        key = obs_time_key(obs)
        if key is None:
            invalid_vision += 1
            continue
        vision_by_time.setdefault(key, []).append(obs)
    uwb_by_time: dict[float, list[UwbObservation]] = {}
    invalid_uwb = 0
    for obs in () if uwb is None else uwb:
        key = obs_time_key(obs)
        if key is None:
            invalid_uwb += 1
            continue
        uwb_by_time.setdefault(key, []).append(obs)
    truth_by_time = {
        round(float(t), 9): (float(x), float(y))
        for t, (x, y) in zip(truth_times, truth_xy)
    }
    event_times = sorted(
        set(truth_by_time) | set(vision_by_time) | set(uwb_by_time)
    )
    ekf = DockingEKF(anchors=tuple(anchors), config=config)
    if invalid_vision:
        ekf.vision_rejected += invalid_vision
        ekf.consecutive_vision_rejects += invalid_vision
    ekf.uwb_rejected += invalid_uwb
    reports: list[UpdateReport] = []
    records: list[dict] = []
    for t in event_times:
        ekf.predict(t)
        for obs in vision_by_time.get(t, ()):
            reports.append(
                ekf.update_vision(obs.time_s, obs.x_m, obs.y_m, obs.std_m)
            )
        for obs in uwb_by_time.get(t, ()):
            reports.append(ekf.update_uwb(obs.time_s, obs.ranges_m, obs.std_m))
        if t not in truth_by_time:
            continue
        truth_x, truth_y = truth_by_time[t]
        status = ekf.safety(t)
        pos = ekf.position()
        est_x = float(pos[0]) if pos is not None else float("nan")
        est_y = float(pos[1]) if pos is not None else float("nan")
        err_x = est_x - truth_x if pos is not None else float("nan")
        err_y = est_y - truth_y if pos is not None else float("nan")
        err_2d = (
            float(math.hypot(err_x, err_y)) if pos is not None else float("nan")
        )
        records.append(
            {
                "time_s": t,
                "truth_x_m": truth_x,
                "truth_y_m": truth_y,
                "est_x_m": est_x,
                "est_y_m": est_y,
                "error_x_m": err_x,
                "error_y_m": err_y,
                "error_2d_m": err_2d,
                "pos_sigma_m": status.pos_std_m,
                "vision_age_s": status.vision_age_s,
                "uwb_age_s": status.uwb_age_s,
                "vision_rejects": status.vision_rejects,
                "uwb_inliers": status.uwb_inliers,
                "can_descend": status.can_descend,
                "go_around": status.go_around,
                "action": status.action,
            }
        )
    stats = compute_stats(records, ekf)
    return ReplayResult(records=records, stats=stats, ekf=ekf)

def compute_error_stats(
    records: Sequence[dict], scenario: str = "synthetic", seed: int | None = None
) -> dict:
    valid = [r for r in records if math.isfinite(r["error_2d_m"])]
    if valid:
        err_x = np.asarray([r["error_x_m"] for r in valid], dtype=float)
        err_y = np.asarray([r["error_y_m"] for r in valid], dtype=float)
        err = np.asarray([r["error_2d_m"] for r in valid], dtype=float)
        sigma = np.asarray([r["pos_sigma_m"] for r in valid], dtype=float)
        rmse_x = float(np.sqrt(np.mean(err_x**2)))
        rmse_y = float(np.sqrt(np.mean(err_y**2)))
        rmse_2d = float(np.sqrt(np.mean(err**2)))
        mean_err = float(np.mean(err))
        max_err = float(np.max(err))
        p95 = float(np.percentile(err, 95))
        mean_sigma = float(np.mean(sigma))
        final_sigma = float(sigma[-1])
    else:
        rmse_x = rmse_y = rmse_2d = mean_err = max_err = p95 = float("nan")
        mean_sigma = final_sigma = float("nan")
    times = np.asarray([r["time_s"] for r in valid], dtype=float)
    actions = [r["action"] for r in valid]
    n = len(valid)
    go_flags = [bool(r["go_around"]) for r in valid]
    go_events = sum(1 for i, flag in enumerate(go_flags) if flag and (i == 0 or not go_flags[i - 1]))
    go_time = 0.0
    for i, flag in enumerate(go_flags):
        if flag and i + 1 < len(times):
            go_time += float(times[i + 1] - times[i])
    stats: dict = {
        "scenario": scenario,
        "seed": "" if seed is None else seed,
        "samples": n,
        "duration_s": float(times[-1] - times[0]) if n > 1 else 0.0,
        "rmse_x_m": rmse_x,
        "rmse_y_m": rmse_y,
        "rmse_2d_m": rmse_2d,
        "mean_error_m": mean_err,
        "max_error_m": max_err,
        "p95_error_m": p95,
        "mean_pos_sigma_m": mean_sigma,
        "final_pos_sigma_m": final_sigma,
        "descend_fraction": actions.count("DESCEND") / n if n else float("nan"),
        "hold_fraction": actions.count("HOLD") / n if n else float("nan"),
        "go_around_fraction": actions.count("GO_AROUND") / n if n else float("nan"),
        "go_around_events": go_events,
        "go_around_time_s": go_time,
    }
    return stats

def compute_stats(records: Sequence[dict], ekf: DockingEKF) -> dict:
    stats = compute_error_stats(records)
    stats.update(
        {
            "vision_accepted": ekf.vision_accepted,
            "vision_rejected": ekf.vision_rejected,
            "uwb_accepted": ekf.uwb_accepted,
            "uwb_rejected": ekf.uwb_rejected,
        }
    )
    return stats

STATS_COLUMNS = [
    "scenario",
    "seed",
    "samples",
    "duration_s",
    "rmse_x_m",
    "rmse_y_m",
    "rmse_2d_m",
    "mean_error_m",
    "max_error_m",
    "p95_error_m",
    "mean_pos_sigma_m",
    "final_pos_sigma_m",
    "descend_fraction",
    "hold_fraction",
    "go_around_fraction",
    "go_around_events",
    "go_around_time_s",
    "vision_accepted",
    "vision_rejected",
    "uwb_accepted",
    "uwb_rejected",
]

RECORD_COLUMNS = [
    "time_s",
    "truth_x_m",
    "truth_y_m",
    "est_x_m",
    "est_y_m",
    "error_x_m",
    "error_y_m",
    "error_2d_m",
    "pos_sigma_m",
    "vision_age_s",
    "uwb_age_s",
    "vision_rejects",
    "uwb_inliers",
    "can_descend",
    "go_around",
    "action",
]

def _fmt(value) -> object:
    if isinstance(value, float):
        return f"{value:.6f}" if math.isfinite(value) else "nan"
    return value

def write_results(
    result: ReplayResult,
    out_dir: str | Path,
    stats_name: str = "error_stats.csv",
    trajectory_name: str = "trajectory.csv",
) -> tuple[Path, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stats_path = out / stats_name
    with stats_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=STATS_COLUMNS)
        writer.writeheader()
        writer.writerow({k: _fmt(result.stats.get(k, "")) for k in STATS_COLUMNS})
    traj_path = out / trajectory_name
    with traj_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=RECORD_COLUMNS)
        writer.writeheader()
        for record in result.records:
            writer.writerow({k: _fmt(record.get(k, "")) for k in RECORD_COLUMNS})
    return stats_path, traj_path

def replay_scenario(
    config: ScenarioConfig | None = None,
    fusion_config: FusionConfig | None = None,
    scenario_name: str = "synthetic_docking",
) -> ReplayResult:
    cfg = config or ScenarioConfig()
    scenario = generate_scenario(cfg)
    result = replay_trajectory(
        scenario.truth_times_s,
        scenario.truth_xy_m,
        scenario.vision,
        scenario.uwb,
        config=fusion_config,
        anchors=scenario.anchors,
    )
    result.stats["scenario"] = scenario_name
    result.stats["seed"] = cfg.seed
    return result

def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Offline synthetic UAV docking replay (no hardware)."
    )
    parser.add_argument("--out-dir", default="docking/results", help="CSV output directory")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--duration", type=float, default=18.0)
    parser.add_argument("--clean", action="store_true", help="disable injected faults")
    args = parser.parse_args(argv)
    cfg = ScenarioConfig(seed=args.seed, duration_s=args.duration)
    if args.clean:
        cfg = ScenarioConfig(
            seed=args.seed,
            duration_s=args.duration,
            vision_dropout_s=None,
            vision_outlier_times_s=(),
            uwb_outlier_window_s=None,
        )
    result = replay_scenario(
        cfg, scenario_name="synthetic_clean" if args.clean else "synthetic_faults"
    )
    stats_path, traj_path = write_results(result, args.out_dir)
    stats = result.stats
    print(
        "scenario={scenario} samples={samples} rmse_2d={rmse:.4f}m "
        "max_err={max_err:.4f}m vision_acc/rej={va}/{vr} uwb_acc/rej={ua}/{ur} "
        "descend={desc:.1%} go_around_events={ga}".format(
            scenario=stats["scenario"],
            samples=stats["samples"],
            rmse=stats["rmse_2d_m"],
            max_err=stats["max_error_m"],
            va=stats["vision_accepted"],
            vr=stats["vision_rejected"],
            ua=stats["uwb_accepted"],
            ur=stats["uwb_rejected"],
            desc=stats["descend_fraction"],
            ga=stats["go_around_events"],
        )
    )
    print(f"stats_csv={stats_path}")
    print(f"trajectory_csv={traj_path}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
