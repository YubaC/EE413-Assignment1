"""
Main file for the robot connection script.

This script connects to the robot using the IP address specified in the
`ROBOT_HOST` environment variable.

Usage:
    `uv run poe robot`

Raises:
    ValueError: If the `ROBOT_HOST` environment variable is not set.
"""

import os

from hal import ROBOT
from movement.pallets import pallet_A

ROBOT_HOST = os.getenv("ROBOT_HOST")


# for future reference what parameters goes into function
# def movement_main(current_level: int=0, name, speed: float= 0.25, acceleration: float=0.5) -> int:


def main():
    ROBOT.gripper.open()

    pallet_A()


if __name__ == "__main__":
    if not ROBOT_HOST:
        raise ValueError("ROBOT_HOST environment variable is not set.")
    main()
    # full_pose = [0.480, -0.170, 0.320, 0, -3.14, 0]
    # ROBOT.control.moveL(full_pose, 0.25, 0.25)
