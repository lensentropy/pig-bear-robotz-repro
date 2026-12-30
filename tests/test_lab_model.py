from __future__ import annotations

import ast
import math
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
PKG = REPO / "ros2_ws" / "src" / "pigbear_lab"
EXISTING_BRIDGE = (
    REPO
    / "ros2_ws"
    / "src"
    / "pigbear_robot_ros"
    / "pigbear_robot_ros"
    / "telemetry_bridge.py"
)
URDF_PATH = PKG / "urdf" / "pigbear_lab.urdf"
SDF_PATH = PKG / "worlds" / "pigbear_inspection.sdf"
LAUNCH_PATH = PKG / "launch" / "pigbear_lab.launch.py"
SLAM_PARAMS_PATH = PKG / "config" / "slam_toolbox_params.yaml"
RVIZ_PATH = PKG / "rviz" / "pigbear_lab.rviz"

def _origin(elem) -> tuple[float, float, float]:
    if elem is None:
        return (0.0, 0.0, 0.0)
    xyz = elem.attrib.get("xyz", "0 0 0")
    vals = [float(v) for v in xyz.split()]
    assert len(vals) == 3
    return (vals[0], vals[1], vals[2])

def _pose(elem) -> tuple[float, float, float, float, float, float]:
    pose = elem.find("pose")
    if pose is None:
        return (0.0,) * 6
    vals = [float(v) for v in (pose.text or "").split()]
    assert len(vals) == 6
    return tuple(vals)

@pytest.fixture(scope="module")
def urdf():
    return ET.parse(URDF_PATH).getroot()

@pytest.fixture(scope="module")
def joints(urdf):
    return {j.attrib["name"]: j for j in urdf.findall("joint")}

@pytest.fixture(scope="module")
def links(urdf):
    return {l.attrib["name"]: l for l in urdf.findall("link")}

@pytest.fixture(scope="module")
def sdf():
    return ET.parse(SDF_PATH).getroot()

def test_package_is_independent_ament_python(urdf):
    manifest = ET.parse(PKG / "package.xml").getroot()
    assert manifest.tag == "package" and manifest.attrib["format"] == "3"
    assert manifest.findtext("name") == "pigbear_lab"
    assert manifest.find("export/build_type").text == "ament_python"
    deps = {e.text for e in manifest.findall("exec_depend")}
    for dep in (
        "rclpy",
        "geometry_msgs",
        "tf2_ros",
        "robot_state_publisher",
        "rviz2",
        "launch_ros",
        "pigbear_robot_ros",
        "slam_toolbox",
    ):
        assert dep in deps
    assert (PKG / "resource" / "pigbear_lab").is_file()
    assert (PKG / "pigbear_lab" / "__init__.py").is_file()
    assert (PKG / "setup.cfg").is_file()
    assert urdf.attrib["name"] == "pigbear_lab"

def test_setup_installs_assets_and_entry_point():
    text = (PKG / "setup.py").read_text(encoding="utf-8")
    ast.parse(text)
    for needle in (
        'package_name = "pigbear_lab"',
        'share/ament_index/resource_index/packages',
        "resource/",
        'glob("launch/*.launch.py")',
        'glob("urdf/*.urdf")',
        'glob("worlds/*.sdf")',
        'glob("config/*.yaml")',
        'glob("rviz/*.rviz")',
        "pose_tf_relay = pigbear_lab.pose_tf_relay:main",
        "synthetic_scan = pigbear_lab.scan:main",
    ):
        assert needle in text, f"missing in setup.py: {needle}"
    assert "pigbear_robot_ros" not in text

