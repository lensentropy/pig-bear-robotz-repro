from __future__ import annotations

from dataclasses import dataclass

import numpy as np

TAG_SIZE_M = 0.12  # AprilTag black-border outer edge, 120 mm

TAG_CORNERS_M = np.array(
    [
        [+TAG_SIZE_M / 2, +TAG_SIZE_M / 2],
        [-TAG_SIZE_M / 2, +TAG_SIZE_M / 2],
        [-TAG_SIZE_M / 2, -TAG_SIZE_M / 2],
        [+TAG_SIZE_M / 2, -TAG_SIZE_M / 2],
    ],
    dtype=float,
)

@dataclass(frozen=True)
class CameraIntrinsics:
    fx: float = 500.0
    fy: float = 500.0
    cx: float = 640.0
    cy: float = 480.0

@dataclass(frozen=True)
class TagPose:
    x_m: float          # camera/drone forward offset from tag centre
    y_m: float          # camera/drone left offset from tag centre
    height_m: float     # camera height above the horizontal tag plane
    reprojection_rms_px: float

def project_tag_corners(
    relative_xy: tuple[float, float],
    height_m: float,
    camera: CameraIntrinsics = CameraIntrinsics(),
    tag_size_m: float = TAG_SIZE_M,
) -> np.ndarray:
    """Project the four tag corners to pixels for a downward-looking camera."""
    if height_m <= 0.0:
        raise ValueError("height_m must be positive")
    if tag_size_m <= 0.0:
        raise ValueError("tag_size_m must be positive")
    x, y = float(relative_xy[0]), float(relative_xy[1])
    half = tag_size_m / 2.0
    corners = np.array(
        [[+half, +half], [-half, +half], [-half, -half], [+half, -half]],
        dtype=float,
    )

    u = camera.cx + camera.fx * (y - corners[:, 1]) / height_m
    v = camera.cy + camera.fy * (x - corners[:, 0]) / height_m
    return np.column_stack((u, v))

def solve_tag_pose(
    corners_px: np.ndarray,
    camera: CameraIntrinsics = CameraIntrinsics(),
    tag_size_m: float = TAG_SIZE_M,
) -> TagPose | None:
    pixels = np.asarray(corners_px, dtype=float)
    if pixels.shape != (4, 2) or not np.all(np.isfinite(pixels)):
        return None
    if camera.fx <= 0.0 or camera.fy <= 0.0 or tag_size_m <= 0.0:
        return None
    center = pixels.mean(axis=0)
    edge_lengths = [
        float(np.linalg.norm(pixels[i] - pixels[(i + 1) % 4])) for i in range(4)
    ]
    mean_edge_px = float(np.mean(edge_lengths))
    if not np.isfinite(mean_edge_px) or mean_edge_px <= 1e-6:
        return None
    focal = float(np.sqrt(camera.fx * camera.fy))
    height_m = focal * tag_size_m / mean_edge_px
    x_m = float((center[1] - camera.cy) * height_m / camera.fy)
    y_m = float((center[0] - camera.cx) * height_m / camera.fx)
    if not (np.isfinite(x_m) and np.isfinite(y_m) and np.isfinite(height_m)):
        return None
    if height_m <= 0.0:
        return None
    reproj = project_tag_corners((x_m, y_m), height_m, camera, tag_size_m)

    centered_obs = pixels - center
    centered_pred = reproj - reproj.mean(axis=0)
    obs_angle = np.arctan2(centered_obs[0, 0], centered_obs[0, 1])
    pred_angle = np.arctan2(centered_pred[0, 0], centered_pred[0, 1])
    dtheta = obs_angle - pred_angle
    rot = np.array([[np.cos(dtheta), -np.sin(dtheta)], [np.sin(dtheta), np.cos(dtheta)]])
    residual = centered_obs - centered_pred @ rot.T
    rms = float(np.sqrt(np.mean(np.sum(residual**2, axis=1))))
    return TagPose(x_m=x_m, y_m=y_m, height_m=height_m, reprojection_rms_px=rms)
