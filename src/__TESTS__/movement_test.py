"""Verify recipe command ordering without importing the real hardware package."""

import importlib
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import pytest


@pytest.fixture
def recipe_env(monkeypatch):
    events = []
    robot = SimpleNamespace(
        control=Mock(),
        receive=Mock(),
        gripper=SimpleNamespace(
            open=lambda: events.append("open"),
            close=lambda: events.append("close"),
            release=lambda: events.append("release"),
        ),
    )
    robot.receive.getActualTCPPose.return_value = [0.5, -0.2, 0.26, 0.0, -3.14, 0.0]

    def move_distance(distance):
        events.append(("belt move", distance))

        def result():
            events.append(("belt settled", distance))
            return True

        return SimpleNamespace(result=result)

    conveyor = SimpleNamespace(
        move_distance=move_distance,
        start=lambda: events.append("belt start"),
        stop=lambda: events.append("belt stop"),
    )
    monkeypatch.setitem(
        sys.modules, "hal", SimpleNamespace(ROBOT=robot, CONVEYOR_Y=conveyor)
    )
    package = "isolated_movement"
    namespace = ModuleType(package)
    namespace.__path__ = [str(Path(__file__).resolve().parents[1] / "movement")]
    monkeypatch.setitem(sys.modules, package, namespace)
    # Register child entries with monkeypatch so each test gets fresh recipe state.
    for name in ("positions", "state", "movement", "pallets"):
        monkeypatch.delitem(sys.modules, f"{package}.{name}", raising=False)
    movement = importlib.import_module(f"{package}.movement")
    pallets = importlib.import_module(f"{package}.pallets")
    original_move = movement.movement_main

    def move(name, level_data, **kwargs):
        events.append(("move", name))
        return original_move(name, level_data, **kwargs)

    monkeypatch.setattr(movement, "movement_main", move)
    monkeypatch.setattr(pallets, "movement_main", move)
    original_lift = movement.lift_after_drop

    def lift():
        events.append("lift")
        return original_lift()

    monkeypatch.setattr(pallets, "lift_after_drop", lift)
    original_conveyor_lift = movement.lift_after_conveyor_drop

    def conveyor_lift():
        events.append("conveyor lift")
        return original_conveyor_lift()

    monkeypatch.setattr(pallets, "lift_after_conveyor_drop", conveyor_lift)
    for name, label in (
        ("safeconveyor_drop2conveyor_pick_up", "above pickup"),
        ("conveyor_drop2conveyor_pick_up", "pickup descent"),
        ("pallet2conveyor_pickup", "return above pickup"),
    ):
        original = getattr(movement, name)

        def transfer(action=original, event=label):
            events.append(("transfer", event))
            return action()

        monkeypatch.setattr(pallets, name, transfer)
    return movement, pallets, robot, events


@pytest.mark.parametrize(
    ("recipe_name", "slots", "pallet_matrix"),
    [
        ("pallet_A", tuple(range(1, 10)), [[1, 1, 1], [1, 1, 1], [1, 1, 1]]),
        ("pallet_B", (1, 2, 3) * 3, [[3, 3, 3], [0, 0, 0], [0, 0, 0]]),
    ],
)
def test_recipes_empty_each_batch_before_loading_more(
    recipe_env, monkeypatch, capsys, recipe_name, slots, pallet_matrix
):
    _, pallets, robot, events = recipe_env
    feed = Mock(wraps=pallets.feed_conveyor)
    monkeypatch.setattr(pallets, "feed_conveyor", feed)
    getattr(pallets, recipe_name)()
    assert [call.args[0] for call in feed.call_args_list] == [0, 4, 3, 2, 1, 0, 4, 3, 2]
    assert [call.args[1] for call in feed.call_args_list] == list(range(9))
    assert "Cubes remaining on conveyor Y: 1." in capsys.readouterr().out
    expected = []
    pitch = 0.10
    for colors, batch_slots in (
        (("yellow", "red", "blue", "yellow", "red"), slots[:5]),
        (("blue", "yellow", "red", "blue", "yellow"), slots[5:]),
    ):
        for index, color in enumerate(colors):
            expected.extend(
                [
                    ("move", "safe_above_tower"),
                    "open",
                    ("move", f"{color}_stack"),
                    "close",
                    ("move", "safe_above_tower"),
                    ("move", "conveyor_Y_drop_off"),
                    "release",
                    "conveyor lift",
                ]
            )
            if index < 4:
                expected.extend([("belt move", pitch), ("belt settled", pitch)])
        expected.append(("transfer", "above pickup"))
        for index, slot in enumerate(batch_slots):
            if index > 0:
                expected.extend(
                    [
                        ("belt move", pitch),
                        ("belt settled", pitch),
                        ("transfer", "return above pickup"),
                        ("move", "safe_above_pallet"),
                    ]
                )
            expected.extend(
                [
                    ("transfer", "pickup descent"),
                    "close",
                    ("move", "conveyor_Y_pick_up"),
                    ("move", "safe_above_conveyor_pick_up"),
                    ("move", "safe_above_pallet"),
                    ("move", f"p{slot}"),
                    "release",
                    "lift",
                ]
            )
    assert events == expected
    assert pallets.state.pallet_matrix == pallet_matrix
    assert (
        pallets.state.yellow_stack,
        pallets.state.red_stack,
        pallets.state.blue_stack,
    ) == (1, 2, 2)
    assert {call.args[1:] for call in robot.control.moveL.call_args_list} == {
        (0.25, 0.5)
    }