def test_urdf_frames_are_connected_and_inertias_valid(urdf, links, joints):
    children = {}
    for j in urdf.findall("joint"):
        parent = j.find("parent").attrib["link"]
        child = j.find("child").attrib["link"]
        assert parent in links and child in links
        children.setdefault(parent, []).append(child)
    seen, stack = {"base_footprint"}, ["base_footprint"]
    while stack:
        for child in children.get(stack.pop(), []):
            if child not in seen:
                seen.add(child)
                stack.append(child)
    assert seen == set(links)
    for name, link in links.items():
        inertial = link.find("inertial")
        if inertial is None:
            continue
        mass = float(inertial.find("mass").attrib["value"])
        assert mass > 0.0
        inertia = inertial.find("inertia").attrib
        ixx, iyy, izz = (float(inertia[k]) for k in ("ixx", "iyy", "izz"))
        assert ixx > 0 and iyy > 0 and izz > 0
        assert ixx + iyy >= izz - 1e-9
        assert iyy + izz >= ixx - 1e-9
        assert izz + ixx >= iyy - 1e-9

def test_base_height_and_chassis_plate(urdf, links, joints):
    j = joints["base_footprint_to_base_link"]
    assert j.attrib["type"] == "fixed"
    assert _origin(j.find("origin")) == pytest.approx((0.0, 0.0, 0.18))
    box = links["base_link"].find("visual/geometry/box")
    assert [float(v) for v in box.attrib["size"].split()] == pytest.approx(
        [0.46, 0.18, 0.006]
    )
    assert links["base_link"].find("collision/geometry/box") is not None

def test_wheels_geometry_and_positions(links, joints):
    for corner, sx, sy in (
        ("fl", 0.18, 0.16),
        ("fr", 0.18, -0.16),
        ("rl", -0.18, 0.16),
        ("rr", -0.18, -0.16),
    ):
        wheel_joint = joints[f"wheel_{corner}_joint"]
        assert wheel_joint.attrib["type"] == "continuous"
        assert wheel_joint.find("parent").attrib["link"] == f"suspension_{corner}"
        assert wheel_joint.find("child").attrib["link"] == f"wheel_{corner}"
        axis = [float(v) for v in wheel_joint.find("axis").attrib["xyz"].split()]
        assert axis == pytest.approx([0.0, 1.0, 0.0])
        assert _origin(wheel_joint.find("origin")) == pytest.approx((0.0, 0.0, 0.0))

        cyl = links[f"wheel_{corner}"].find("visual/geometry/cylinder")
        assert float(cyl.attrib["radius"]) == pytest.approx(0.06)
        assert float(cyl.attrib["length"]) == pytest.approx(0.04)

        rpy = links[f"wheel_{corner}"].find("visual/origin").attrib["rpy"]
        assert float(rpy.split()[0]) == pytest.approx(math.pi / 2, abs=1e-6)

        susp_joint = joints[f"suspension_{corner}_joint"]
        assert susp_joint.attrib["type"] == "prismatic"
        assert susp_joint.find("parent").attrib["link"] == "base_link"
        assert susp_joint.find("child").attrib["link"] == f"suspension_{corner}"

        assert _origin(susp_joint.find("origin")) == pytest.approx((sx, sy, -0.12))
        axis = [float(v) for v in susp_joint.find("axis").attrib["xyz"].split()]
        assert axis == pytest.approx([0.0, 0.0, 1.0])
        limit = susp_joint.find("limit").attrib
        assert float(limit["lower"]) == pytest.approx(-0.05)
        assert float(limit["upper"]) == pytest.approx(0.05)

def test_wheelbase_track_and_ground_contact(urdf, links, joints):
    centers = {
        c: _origin(joints[f"suspension_{c}_joint"].find("origin"))
        for c in ("fl", "fr", "rl", "rr")
    }
    wheelbase = centers["fl"][0] - centers["rl"][0]
    track = centers["fl"][1] - centers["fr"][1]
    assert wheelbase == pytest.approx(0.36)
    assert track == pytest.approx(0.32)

    assert 0.18 + centers["fl"][2] == pytest.approx(0.06)
    for c in centers:
        assert f"wheel_{c}_joint" in joints

