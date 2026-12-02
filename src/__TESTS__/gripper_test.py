"""Load gripper in isolation: importing hal itself connects to hardware."""

import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


@pytest.fixture
def env(monkeypatch):
    path = Path(__file__).resolve().parents[1] / "hal" / "gripper.py"
    spec = importlib.util.spec_from_file_location("isolated_gripper", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.time, "sleep", Mock())
    robot = SimpleNamespace(connected=True, control=Mock(), dashboard=Mock())
    robot.dashboard.programState.return_value = "STOPPED OpenRG2.urp"
    robot.dashboard.running.return_value = False
    robot.control.isProgramRunning.return_value = False
    return module, robot, module.Gripper(robot)


@pytest.mark.parametrize("active_interface", ["dashboard", "control"])
def test_stopped_program_state_does_not_mean_execution_stopped(env, active_interface):
    module, robot, gripper = env
    query = (
        robot.dashboard.running
        if active_interface == "dashboard"
        else robot.control.isProgramRunning
    )
    query.side_effect = [True, False]
    gripper._wait_until_stopped()
    assert query.call_count == 2
    module.time.sleep.assert_called_once_with(module.CHECK_STEP_TIME)


def test_complete_handover_waits_before_load_and_restores_after_finish(env):
    _, robot, gripper = env
    events = []
    running = iter([True, False, False, False, False, True])

    def is_running():
        result = next(running)
        events.append(("running", result))
        return result

    robot.control.isProgramRunning.side_effect = is_running
    robot.dashboard.loadURP.side_effect = lambda name: events.append(("load", name))
    robot.dashboard.play.side_effect = lambda: events.append(("play",))
    robot.control.reuploadScript.side_effect = lambda: (
        events.append(("restore",)) or True
    )
    gripper.open()
    assert events == [
        ("running", True),
        ("running", False),
        ("load", "OpenRG2.urp"),
        ("running", False),
        ("play",),
        ("running", False),
        ("running", False),
        ("restore",),
        ("running", True),
    ]


def test_active_script_times_out_without_loading_or_playing(env, monkeypatch):
    module, robot, gripper = env
    clock = iter(range(100))
    monkeypatch.setattr(module.time, "monotonic", lambda: next(clock))
    robot.control.isProgramRunning.return_value = True
    with pytest.raises(TimeoutError, match="execution did not stop"):
        gripper.close()
    robot.dashboard.loadURP.assert_not_called()
    robot.dashboard.play.assert_not_called()
    robot.control.reuploadScript.assert_not_called()


def test_failed_play_preserves_error_and_adds_program_and_controller_details(env):
    _, robot, gripper = env
    error = RuntimeError("Failed to execute: play")
    robot.dashboard.play.side_effect = error
    robot.dashboard.safetystatus.return_value = "Safetystatus: PROTECTIVE_STOP"
    robot.control.reuploadScript.side_effect = RuntimeError("recovery failed")
    with pytest.raises(RuntimeError) as caught:
        gripper.close()
    assert caught.value is error
    notes = "\n".join(error.__notes__)
    assert "CloseRG2_39.urp" in notes
    assert "PROTECTIVE_STOP" in notes
    assert "recovery failed" in notes
    robot.dashboard.play.assert_called_once()


def test_failed_play_never_reuploads_over_active_program(env):
    _, robot, gripper = env

    def fail_play():
        robot.control.isProgramRunning.return_value = True
        raise RuntimeError("Failed to execute: play")

    robot.dashboard.play.side_effect = fail_play
    with pytest.raises(RuntimeError, match="Failed to execute: play") as caught:
        gripper.open()
    robot.control.reuploadScript.assert_not_called()
    assert "recovery skipped" in " ".join(caught.value.__notes__)
    robot.dashboard.play.assert_called_once()


def test_restore_refuses_stopped_state_with_active_rtde(env):
    _, robot, gripper = env
    robot.control.isProgramRunning.return_value = True
    with pytest.raises(RuntimeError, match="execution is active"):
        gripper._restore_control()
    robot.control.reuploadScript.assert_not_called()


@pytest.mark.parametrize(
    ("action", "program"),
    [
        ("open", "OpenRG2.urp"),
        ("release", "OpenRG2_45.urp"),
        ("close", "CloseRG2_39.urp"),
    ],
)
def test_explicit_gripper_actions_use_distinct_programs(env, action, program):
    _, _, gripper = env
    gripper._run = Mock()
    getattr(gripper, action)()
    gripper._run.assert_called_once_with(program)
