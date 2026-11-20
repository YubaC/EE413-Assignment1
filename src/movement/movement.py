from hal import ROBOT

from .positions import PALLET_HEIGHTS, PALLET_MAP, POSITIONS, STACK_HEIGHTS

last_state = "open"


def movement_main(
    name, level_data, state, speed: float = 0.25, acceleration: float = 0.5
) -> int:

    pos = POSITIONS[name]

    if name in PALLET_MAP:
        row, col = PALLET_MAP[name]
        stack_height = level_data[row][col]
        target_z = pos.get("z", PALLET_HEIGHTS[stack_height])

        level_data[row][col] += 1
    else:
        target_z = pos.get("z", STACK_HEIGHTS[level_data])
        level_data += 1
    target_rz = pos.get("rz", 0.00)

    full_pose = [pos["x"], pos["y"], target_z, pos["rx"], pos["ry"], target_rz]

    ROBOT.control.moveL(full_pose, speed, acceleration)
    state_check(state)

    return level_data


def state_check(state):
    global last_state
    if last_state != state:
        if state == "open":
            ROBOT.gripper.open()

        else:
            ROBOT.gripper.close()

        last_state = state


def stack2pallet(state1, state2):
    movement_main(name="safe_above_tower", level_data=0, state=state1)
    movement_main(name="safe_above_pallet", level_data=0, state=state2)


def pallet2stack(state1, state2):
    movement_main(name="safe_above_pallet", level_data=0, state=state1)
    movement_main(name="safe_above_tower", level_data=0, state=state2)


def stack2conveyor_drop(state1, state2):
    movement_main(name="safe_above_tower", level_data=0, state=state1)
    movement_main(name="conveyor_Y_drop_off", level_data=0, state=state2)


def conveyor_pick_up2pallet(state1, state2):
    movement_main(name="conveyor_Y_pick_up", level_data=0, state=state1)
    movement_main(name="safe_above_pallet", level_data=0, state=state2)


def conveyor_drop2conveyor_pick_up(state1, state2):
    # movement_main(name="conveyor_Y_drop_off", level_data=0, state=state1)
    movement_main(name="conveyor_Y_pick_up", level_data=0, state=state2)


def safeconveyor_drop2conveyor_pick_up(state1, state2):
    movement_main(name="safe_above_conveyor_drop", level_data=0, state=state1)
    movement_main(name="safe_above_conveyor_pick_up", level_data=0, state=state2)