def test_landing_pad_dimensions_and_position(links, joints):
    j = joints["landing_pad_joint"]
    assert j.attrib["type"] == "fixed"
    x, y, z = _origin(j.find("origin"))
    assert (x, y, z) == pytest.approx((-0.05, 0.0, 0.185))
    assert 0.18 + z == pytest.approx(0.365)  # height above ground
    box = links["landing_pad"].find("visual/geometry/box")
    sx, sy, sz = [float(v) for v in box.attrib["size"].split()]
    assert (sx, sy) == pytest.approx((0.28, 0.28))
    assert sz > 0.0
    assert links["landing_pad"].find("collision/geometry/box") is not None

def test_laser_frame_position(links, joints):
    j = joints["laser_joint"]
    assert j.attrib["type"] == "fixed"
    assert j.find("child").attrib["link"] == "laser_link"
    x, y, z = _origin(j.find("origin"))
    assert (x, y, z) == pytest.approx((0.20, 0.0, 0.145))
    assert 0.18 + z == pytest.approx(0.325)
    assert y == pytest.approx(0.0)

def test_urdf_has_no_external_meshes(urdf):
    assert not urdf.findall(".//mesh")
    for link in urdf.findall("link"):
        for geom in list(link.findall("visual/geometry/*")) + list(
            link.findall("collision/geometry/*")
        ):
            assert geom.tag in {"box", "cylinder", "sphere"}
            if geom.tag == "box":
                dims = [float(v) for v in geom.attrib["size"].split()]
                assert len(dims) == 3 and all(d > 0 for d in dims)
            elif geom.tag == "cylinder":
                assert float(geom.attrib["radius"]) > 0
                assert float(geom.attrib["length"]) > 0

def _model_box_size(model) -> tuple[float, float, float] | None:
    box = model.find(".//collision/geometry/box/size")
    if box is None:
        return None
    return tuple(float(v) for v in box.text.split())

def test_sdf_world_ground_corridor_ramp_tanks(sdf):
    assert sdf.attrib["version"] == "1.7"
    world = sdf.find("world")
    assert world is not None and world.attrib["name"] == "pigbear_inspection"

    assert world.findall(".//plugin") == []
    assert world.findall("include") == []
    models = {m.attrib["name"]: m for m in world.findall("model")}
    for m in models.values():
        assert m.findtext("static") == "true"

    ground = models["ground"]
    gsize = _model_box_size(ground)
    assert gsize == pytest.approx((12.0, 8.0, 0.02))
    gp = _pose(ground)
    assert gp[2] + gsize[2] / 2.0 == pytest.approx(0.0)  # top surface at z=0

    for name, m in models.items():
        pose = _pose(m)
        assert abs(pose[0]) < gsize[0] / 2.0, name
        assert abs(pose[1]) < gsize[1] / 2.0, name

    walls = [m for n, m in models.items() if n.startswith("corridor_wall")]
    assert len(walls) == 3
    left = models["corridor_wall_left"]
    right = models["corridor_wall_right"]
    lsize = _model_box_size(left)
    rsize = _model_box_size(right)
    assert lsize == pytest.approx(rsize)
    assert lsize[0] == pytest.approx(4.4) and lsize[2] == pytest.approx(1.2)
    assert _pose(left)[1] == pytest.approx(-_pose(right)[1])
    corridor_clear_width = _pose(left)[1] - _pose(right)[1] - lsize[1]
    assert corridor_clear_width == pytest.approx(1.8)
    assert _pose(left)[2] - lsize[2] / 2.0 == pytest.approx(0.0)  # walls on ground

    ramp = models["ramp"]
    rsize = _model_box_size(ramp)
    assert rsize[0] == pytest.approx(2.0) and rsize[1] == pytest.approx(1.2)
    pitch = _pose(ramp)[4]
    assert abs(math.degrees(pitch)) == pytest.approx(8.0, abs=1e-4)
    assert pitch < 0.0

    assert _pose(ramp)[2] + rsize[0]/2*math.sin(pitch) + rsize[2]/2*math.cos(pitch) == pytest.approx(0, abs=1e-5)
    assert _pose(ramp)[0] - math.hypot(rsize[0], rsize[2])/2 > _pose(left)[0] + lsize[0]/2

    tanks = [m for n, m in models.items() if n.startswith("tank_")]
    assert len(tanks) == 3
    for tank in tanks:
        cyl = tank.find(".//collision/geometry/cylinder")
        assert float(cyl.findtext("radius")) == pytest.approx(0.45)
        assert float(cyl.findtext("length")) == pytest.approx(1.6)
        pose = _pose(tank)
        assert pose[2] - float(cyl.findtext("length")) / 2.0 == pytest.approx(0.0)
        assert tank.find(".//visual/geometry/cylinder") is not None

