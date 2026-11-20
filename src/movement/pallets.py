import time
from hal import CONVEYOR_Y

from .state import state

from .movement import (
    conveyor_drop2conveyor_pick_up,
    conveyor_pick_up2pallet,
    movement_main,
    pallet2stack,
    stack2conveyor_drop,
    safeconveyor_drop2conveyor_pick_up,
)


def pallet_A():

    pallet2stack(state1="open", state2="open")
    state.yellow_stack = movement_main(
        name="yellow_stack", level_data=state.yellow_stack, state="close"
    )
    stack2conveyor_drop(state1="close", state2="open")
    CONVEYOR_Y.start()
    time.sleep(5)
    CONVEYOR_Y.stop()
    safeconveyor_drop2conveyor_pick_up(state1="open", state2="open")
    conveyor_drop2conveyor_pick_up(state1="open", state2="open")
    conveyor_pick_up2pallet(state1="close", state2="close")
    state.pallet_matrix = movement_main(
        name="p1", level_data=state.pallet_matrix, state="open"
    )

    pallet2stack(state1="open", state2="open")
    state.red_stack = movement_main(
        name="red_stack", level_data=state.red_stack, state="close"
    )
    stack2conveyor_drop(state1="close", state2="open")
    conveyor_drop2conveyor_pick_up(state1="open", state2="open")
    conveyor_pick_up2pallet(state1="close", state2="close")
    state.pallet_matrix = movement_main(
        name="p2", level_data=state.pallet_matrix, state="open"
    )

    pallet2stack(state1="open", state2="open")
    state.blue_stack = movement_main(
        name="blue_stack", level_data=state.blue_stack, state="close"
    )
    stack2conveyor_drop(state1="open", state2="open")
    conveyor_drop2conveyor_pick_up(state1="open", state2="open")
    conveyor_pick_up2pallet(state1="open", state2="open")
    state.pallet_matrix = movement_main(
        name="p3", level_data=state.pallet_matrix, state="open"
    )