def test_pallet_a_keeps_the_optional_positive_alignment_move(recipe_env, monkeypatch):
    _, pallets, _, events = recipe_env
    pickup = pallets.POSITIONS["conveyor_Y_pick_up"]
    monkeypatch.setitem(pickup, "y", 0.140)
    pallets.pallet_A()
    transfer_indices = [
        index
        for index, event in enumerate(events)
        if event == ("transfer", "above pickup")
    ]
    assert len(transfer_indices) == 2
    for index in transfer_indices:
        assert events[index - 2][0] == "belt move"
        assert events[index - 1][0] == "belt settled"
        assert events[index - 2][1] == pytest.approx(0.05)


def test_interrupted_belt_move_prevents_remaining_loads_and_pickup(
    recipe_env, monkeypatch
):
    _, pallets, _, events = recipe_env
    monkeypatch.setattr(
        pallets.CONVEYOR_Y,
        "move_distance",
        lambda distance: SimpleNamespace(result=lambda: False),
    )
    with pytest.raises(RuntimeError, match="Conveyor move interrupted"):
        pallets.pallet_A()
    assert events.count("conveyor lift") == 1
    assert ("transfer", "pickup descent") not in events


def test_movement_helpers_do_not_actuate_gripper(recipe_env):
    movement, _, robot, events = recipe_env
    for name in (
        "stack2pallet",
        "pallet2stack",
        "stack2conveyor_drop",
        "conveyor_pick_up2pallet",
        "conveyor_drop2conveyor_pick_up",
        "safeconveyor_drop2conveyor_pick_up",
    ):
        getattr(movement, name)()
    assert robot.control.moveL.call_count > 0
    assert all(isinstance(event, tuple) and event[0] == "move" for event in events)


def test_failed_approach_does_not_close_or_release(recipe_env):
    _, pallets, robot, events = recipe_env
    robot.control.moveL.side_effect = RuntimeError("move failed")
    with pytest.raises(RuntimeError, match="move failed"):
        pallets.pallet_A()
    assert "close" not in events
    assert "release" not in events


def test_rejected_pallet_move_does_not_release_or_record_cube(recipe_env):
    _, pallets, robot, events = recipe_env
    slot = pallets.POSITIONS["p1"]
    robot.control.moveL.side_effect = lambda pose, *_: (
        pose[:2] != [slot["x"], slot["y"]]
    )
    with pytest.raises(RuntimeError, match="Move to p1 failed"):
        pallets.pallet_A()
    assert events[-1] == ("move", "p1")
    assert pallets.state.pallet_matrix == [[0, 0, 0], [0, 0, 0], [0, 0, 0]]


def test_pallet_b_lifts_after_every_release(recipe_env):
    _, pallets, _, events = recipe_env
    pallets.pallet_B()
    releases = [i for i, event in enumerate(events) if event == "release"]
    assert len(releases) == 19
    assert all(events[i + 1] in {"lift", "conveyor lift"} for i in releases)
    assert events[-1] == "lift"


def test_drop_lift_preserves_xy_orientation_and_measured_pose(recipe_env):
    movement, _, robot, _ = recipe_env
    pose = [0.565, -0.19, 0.2223, 0.135, -3.14, 0.0]
    robot.receive.getActualTCPPose.return_value = pose
    movement.lift_after_drop()
    target, speed, acceleration = robot.control.moveL.call_args.args
    assert target == pytest.approx([0.565, -0.19, 0.2523, 0.135, -3.14, 0.0])
    assert pose[2] == 0.2223
    assert speed == 0.25
    assert acceleration == 0.5


@pytest.mark.parametrize("distance", [0, -0.03, float("nan"), float("inf")])
def test_invalid_lift_distance_does_not_move(recipe_env, distance):
    movement, _, robot, _ = recipe_env
    with pytest.raises(ValueError, match="finite and positive"):
        movement.lift_after_drop(distance)
    robot.control.moveL.assert_not_called()


