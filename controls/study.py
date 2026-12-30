from __future__ import annotations

import csv
from pathlib import Path

import numpy as np

def pb_step(x, t, mode, scenario):
    """One 1 ms step of the vertical dynamics model (port of pb_step.m)."""
    dt = 0.001
    X = np.array([1.0, 1.0, -1.0, -1.0]) * 0.18
    Y = np.array([1.0, -1.0, 1.0, -1.0]) * 0.16
    H = np.column_stack([np.ones(4), X, Y])
    x = np.asarray(x, dtype=float).reshape(32)
    q = x[0:7]
    v = x[7:14]
    s = x[14:18]
    u = x[18:22]
    I = x[22:24]
    J = x[24:28]
    cmd = x[28:32]
    ramp = 0.5 - 0.5 * np.cos(np.pi * np.clip((t - 0.5) / 3.0, 0.0, 1.0))
    road = X * np.tan(np.deg2rad(15.0)) * ramp
    if scenario == 2:
        road = -Y * np.tan(np.deg2rad(12.0)) * ramp
    elif scenario == 3:
        phase = np.clip(
            (t - 1.0 - np.array([0.0, 0.0, 0.6, 0.6])) / 0.5, 0.0, 1.0
        )
        road = 0.024 * np.sin(np.pi * phase) ** 2
    elif scenario == 4:
        road = (
            X * np.tan(np.deg2rad(12.0)) + Y * np.tan(np.deg2rad(10.0))
        ) * ramp

    if int(np.floor(1000.0 * t + 0.5)) % 5 == 0 and mode != 0:
        e = -q[1:3]
        trial = I + 0.005 * e
        comb = 1.1 * e + 5.5 * trial - 0.06 * v[1:3]
        ref = H[:, 1:3] @ comb
        scale = max(1.0, float(np.max(np.abs(ref))) / 0.05)
        if mode == 2 and scale > 1:
            d = np.abs(comb)
            excess = (.18*d[0]+.16*d[1]-.05)/.34
            goal = np.sign(comb)*np.minimum([.05/.18,.05/.16], np.maximum(0,d-excess))
            I = trial + .005*(goal-comb)
            ref = H[:,1:3] @ goal
            scale = 1.0
        elif scale == 1.0:
            I = trial

        I = I + 0.005 * (1.0 / scale - 1.0) * comb
        err = ref / scale - s
        raw = 16.0 * err + 8.0 * J - 0.15 * u
        cmd = np.minimum(0.08, np.maximum(-0.08, raw))
        stop = ((s >= .05) & (cmd > 0)) | ((s <= -.05) & (cmd < 0))
        cmd[stop] = 0
        J = J + 0.005 * (err + (cmd - raw) / 2.0)
        J[stop] = 0

    u = u + dt * (cmd - u) / 0.025
    s = np.minimum(0.05, np.maximum(-0.05, s + dt * u))
    u[((s >= 0.05) & (u > 0)) | ((s <= -0.05) & (u < 0))] = 0.0

    F = (
        4000.0 * (q[3:7] + s - H @ q[0:3])
        + 100.0 * (v[3:7] - H @ v[0:3])
    )
    pre = 18.0 * 9.81 / 4.0
    N = np.maximum(
        0.0, pre + 42000.0 * (road - q[3:7]) - 35.0 * v[3:7]
    )
    a = np.concatenate(
        [
            (H.T @ F) / np.array([14.0, 0.48, 0.32]),
            (N - pre - F) / 1.0,
        ]
    )
    v = v + dt * a
    q = q + dt * v
    xn = np.concatenate([q, v, s, u, I, J, cmd])
    y = np.concatenate(
        [
            np.arctan(q[1:3]) * 180.0 / np.pi,
            70.0 + 1000.0 * s,
            np.array([a[0]]),
            np.array([np.min(N)]),
            1000.0 * road,
            1000.0 * cmd,
        ]
    )
    return xn, y

def _fmt(val):
    return f"{float(val):.15g}"

