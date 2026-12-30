from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

CONTROLS = Path(__file__).resolve().parents[1] / "controls"
if str(CONTROLS) not in sys.path:
    sys.path.insert(0, str(CONTROLS))

import study  # noqa: E402

def test_zero_equilibrium_and_shapes():
    for mode in (0, 1):
        xn, y = study.pb_step(np.zeros(32), 0.0, mode, 1)
        assert xn.shape == (32,)
        assert y.shape == (16,)
        assert np.allclose(xn, 0.0, atol=1e-14)
        assert np.all(np.isfinite(y))
        assert np.allclose(y[0:2], 0.0, atol=1e-14)
        assert np.allclose(y[2:6], 70.0, atol=1e-12)
        assert np.isclose(y[6], 0.0, atol=1e-12)
        assert np.isclose(y[7], 18.0 * 9.81 / 4.0, atol=1e-12)
        assert np.allclose(y[8:16], 0.0, atol=1e-12)

def test_fixed_mode_does_not_update_controller():
    x = np.zeros(32)
    x[1] = 0.2
    x[8] = 0.1
    xn, y = study.pb_step(x, 0.005, 0, 1)
    assert np.all(xn[22:32] == 0.0)
    assert np.all(y[12:16] == 0.0)

def test_travel_stops_zero_outward_velocity():
    x = np.zeros(32)
    x[14] = 0.0499
    x[15] = -0.0499
    x[18] = 1.0
    x[19] = -1.0
    xn, y = study.pb_step(x, 0.0, 0, 1)
    assert xn[14] == 0.05
    assert xn[15] == -0.05
    assert xn[18] == 0.0
    assert xn[19] == 0.0
    assert np.all(np.abs(xn[14:18]) <= 0.05 + 1e-15)

def test_inward_velocity_survives_at_stop():
    x = np.zeros(32)
    x[14] = 0.05
    x[18] = -0.01
    xn, _ = study.pb_step(x, 0.0, 0, 1)
    assert xn[14] < 0.05
    assert xn[18] < 0.0

def test_road_inputs_and_controller_clamp():
    zero = np.zeros(32)
    _, y1 = study.pb_step(zero, 4.0, 0, 1)
    exp1 = np.array([1, 1, -1, -1]) * 180.0 * np.tan(np.deg2rad(15.0))
    assert np.allclose(y1[8:12], exp1, rtol=1e-12, atol=1e-9)

    _, y2 = study.pb_step(zero, 4.0, 0, 2)
    exp2 = -np.array([1, -1, 1, -1]) * 160.0 * np.tan(np.deg2rad(12.0))
    assert np.allclose(y2[8:12], exp2, rtol=1e-12, atol=1e-9)

    _, y3a = study.pb_step(zero, 1.0, 0, 3)
    _, y3b = study.pb_step(zero, 1.25, 0, 3)
    assert np.allclose(y3a[8:12], 0.0, atol=1e-12)
    assert np.allclose(y3b[8:12], [24.0, 24.0, 0.0, 0.0], atol=1e-9)

    _, y4 = study.pb_step(zero, 4.0, 0, 4)
    exp4 = (
        np.array([1, 1, -1, -1]) * 180.0 * np.tan(np.deg2rad(12.0))
        + np.array([1, -1, 1, -1]) * 160.0 * np.tan(np.deg2rad(10.0))
    )
    assert np.allclose(y4[8:12], exp4, rtol=1e-12, atol=1e-9)

    x = np.zeros(32)
    x[1] = 0.3
    for k in range(6):
        x, y = study.pb_step(x, k * 0.005, 1, 1)
        assert np.all(np.abs(y[12:16]) <= 80.0 + 1e-12)
        assert np.all(np.abs(x[14:18]) <= 0.05 + 1e-15)
        assert np.all(np.isfinite(x)) and np.all(np.isfinite(y))
