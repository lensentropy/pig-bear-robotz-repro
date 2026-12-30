from glob import glob

from setuptools import find_packages, setup

package_name = "pigbear_lab"

setup(
    name=package_name,
    version="0.1.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        ("share/" + package_name + "/launch", glob("launch/*.launch.py")),
        ("share/" + package_name + "/urdf", glob("urdf/*.urdf")),
        ("share/" + package_name + "/worlds", glob("worlds/*.sdf")),
        ("share/" + package_name + "/config", glob("config/*.yaml")),
        ("share/" + package_name + "/rviz", glob("rviz/*.rviz")),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="PigBear Repro Team",
    maintainer_email="pigbear@example.invalid",
    description="PIG-BEAR ROS 2 lab: URDF, offline inspection SDF and optional SLAM launch",
    license="MIT",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "synthetic_scan = pigbear_lab.scan:main",
            "pose_tf_relay = pigbear_lab.pose_tf_relay:main",
        ],
    },
)