def run_study(out_dir=None):
    """Port of run_study.m: 4 scenarios x {passive, active} over 0..8 s."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    if out_dir is None:
        out_dir = Path(__file__).resolve().parent / "python_results"
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    t = np.arange(8001, dtype=float) * 0.001
    labels = ["pitch15", "roll12", "ridge24", "combined"]
    captions = [
        "Longitudinal ramp, 15 deg",
        "Cross slope, 12 deg",
        "Rounded ridge, 24 mm",
        "Combined grades, 12 and 10 deg",
    ]
    colors = np.array([[0.78, 0.36, 0.13], [0.17,0.29,0.53],[0.02, 0.54, 0.45]])
    legend_labels = ["Fixed", "Cascade PID", "PID + constrained allocation"]

    fig, axes = plt.subplots(2, 2, figsize=(12.6, 7.8), dpi=100)
    fig.patch.set_facecolor("white")
    results = []
    for j in range(4):
        ax = axes[j // 2, j % 2]
        for active in range(3):
            x = np.zeros(32)
            trace = np.zeros((len(t), 16))
            for k in range(len(t)):
                x, y = pb_step(x, t[k], active, j + 1)
                trace[k, :] = y
            assert np.all(np.isfinite(trace))
            assert np.all(np.abs(trace[:, 2:6] - 70.0) <= 50.00001)
            tilt = np.max(np.abs(trace[:, 0:2]), axis=1)
            results.append(
                [
                    labels[j],
                    active,
                    float(np.max(tilt)),
                    float(np.max(tilt[t >= 7.0])),
                    float(np.sqrt(np.mean(trace[:, 6] ** 2))),
                    float(np.min(trace[:, 7])),
                    float(np.min(trace[:, 2:6])),
                    float(np.max(trace[:, 2:6])),
                ]
            )
            if active == 1 and j == 0:
                assert np.max(tilt[t >= 7.0]) < 3.0
                header = [
                    "t_s", "pitch_deg", "roll_deg", "fl_mm", "fr_mm",
                    "rl_mm", "rr_mm", "az_mps2", "min_load_N", "zfL_mm",
                    "zfR_mm", "zrL_mm", "zrR_mm", "cmdFL_mmps",
                    "cmdFR_mmps", "cmdRL_mmps", "cmdRR_mmps",
                ]
                with open(
                    out_dir / "pitch15.csv", "w", newline="", encoding="utf-8"
                ) as fh:
                    writer = csv.writer(fh)
                    writer.writerow(header)
                    for idx in range(0, len(t), 20):
                        writer.writerow(
                            [_fmt(t[idx])]
                            + [_fmt(v) for v in trace[idx]]
                        )
            ax.plot(
                t, tilt, color=colors[active], linewidth=2.0,
                label=legend_labels[active], linestyle="--" if active==2 else "-",
            )
        ax.grid(True, alpha=0.35, linewidth=0.7)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.set_xlabel("Time (s)", fontsize=10)
        ax.set_ylabel("Max axis tilt (deg)", fontsize=10)
        ax.set_title(captions[j], fontsize=11.5)
        ax.legend(loc="best", fontsize=9, framealpha=0.9)
        ax.tick_params(labelsize=9)
    fig.suptitle(
        "PIG-BEAR   /   Vertical dynamics   /   Numerical study, 18 kg",
        fontsize=14,
    )
    fig.subplots_adjust(
        left=0.07, right=0.985, bottom=0.08, top=0.90,
        hspace=0.32, wspace=0.18,
    )
    fig.savefig(
        out_dir / "response.png", dpi=145, facecolor="white"
    )
    plt.close(fig)

    metric_header = [
        "profile", "active", "peak_deg", "last_second_deg",
        "rms_az_mps2", "min_load_N", "min_mm", "max_mm",
    ]
    with open(
        out_dir / "metrics.csv", "w", newline="", encoding="utf-8"
    ) as fh:
        writer = csv.writer(fh)
        writer.writerow(metric_header)
        for row in results:
            writer.writerow(
                [row[0], int(row[1])] + [_fmt(v) for v in row[2:]]
            )
    return results

if __name__ == "__main__":
    run_study()