def test_failed_lift_prevents_conveyor_start_and_further_motion(recipe_env):
    _, pallets, robot, events = recipe_env
    robot.control.moveL.side_effect = lambda *_: events[-1] != "conveyor lift"
    with pytest.raises(RuntimeError, match="clearance lift failed"):
        pallets.pallet_A()
    assert events[-1] == "conveyor lift"
    assert ("belt move", 0.10) not in events


def test_invalid_tcp_pose_does_not_move(recipe_env):
    movement, _, robot, _ = recipe_env
    robot.receive.getActualTCPPose.return_value = [0, 0, float("nan"), 0, 0, 0]
    with pytest.raises(RuntimeError, match="invalid actual TCP pose"):
        movement.lift_after_drop()
    robot.control.moveL.assert_not_called()


@pytest.mark.parametrize("recipe_name", ["pallet_A", "pallet_B"])
def test_full_open_only_before_stack_pickups(recipe_env, recipe_name):
    _, pallets, _, events = recipe_env
    getattr(pallets, recipe_name)()
    openings = [i for i, event in enumerate(events) if event == "open"]
    assert len(openings) == 10
    for i in openings:
        assert events[i - 1] == ("move", "safe_above_tower")
        assert events[i + 1][0] == "move"
        assert events[i + 1][1] in {"yellow_stack", "red_stack", "blue_stack"}


def test_drop_and_adjacent_waypoint_orientations_are_consistent(recipe_env):
    movement, _, robot, _ = recipe_env
    names = [f"p{i}" for i in range(1, 10)] + [
        "conveyor_Y_drop_off",
        "safe_above_pallet",
        "safe_above_tower",
        "safe_above_conveyor_drop",
        "yellow_stack",
        "red_stack",
        "blue_stack",
    ]
    for name in names:
        levels = [[0, 0, 0] for _ in range(3)] if name in movement.PALLET_MAP else 0
        movement.movement_main(name, levels)
        pose = robot.control.moveL.call_args.args[0]
        expected = (
            [1.15, -2.90, 0.0] if name == "conveyor_Y_drop_off" else [0.0, -3.14, 0.0]
        )
        assert pose[3:] == pytest.approx(expected), name


def test_conveyor_pickup_orientation_is_preserved(recipe_env):
    movement, _, _, _ = recipe_env
    for name in ("conveyor_Y_pick_up", "safe_above_conveyor_pick_up"):
        pos = movement.POSITIONS[name]
        assert [pos["rx"], pos["ry"], pos.get("rz", 0.0)] == [1.15, -2.90, 0.0]


def test_conveyor_transfer_lifts_then_moves_directly_without_rotation(recipe_env):
    movement, _, robot, _ = recipe_env
    # Simulate actual TCP following each accepted blocking move.
    initial = [0.810, -0.310, 0.258, 1.15, -2.90, 0.0]
    actual = initial.copy()
    targets = []
    robot.receive.getActualTCPPose.side_effect = lambda: actual.copy()

    def move(pose, speed, acceleration):
        targets.append(pose.copy())
        actual[:] = pose
        return True

    robot.control.moveL.side_effect = move
    movement.lift_after_conveyor_drop()
    movement.safeconveyor_drop2conveyor_pick_up()
    movement.conveyor_drop2conveyor_pick_up()
    assert len(targets) == 3
    # 67 mm lift clears both endpoints, whose drop/pick Z differ by 7 mm.
    assert targets[0] == pytest.approx([0.810, -0.310, 0.325, *initial[3:]])
    assert targets[0][2] - initial[2] >= 0.06
    assert targets[1] == pytest.approx([0.807, 0.061, 0.325, *initial[3:]])
    assert targets[2] == pytest.approx([0.807, 0.061, 0.265, *initial[3:]])
    assert all(pose[3:] == initial[3:] for pose in targets)


def test_failed_conveyor_transfer_does_not_descend_or_grip(recipe_env):
    movement, _, robot, events = recipe_env
    robot.control.moveL.return_value = False
    with pytest.raises(RuntimeError, match="Conveyor transfer failed"):
        movement.safeconveyor_drop2conveyor_pick_up()
    robot.control.moveL.assert_called_once()
    assert "close" not in events


def test_return_from_pallet_approaches_six_cm_above_pickup(recipe_env):
    movement, _, robot, _ = recipe_env
    movement.pallet2conveyor_pickup()
    target = robot.control.moveL.call_args.args[0]
    assert target == pytest.approx([0.807, 0.061, 0.325, 1.15, -2.90, 0])
