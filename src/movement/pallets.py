from hal import CONVEYOR_Y, ROBOT

from .movement import (
    conveyor_drop2conveyor_pick_up,
    conveyor_pick_up2pallet,
    lift_after_conveyor_drop,
    lift_after_drop,
    movement_main,
    pallet2conveyor_pickup,
    pallet2stack,
    safeconveyor_drop2conveyor_pick_up,
    stack2conveyor_drop,
)
from .positions import POSITIONS
from .state import state

CONVEYOR_SPACING_M = 0.10
CONVEYOR_BATCH_SIZE = 5
CONVEYOR_FEED_ORDER = ("yellow_stack", "red_stack", "blue_stack")
PALLET_A_TARGETS = ("p1", "p2", "p3", "p4", "p5", "p6", "p7", "p8", "p9")
PALLET_B_TARGETS = ("p1", "p2", "p3") * 3


def _advance_conveyor(distance_m):
    # move_distance remains non-blocking; this recipe waits for estimated braking
    # before descending near the belt or placing the next cube.
    if CONVEYOR_Y.move_distance(distance_m).result() is not True:
        raise RuntimeError("Conveyor move interrupted; recipe stopped.")


def feed_conveyor(queued_cubes: int, picked_cubes: int) -> int:
    """Stage the next pickup, using prior pickups to continue the color order."""
    if queued_cubes:
        _advance_conveyor(CONVEYOR_SPACING_M)
        pallet2conveyor_pickup()
        return queued_cubes

    # Conveyor Y travels along +Y. Use longitudinal distance, not TCP Z or the
    # small lateral offset between the two taught positions.
    travel = (
        POSITIONS["conveyor_Y_pick_up"]["y"] - POSITIONS["conveyor_Y_drop_off"]["y"]
    )
    queue_length = (CONVEYOR_BATCH_SIZE - 1) * CONVEYOR_SPACING_M
    alignment_distance = travel - queue_length

    for index in range(CONVEYOR_BATCH_SIZE):
        color_index = (picked_cubes + index) % len(CONVEYOR_FEED_ORDER)
        stack = CONVEYOR_FEED_ORDER[color_index]
        pallet2stack()
        ROBOT.gripper.open()
        level = movement_main(name=stack, level_data=getattr(state, stack))
        setattr(state, stack, level)
        ROBOT.gripper.close()
        stack2conveyor_drop()
        ROBOT.gripper.release()
        lift_after_conveyor_drop()
        if index < CONVEYOR_BATCH_SIZE - 1:
            _advance_conveyor(CONVEYOR_SPACING_M)

    if alignment_distance > 0:
        _advance_conveyor(alignment_distance)
    safeconveyor_drop2conveyor_pick_up()
    return CONVEYOR_BATCH_SIZE


def _fill_pallet(targets):
    """Place a cube at each target, starting with an empty conveyor."""
    queued_cubes = 0
    for picked_cubes, target in enumerate(targets):
        queued_cubes = feed_conveyor(queued_cubes, picked_cubes)
        conveyor_drop2conveyor_pick_up()
        ROBOT.gripper.close()
        queued_cubes -= 1
        conveyor_pick_up2pallet()
        state.pallet_matrix = movement_main(name=target, level_data=state.pallet_matrix)
        ROBOT.gripper.release()
        lift_after_drop()
    if queued_cubes:
        print(f"Cubes remaining on conveyor Y: {queued_cubes}.", flush=True)


def pallet_A():
    """Fill p1 through p9 with one cube apiece."""
    _fill_pallet(PALLET_A_TARGETS)


def pallet_B():
    """Stack three cubes at each of p1, p2 and p3."""
    _fill_pallet(PALLET_B_TARGETS)
