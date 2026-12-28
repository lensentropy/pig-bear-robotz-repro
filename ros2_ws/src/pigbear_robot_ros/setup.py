from glob import glob
import os

from setuptools import find_packages, setup

package_name = "pigbear_robot_ros"

setup(
    name=package_name,
    version="0.1.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        ("share/" + package_name + "/launch", glob("launch/*.launch.py")),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="PigBear Repro Team",
    maintainer_email="pigbear@example.invalid",
    description="ROS 2 telemetry bridge and A*/DWA navigation node for PIG-BEAR (PigBear Link Protocol v1)",
    license="MIT",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "telemetry_bridge = pigbear_robot_ros.telemetry_bridge:main",
            "nav_node = pigbear_robot_ros.nav_node:main",
        ],
    },
)
