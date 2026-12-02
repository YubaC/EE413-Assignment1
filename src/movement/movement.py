import math

from hal import ROBOT

from .positions import PALLET_HEIGHTS, PALLET_MAP, POSITIONS, STACK_HEIGHTS

DROP_LIFT_METERS = 0.03
CONVEYOR_CLEARANCE_METERS = 0.06
MOVE_L_SPEED = 0.25
MOVE_L_ACCELERATION = 0.5


def movement_main(
    name,
    level_data,
    speed: float = MOVE_L_SPEED,
    acceleration: float = MOVE_L_ACCELERATION,
) -> int | list[list[int]]:

    pos = POSITIONS[name]

    pallet_cell = PALLET_MAP.get(name)
    if pallet_cell is not None:
        row, col = pallet_cell
        stack_height = level_data[row][col]
        target_z = pos.get("z", PALLET_HEIGHTS[stack_height])
    else:
        target_z = pos.get("z", STACK_HEIGHTS[level_data])
    target_rz = pos.get("rz", 0.00)

    full_pose = [pos["x"], pos["y"], target_z, pos["rx"], pos["ry"], target_rz]

    if not ROBOT.control.moveL(full_pose, speed, acceleration):
        raise RuntimeError(f"Move to {name} failed; recipe stopped.")

    if pallet_cell is not None:
        level_data[row][col] += 1
        return level_data
    return level_data - 1


def stack2pallet():
    # movement_main(name="safe_above_tower", level_data=0)
    movement_main(name="safe_above_pallet", level_data=0)


def pallet2stack():
    # movement_main(name="safe_above_pallet", level_data=0)
    movement_main(name="safe_above_tower", level_data=0)


def stack2conveyor_drop():
    movement_main(name="safe_above_tower", level_data=0)
    movement_main(name="conveyor_Y_drop_off", level_data=0)


def conveyor_pick_up2pallet():
    movement_main(name="conveyor_Y_pick_up", level_data=0)
    movement_main(name="safe_above_conveyor_pick_up", level_data=0)
    movement_main(name="safe_above_pallet", level_data=0)


def pallet2conveyor_pickup():
    """Return via pallet clearance, then approach 6 cm above conveyor pickup."""
    movement_main(name="safe_above_pallet", level_data=0)
    pickup = POSITIONS["conveyor_Y_pick_up"]
    pose = [
        pickup["x"],
        pickup["y"],
        pickup["z"] + CONVEYOR_CLEARANCE_METERS,
        pickup["rx"],
        pickup["ry"],
        pickup.get("rz", 0.0),
    ]
    if not ROBOT.control.moveL(pose, MOVE_L_SPEED, MOVE_L_ACCELERATION):
        raise RuntimeError("Return to conveyor pickup failed; recipe stopped.")


def conveyor_drop2conveyor_pick_up():
    """Descend to conveyor pickup without changing the current orientation."""
    pickup = POSITIONS["conveyor_Y_pick_up"]
    pose = _actual_pose()
    pose[:3] = [pickup["x"], pickup["y"], pickup["z"]]
    if not ROBOT.control.moveL(pose, MOVE_L_SPEED, MOVE_L_ACCELERATION):
        raise RuntimeError("Conveyor pickup descent failed; recipe stopped.")


def safeconveyor_drop2conveyor_pick_up():
    """Move directly above pickup, preserving orientation after the drop lift."""
    pickup = POSITIONS["conveyor_Y_pick_up"]
    pose = _actual_pose()
    pose[:3] = [pickup["x"], pickup["y"], pickup["z"] + CONVEYOR_CLEARANCE_METERS]
    if not ROBOT.control.moveL(pose, MOVE_L_SPEED, MOVE_L_ACCELERATION):
        raise RuntimeError("Conveyor transfer failed; recipe stopped.")


def lift_after_conveyor_drop():
    """Lift at least 6 cm, high enough for a level transfer above pickup."""
    lift_after_drop(
        distance=CONVEYOR_CLEARANCE_METERS,
        minimum_z=POSITIONS["conveyor_Y_pick_up"]["z"] + CONVEYOR_CLEARANCE_METERS,
    )


def _actual_pose():
    pose = list(ROBOT.receive.getActualTCPPose())
    if len(pose) != 6 or not all(math.isfinite(value) for value in pose):
        raise RuntimeError("Cannot move: invalid actual TCP pose.")
    return pose


def lift_after_drop(
    distance: float = DROP_LIFT_METERS,
    speed: float = MOVE_L_SPEED,
    acceleration: float = MOVE_L_ACCELERATION,
    *,
    minimum_z: float | None = None,
) -> None:
    """Lift vertically in base-frame +Z, preserving current XY and orientation.

    Call after release() completes and before any lateral move or full opening.
    This uses the measured TCP pose, not the already-incremented pallet level.
    """
    if not math.isfinite(distance) or distance <= 0:
        raise ValueError("Drop lift distance must be finite and positive.")
    pose = _actual_pose()
    pose[2] += distance
    if minimum_z is not None:
        if not math.isfinite(minimum_z):
            raise ValueError("Minimum lift Z must be finite.")
        pose[2] = max(pose[2], minimum_z)
    if not ROBOT.control.moveL(pose, speed, acceleration):
        raise RuntimeError("Drop clearance lift failed; recipe stopped.")