def test_tf_audit_existing_bridge_has_no_tf_or_scan():
    text = EXISTING_BRIDGE.read_text(encoding="utf-8")
    assert "TransformBroadcaster" not in text
    assert "StaticTransformBroadcaster" not in text
    assert "create_publisher(LaserScan" not in text
    assert 'frame_id = "base_link"' in text
    assert 'pose.header.frame_id = "odom"' in text
    assert "~/pose_estimate" in text

def test_launch_topics_tf_and_slam_are_non_duplicated():
    text = LAUNCH_PATH.read_text(encoding="utf-8")
    ast.parse(text)

    assert "static_transform_publisher" not in text
    assert "StaticTransformBroadcaster" not in text
    for needle in (
        'package="robot_state_publisher"',
        'executable="robot_state_publisher"',
        '"urdf", "pigbear_lab.urdf"',
        'package="pigbear_lab"',
        'executable="pose_tf_relay"',
        'package="pigbear_robot_ros"',
        'executable="telemetry_bridge"',
        'name="pigbear_telemetry_bridge"',
        "/pigbear_telemetry_bridge/pose_estimate",
        'package="slam_toolbox"',
        'executable="async_slam_toolbox_node"',
        "IfCondition(use_slam)",
        '"config", "slam_toolbox_params.yaml"',
        'package="rviz2"',
        '"rviz", "pigbear_lab.rviz"',
        "use_slam",
        "use_telemetry_bridge",
        "use_rviz",
        "use_pose_tf",
        'executable="synthetic_scan"',
    ):
        assert needle in text, f"missing in launch: {needle}"
    assert text.count('executable="pose_tf_relay"') == 1
    assert text.count('executable="async_slam_toolbox_node"') == 1
    assert 'default_value="false"' in text  # SLAM opt-in by default
    assert 'default_value="true"' in text  # visualization on by default

def test_pose_tf_relay_frames_and_sources():
    src = (PKG / "pigbear_lab" / "pose_tf_relay.py").read_text(encoding="utf-8")
    ast.parse(src)
    for needle in (
        "TransformBroadcaster",
        "PoseStamped",
        "pose_estimate",
        "odom_frame",
        "base_frame",
        "odom",
        "base_footprint",
        "sendTransform",
        "translation.z = 0.0",
    ):
        assert needle in src
    assert "static_transform_publisher" not in src.lower()

def test_slam_params_and_rviz_topic_contract():
    params = SLAM_PARAMS_PATH.read_text(encoding="utf-8")
    for needle in (
        "slam_toolbox:",
        "odom_frame: odom",
        "map_frame: map",
        "base_frame: base_footprint",
        "scan_topic: /scan",
        "mode: mapping",
    ):
        assert needle in params
    assert "scan_topic: /scan" in params

    rviz = RVIZ_PATH.read_text(encoding="utf-8")
    for needle in (
        "rviz_default_plugins/RobotModel",
        "rviz_default_plugins/TF",
        "rviz_default_plugins/LaserScan",
        "Fixed Frame: base_footprint",
        "/robot_description",
        "Value: /scan",
    ):
        assert needle in rviz

def test_synthetic_scan_topic():
    scan = (PKG / "pigbear_lab/scan.py").read_text(encoding="utf-8")
    assert "create_publisher(LaserScan,'/scan'" in scan
    assert "msg.header.frame_id='laser_link'" in scan
    assert "pose_estimate" in scan
