"""Select a predefined robot recipe using a QR code and a confirming gesture."""

import argparse
import os

# QR payloads are exact recipe identifiers, never Python code or file paths.
RECIPES = {"pallet_A": "Pallet A", "pallet_B": "Pallet B"}


def execute_recipe(recipe_id, *, dry_run=False):
    if recipe_id not in RECIPES:
        raise ValueError(f"Unknown recipe: {recipe_id!r}")
    if dry_run:
        print(f"Dry run: would execute {recipe_id}; no robot connection or motion.")
        return

    # Importing HAL connects to the robot, so defer it until after confirmation.
    from hal import CONVEYOR_Y, ROBOT
    from movement.movement import movement_main
    from movement.pallets import pallet_A, pallet_B

    actions = {"pallet_A": pallet_A, "pallet_B": pallet_B}
    try:
        ROBOT.gripper.open()
        actions[recipe_id]()
        movement_main(name="safe_above_pallet", level_data=0)
    finally:
        try:
            CONVEYOR_Y.stop()
        finally:
            try:
                ROBOT.control.stopScript()
            finally:
                ROBOT.disconnect()


def main(*, dry_run=False):
    if not dry_run and not os.getenv("ROBOT_HOST"):
        raise ValueError("ROBOT_HOST environment variable is not set.")

    from visionTesting import scanner

    print("Supported QR contents: " + ", ".join(RECIPES), flush=True)
    while True:
        recipe_id = scanner.main()
        if recipe_id is None:
            print("Scanning cancelled. No recipe executed.")
            return None
        if recipe_id not in RECIPES:
            print(f"Unknown QR content: {recipe_id!r}. Supported: {', '.join(RECIPES)}")
            continue

        print(f"Confirmed recipe: {RECIPES[recipe_id]}", flush=True)
        execute_recipe(recipe_id, dry_run=dry_run)
        print("Dry run completed." if dry_run else "Recipe completed.", flush=True)
        return recipe_id


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Scan and confirm without connecting to the robot.",
    )
    args = parser.parse_args()
    main(dry_run=args.dry_run)


# from hal import CONVEYOR_Y
# import time

# CONVEYOR_Y.move_distance(0.24)
# CONVEYOR_Y.start()
# time.sleep(1.482)
# CONVEYOR_Y.stop()
