from __future__ import annotations

from dataclasses import dataclass
from math import inf, hypot
from typing import Mapping

import numpy as np


def _as_finite_time(value: float, name: str = "time_s") -> float:
    try:
        t = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} must be finite") from exc
    if not np.isfinite(t):
        raise ValueError(f"{name} must be finite")
    return t


def _parse_time(value: float) -> float | None:
    try:
        t = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return t if np.isfinite(t) else None


def _as_positive_std(value: float | None, default: float) -> float:
    try:
        sigma = float(default if value is None else value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("std_m must be positive and finite") from exc
    if not np.isfinite(sigma) or sigma <= 0.0:
        raise ValueError("std_m must be positive and finite")
    return sigma


def _finite_variance(sigma: float) -> float | None:
    with np.errstate(over="ignore"):
        var = float(np.float64(sigma) ** 2)
    return var if np.isfinite(var) else None


def _mapping_entry_count(value: object) -> int:
    try:
        return max(1, len(value))  # type: ignore[arg-type]
    except (TypeError, AttributeError):
        return 1

@dataclass(frozen=True)
class Anchor:
    id: str
    x: float
    y: float

DEFAULT_ANCHORS = (
    Anchor("A0", -0.30, -0.22),
    Anchor("A1", +0.30, -0.22),
    Anchor("A2", +0.30, +0.22),
    Anchor("A3", -0.30, +0.22),
)

@dataclass(frozen=True)
class FusionConfig:
    vision_std_m: float = 0.03
    uwb_range_std_m: float = 0.04
    process_accel_std_mps2: float = 0.8
    init_vel_std_mps: float = 1.0
    vision_gate_chi2: float = 13.82       # 2-DOF, 99.9 %
    uwb_gate_chi2: float = 9.21           # 1-DOF, 99 %
    vision_timeout_s: float = 0.5
    uwb_timeout_s: float = 0.5
    go_around_timeout_s: float = 1.2
    max_vision_rejects_before_no_descend: int = 3
    max_vision_rejects_before_go_around: int = 5
    max_descend_pos_std_m: float = 0.03
    max_offset_m: float = 0.03
    max_speed_mps: float = 0.12
    min_uwb_anchors_for_descend: int = 3

@dataclass(frozen=True)
class VisionObservation:
    time_s: float
    x_m: float
    y_m: float
    std_m: float | None = None

@dataclass(frozen=True)
class UwbObservation:
    time_s: float
    ranges_m: Mapping[str, float]
    std_m: float | None = None

@dataclass(frozen=True)
class UpdateReport:
    sensor: str
    accepted: int
    rejected: int
    nis: tuple[float, ...] = ()
    initialized: bool = False

@dataclass(frozen=True)
class SafetyStatus:
    time_s: float
    action: str                 # "DESCEND" | "HOLD" | "GO_AROUND"
    can_descend: bool
    go_around: bool
    initialized: bool
    vision_age_s: float
    uwb_age_s: float
    pos_std_m: float
    vision_rejects: int
    uwb_inliers: int
    reasons: tuple[str, ...]

class DockingEKF:
    """Constant-velocity EKF: state = [x, y, vx, vy] (m, m/s)."""

    def __init__(
        self,
        anchors: tuple[Anchor, ...] | list[Anchor] = DEFAULT_ANCHORS,
        config: FusionConfig | None = None,
    ) -> None:
        self.config = config or FusionConfig()
        self.anchors = {a.id: a for a in anchors}
        self.time_s: float | None = None
        self.x: np.ndarray | None = None
        self.P: np.ndarray | None = None
        self.last_vision_time_s: float | None = None
        self.last_uwb_time_s: float | None = None
        self.consecutive_vision_rejects = 0
        self.last_uwb_inliers = 0
        self.vision_accepted = 0
        self.vision_rejected = 0
        self.uwb_accepted = 0
        self.uwb_rejected = 0

    @property
    def initialized(self) -> bool:
        return self.x is not None and self.P is not None

    def position(self) -> np.ndarray | None:
        return None if self.x is None else self.x[:2].copy()

    @property
    def pos_std_m(self) -> float:
        if self.P is None or self.P.shape != (4, 4) or not np.all(np.isfinite(self.P)):
            return inf
        cov = 0.5 * (self.P[:2, :2] + self.P[:2, :2].T)
        try:
            eig = np.linalg.eigvalsh(cov)
        except np.linalg.LinAlgError:
            return inf
        return float(np.sqrt(max(float(eig[-1]), 0.0)))

    def predict(self, time_s: float) -> None:
        time_s = _as_finite_time(time_s)
        current = self.time_s
        if current is not None and time_s < current - 1e-9:
            raise ValueError("time went backwards")
        dt = 0.0 if current is None else max(0.0, time_s - current)
        if self.initialized and dt > 0.0:
            f = np.array(
                [
                    [1.0, 0.0, dt, 0.0],
                    [0.0, 1.0, 0.0, dt],
                    [0.0, 0.0, 1.0, 0.0],
                    [0.0, 0.0, 0.0, 1.0],
                ]
            )
            q = self.config.process_accel_std_mps2**2
            q_mat = q * np.array(
                [
                    [dt**3 / 3.0, 0.0, dt**2 / 2.0, 0.0],
                    [0.0, dt**3 / 3.0, 0.0, dt**2 / 2.0],
                    [dt**2 / 2.0, 0.0, dt, 0.0],
                    [0.0, dt**2 / 2.0, 0.0, dt],
                ]
            )
            self.x = f @ self.x
            self.P = f @ self.P @ f.T + q_mat
            self.P = 0.5 * (self.P + self.P.T)
        self.time_s = time_s if current is None else max(current, time_s)

    def _reject_vision(self, nis: tuple[float, ...] = ()) -> UpdateReport:
        self.vision_rejected += 1
        self.consecutive_vision_rejects += 1
        return UpdateReport("vision", 0, 1, nis)

    def update_vision(
        self,
        time_s: float,
        x_m: float,
        y_m: float,
        std_m: float | None = None,
    ) -> UpdateReport:
        cfg = self.config
        try:
            z = np.array([float(x_m), float(y_m)], dtype=float)
        except (TypeError, ValueError, OverflowError):
            return self._reject_vision()
        if z.shape != (2,) or not np.all(np.isfinite(z)):
            return self._reject_vision()
        sigma = _as_positive_std(std_m, cfg.vision_std_m)
        var = _finite_variance(sigma)
        t = _parse_time(time_s)
        if t is None or (self.time_s is not None and t < self.time_s - 1e-9):
            return self._reject_vision()
        if var is None:
            return self._reject_vision()
        self.predict(t)
        r_cov = np.eye(2) * var
        if not self.initialized:
            self.x = np.array([z[0], z[1], 0.0, 0.0], dtype=float)
            self.P = np.diag(
                [
                    var,
                    var,
                    cfg.init_vel_std_mps**2,
                    cfg.init_vel_std_mps**2,
                ]
            )
            self.last_vision_time_s = t
            self.consecutive_vision_rejects = 0
            self.vision_accepted += 1
            return UpdateReport("vision", 1, 0, initialized=True)
        h_mat = np.array([[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0]])
        innovation = z - h_mat @ self.x
        s_mat = h_mat @ self.P @ h_mat.T + r_cov
        if not (np.all(np.isfinite(innovation)) and np.all(np.isfinite(s_mat))):
            return self._reject_vision()
        try:
            nis = float(innovation @ np.linalg.solve(s_mat, innovation))
            k = np.linalg.solve(s_mat, h_mat @ self.P).T
        except np.linalg.LinAlgError:
            return self._reject_vision()
        if not np.isfinite(nis) or nis > cfg.vision_gate_chi2:
            return self._reject_vision((nis,))
        x_new = self.x + k @ innovation
        i_kh = np.eye(4) - k @ h_mat
        p_new = i_kh @ self.P @ i_kh.T + k @ r_cov @ k.T
        p_new = 0.5 * (p_new + p_new.T)
        if not (np.all(np.isfinite(x_new)) and np.all(np.isfinite(p_new))):
            return self._reject_vision()
        self.x = x_new
        self.P = p_new
        self.last_vision_time_s = t
        self.consecutive_vision_rejects = 0
        self.vision_accepted += 1
        return UpdateReport("vision", 1, 0, (nis,))

    def update_uwb(
        self,
        time_s: float,
        ranges_m: Mapping[str, float],
        std_m: float | None = None,
    ) -> UpdateReport:
        cfg = self.config
        sigma = _as_positive_std(std_m, cfg.uwb_range_std_m)
        var = _finite_variance(sigma)
        t = _parse_time(time_s)
        if t is None or (self.time_s is not None and t < self.time_s - 1e-9):
            count = _mapping_entry_count(ranges_m)
            self.uwb_rejected += count
            return UpdateReport("uwb", 0, count)
        if var is None:
            count = _mapping_entry_count(ranges_m)
            self.uwb_rejected += count
            return UpdateReport("uwb", 0, count)
        try:
            items = ranges_m.items()
        except (AttributeError, TypeError):
            self.uwb_rejected += 1
            return UpdateReport("uwb", 0, 1)
        valid: list[tuple[Anchor, float]] = []
        rejected = 0
        for anchor_id, value in items:
            try:
                anchor = self.anchors.get(str(anchor_id))
            except (TypeError, ValueError):
                anchor = None
            try:
                rng = float(value)
            except (TypeError, ValueError, OverflowError):
                rng = float("nan")
            if anchor is None or not np.isfinite(rng) or rng < 0.0:
                rejected += 1
                continue
            valid.append((anchor, rng))
        invalid = rejected
        self.uwb_rejected += invalid
        if not valid:
            self.last_uwb_inliers = 0
            return UpdateReport("uwb", 0, rejected)
        self.predict(t)
        if not self.initialized:
            initial = self._multilaterate(valid, sigma)
            if initial is None:
                self.last_uwb_inliers = 0
                self.uwb_rejected += len(valid)
                return UpdateReport("uwb", 0, rejected + len(valid))
            x0, cov0 = initial
            if not (np.all(np.isfinite(x0)) and np.all(np.isfinite(cov0))):
                self.last_uwb_inliers = 0
                self.uwb_rejected += len(valid)
                return UpdateReport("uwb", 0, rejected + len(valid))
            self.x = x0
            self.P = np.diag(
                [var, var,
                 cfg.init_vel_std_mps**2, cfg.init_vel_std_mps**2]
            )
            self.P[:2, :2] = 0.5 * (cov0 + cov0.T) + np.eye(2) * 1e-6
            self.last_uwb_time_s = t
            self.last_uwb_inliers = len(valid)
            self.uwb_accepted += len(valid)
            return UpdateReport("uwb", len(valid), rejected, initialized=True)
        accepted = 0
        nis_values: list[float] = []
        for anchor, rng in valid:
            dx = float(self.x[0] - anchor.x)
            dy = float(self.x[1] - anchor.y)
            with np.errstate(over="ignore", invalid="ignore"):
                predicted = hypot(dx, dy)
            if not np.isfinite(predicted) or predicted < 1e-6:
                rejected += 1
                continue
            h_mat = np.array([[dx / predicted, dy / predicted, 0.0, 0.0]])
            if not np.all(np.isfinite(h_mat)):
                rejected += 1
                continue
            innovation = rng - predicted
            s_val = float((h_mat @ self.P @ h_mat.T).item() + var)
            if not np.isfinite(s_val) or s_val <= 0.0:
                rejected += 1
                continue
            with np.errstate(over="ignore", invalid="ignore"):
                nis = float(innovation * innovation / s_val)
            if not np.isfinite(nis) or nis > cfg.uwb_gate_chi2:
                rejected += 1
                continue
            k = (self.P @ h_mat.T) / s_val
            x_new = self.x + (k[:, 0] * innovation)
            i_kh = np.eye(4) - k @ h_mat
            p_new = i_kh @ self.P @ i_kh.T + k @ k.T * var
            p_new = 0.5 * (p_new + p_new.T)
            if not (np.all(np.isfinite(x_new)) and np.all(np.isfinite(p_new))):
                rejected += 1
                continue
            self.x = x_new
            self.P = p_new
            accepted += 1
            nis_values.append(nis)
        self.uwb_rejected += rejected - invalid
        self.uwb_accepted += accepted
        self.last_uwb_inliers = accepted
        if accepted > 0:
            self.last_uwb_time_s = t
        return UpdateReport("uwb", accepted, rejected, tuple(nis_values))

    def _multilaterate(
        self, valid: list[tuple[Anchor, float]], sigma: float
    ) -> tuple[np.ndarray, np.ndarray] | None:
        if len(valid) < 3:
            return None
        try:
            p0, r0 = valid[0]
            rows, rhs = [], []
            for anchor, rng in valid[1:]:
                rows.append([2.0 * (anchor.x - p0.x), 2.0 * (anchor.y - p0.y)])
                rhs.append(
                    r0**2 - rng**2 + anchor.x**2 + anchor.y**2 - p0.x**2 - p0.y**2
                )
            a_mat = np.asarray(rows, dtype=float)
            b_vec = np.asarray(rhs, dtype=float)
            if not (np.all(np.isfinite(a_mat)) and np.all(np.isfinite(b_vec))):
                return None
            if np.linalg.matrix_rank(a_mat) < 2:
                return None
            xy, *_ = np.linalg.lstsq(a_mat, b_vec, rcond=None)
        except (OverflowError, ValueError, np.linalg.LinAlgError):
            return None
        if not np.all(np.isfinite(xy)):
            return None
        jac = []
        for anchor, rng in valid:
            dx, dy = float(xy[0] - anchor.x), float(xy[1] - anchor.y)
            dist = hypot(dx, dy)
            if not np.isfinite(dist) or dist < 1e-9:
                return None

            residual = abs(dist - rng)
            if not np.isfinite(residual) or residual > 4.0 * sigma + 0.02:
                return None
            jac.append([dx / dist, dy / dist])
        j_mat = np.asarray(jac, dtype=float)
        if not np.all(np.isfinite(j_mat)):
            return None
        try:
            if np.linalg.matrix_rank(j_mat) < 2:
                return None
            cov = np.linalg.inv(j_mat.T @ j_mat) * float(np.float64(sigma) ** 2)
        except np.linalg.LinAlgError:
            return None
        if not np.all(np.isfinite(cov)):
            return None
        state = np.array([xy[0], xy[1], 0.0, 0.0], dtype=float)
        return state, cov

    def safety(self, time_s: float | None = None) -> SafetyStatus:
        if time_s is None:
            time_s = 0.0 if self.time_s is None else self.time_s
        time_s = _as_finite_time(time_s)
        if self.time_s is not None and time_s < self.time_s - 1e-9:
            raise ValueError("time went backwards")
        if self.time_s is not None and time_s > self.time_s + 1e-9:
            self.predict(time_s)
        cfg = self.config
        now = time_s if self.time_s is None else max(time_s, self.time_s)
        vision_age = (
            inf
            if self.last_vision_time_s is None
            else max(0.0, now - self.last_vision_time_s)
        )
        uwb_age = (
            inf if self.last_uwb_time_s is None else max(0.0, now - self.last_uwb_time_s)
        )
        initialized = self.initialized
        sigma = self.pos_std_m
        reasons: list[str] = []
        if not initialized:
            reasons.append("not_initialized")
        if vision_age > cfg.vision_timeout_s:
            reasons.append("vision_timeout")
        if self.consecutive_vision_rejects >= cfg.max_vision_rejects_before_no_descend:
            reasons.append("vision_outliers")
        if uwb_age > cfg.uwb_timeout_s:
            reasons.append("uwb_timeout")
        if self.last_uwb_inliers < cfg.min_uwb_anchors_for_descend:
            reasons.append("uwb_insufficient_inliers")
        if sigma > cfg.max_descend_pos_std_m:
            reasons.append("position_uncertainty")
        if initialized:
            if not np.all(np.isfinite(self.x)) or not np.isfinite(sigma):
                reasons.append("invalid_state")
            if np.linalg.norm(self.x[:2]) > cfg.max_offset_m:
                reasons.append("off_center")
            if np.linalg.norm(self.x[2:]) > cfg.max_speed_mps:
                reasons.append("lateral_speed")
        can_descend = initialized and not reasons
        go_reasons: list[str] = []
        if initialized:
            if vision_age > cfg.go_around_timeout_s:
                go_reasons.append("vision_lost_go_around")
            if self.consecutive_vision_rejects >= cfg.max_vision_rejects_before_go_around:
                go_reasons.append("vision_outliers_go_around")
            if uwb_age > cfg.go_around_timeout_s:
                go_reasons.append("uwb_lost_go_around")
        go_around = bool(go_reasons)
        if go_around:
            can_descend = False
            action = "GO_AROUND"
        elif can_descend:
            action = "DESCEND"
        else:
            action = "HOLD"
        all_reasons = tuple(dict.fromkeys(reasons + go_reasons))
        return SafetyStatus(
            time_s=time_s,
            action=action,
            can_descend=can_descend,
            go_around=go_around,
            initialized=initialized,
            vision_age_s=vision_age,
            uwb_age_s=uwb_age,
            pos_std_m=sigma,
            vision_rejects=self.consecutive_vision_rejects,
            uwb_inliers=self.last_uwb_inliers,
            reasons=all_reasons,
        )
