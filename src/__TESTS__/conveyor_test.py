"""Exercise conveyor timing with fake outputs; never import the robot singleton."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import pytest


@pytest.fixture
def env(monkeypatch):
    package = ModuleType("isolated_conveyor_hal")
    package.__path__ = []
    robot = SimpleNamespace(connected=True, io=Mock())
    robot.io.setStandardDigitalOut.return_value = True
    monkeypatch.setitem(sys.modules, package.__name__, package)
    monkeypatch.setitem(
        sys.modules, package.__name__ + ".robot", SimpleNamespace(ROBOT=robot)
    )
    path = Path(__file__).resolve().parents[1] / "hal" / "conveyor.py"
    spec = importlib.util.spec_from_file_location(package.__name__ + ".conveyor", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.CONVEYOR_X_CALIBRATION_POINTS = [[0.25, 0.01875], [1.0, 0.125], [2.0, 0.225]]
    module.CONVEYOR_Y_CALIBRATION_POINTS = [[0.25, 0.01875], [1.0, 0.125], [2.0, 0.225]]
    timers = []

    class FakeTimer:
        def __init__(self, interval, function, args):
            self.interval = interval
            self.function = function
            self.args = args
            self.daemon = True
            self.cancelled = False
            self.started = False
            timers.append(self)

        def start(self):
            self.started = True

        def cancel(self):
            self.cancelled = True

        def fire(self):
            self.function(*self.args)

    monkeypatch.setattr(module.threading, "Timer", FakeTimer)
    return module, robot, timers


def test_returns_pending_future_and_stops_after_estimated_time(env):
    module, robot, timers = env
    future = module.CONVEYOR_Y.move_distance(0.20)
    assert not future.done()
    assert future.cancel() is False
    assert timers[0].interval == pytest.approx(1.75)
    assert timers[0].started
    assert not timers[0].daemon
    robot.io.setStandardDigitalOut.assert_called_once_with(1, True)
    timers[0].fire()
    assert not future.done()
    assert timers[1].interval == pytest.approx(1.0)
    timers[1].fire()
    assert future.result(timeout=0) is True
    assert robot.io.setStandardDigitalOut.call_args.args == (1, False)


def test_stop_interrupts_move_and_stale_timer_cannot_stop_new_move(env):
    module, robot, timers = env
    first = module.CONVEYOR_Y.move_distance(0.2)
    module.CONVEYOR_Y.stop()
    assert first.result(timeout=0) is False
    assert timers[0].cancelled
    second = module.CONVEYOR_Y.move_distance(0.1)
    calls = robot.io.setStandardDigitalOut.call_count
    timers[0].fire()  # Simulate the cancellation race.
    assert robot.io.setStandardDigitalOut.call_count == calls
    assert not second.done()
    timers[1].fire()
    assert not second.done()
    timers[2].fire()
    assert second.result(timeout=0) is True


def test_overlapping_start_or_move_is_rejected(env):
    module, robot, timers = env
    module.CONVEYOR_X.move_distance(0.1)
    with pytest.raises(RuntimeError, match="already active"):
        module.CONVEYOR_X.move_distance(0.2)
    with pytest.raises(RuntimeError, match="already active"):
        module.CONVEYOR_X.start()
    robot.io.setStandardDigitalOut.assert_called_once_with(0, True)
    assert len(timers) == 1


def test_background_stop_failure_reaches_caller(env):
    module, robot, timers = env
    future = module.CONVEYOR_Y.move_distance(0.2)
    robot.io.setStandardDigitalOut.return_value = False
    timers[0].fire()
    with pytest.raises(RuntimeError, match="Failed to stop"):
        future.result(timeout=0)


def test_manual_stop_failure_reaches_future_too(env):
    module, robot, timers = env
    future = module.CONVEYOR_Y.move_distance(0.2)
    robot.io.setStandardDigitalOut.return_value = False
    with pytest.raises(RuntimeError, match="Failed to stop"):
        module.CONVEYOR_Y.stop()
    with pytest.raises(RuntimeError, match="Failed to stop"):
        future.result(timeout=0)
    assert timers[0].cancelled


@pytest.mark.parametrize("distance", [-0.1, float("nan"), float("inf")])
def test_invalid_distance_never_starts(env, distance):
    module, robot, timers = env
    with pytest.raises(ValueError):
        module.CONVEYOR_Y.move_distance(distance)
    robot.io.setStandardDigitalOut.assert_not_called()
    assert not timers


@pytest.mark.parametrize("conveyor_id", [0, 1])
def test_missing_calibration_never_starts(env, conveyor_id):
    module, robot, timers = env
    setattr(
        module,
        "CONVEYOR_X_CALIBRATION_POINTS"
        if conveyor_id == 0
        else "CONVEYOR_Y_CALIBRATION_POINTS",
        [],
    )
    conveyor = module.CONVEYOR_X if conveyor_id == 0 else module.CONVEYOR_Y
    with pytest.raises(ValueError, match="needs three measured calibration points"):
        conveyor.move_distance(0.1)
    robot.io.setStandardDigitalOut.assert_not_called()
    assert not timers


def test_zero_distance_does_not_write_outputs(env):
    module, robot, timers = env
    module.CONVEYOR_Y_CALIBRATION_POINTS = []
    assert module.CONVEYOR_Y.move_distance(0).result(timeout=0) is True
    robot.io.setStandardDigitalOut.assert_not_called()
    assert not timers


def test_failed_start_does_not_schedule_timer(env):
    module, robot, timers = env
    robot.io.setStandardDigitalOut.return_value = False
    with pytest.raises(RuntimeError, match="Failed to start"):
        module.CONVEYOR_Y.move_distance(0.1)
    assert not timers[0].started


def test_scheduler_failure_stops_started_conveyor(env, monkeypatch):
    module, robot, _ = env
    timer = Mock()
    timer.start.side_effect = RuntimeError("thread failed")
    monkeypatch.setattr(module.threading, "Timer", Mock(return_value=timer))
    with pytest.raises(RuntimeError, match="thread failed"):
        module.CONVEYOR_Y.move_distance(0.1)
    assert robot.io.setStandardDigitalOut.call_args.args == (1, False)
    timer.cancel.assert_called_once()


@pytest.mark.parametrize(
    "a_up,v_max,a_down",
    [
        (0.2, 0.1, 0.1),
        (0.1, 0.2, 0.3),
        (0.2, 0.1, 0.2),
    ],
)
def test_three_measurements_recover_physical_parameters(env, a_up, v_max, a_down):
    module, _, _ = env
    original = module.ConveyorMotionModel(a_up, v_max, a_down, 0.001, 10)
    tau = v_max / a_up
    points = [[t, original.distance_for(t)] for t in (tau / 2, tau * 2, tau * 3)]
    fitted = module.model_from_points(points[::-1])
    assert (fitted.a_up, fitted.v_max, fitted.a_down) == pytest.approx(
        (a_up, v_max, a_down)
    )
    for t in (tau / 2, tau, tau * 2):
        distance = original.distance_for(t)
        on_time, braking_time = fitted.timing_for(distance)
        assert on_time == pytest.approx(t)
        assert braking_time == pytest.approx(min(a_up * t, v_max) / a_down)
        assert fitted.distance_for(on_time) == pytest.approx(distance)


def test_short_move_has_no_cruise_and_shorter_braking(env):
    module, _, timers = env
    future = module.CONVEYOR_Y.move_distance(0.01875)
    assert timers[0].interval == pytest.approx(0.25)
    timers[0].fire()
    assert not future.done()
    assert timers[1].interval == pytest.approx(0.5)
    timers[1].fire()
    assert future.result(timeout=0) is True


@pytest.mark.parametrize(
    "points",
    [
        [],
        [1, 1],
        [[1, 0.1], [2, 0.2]],
        [[0, 0.01], [1, 0.125], [2, 0.225]],
        [[0.25, float("nan")], [1, 0.125], [2, 0.225]],
        [[0.25, 0.01875], [0.25, 0.125], [2, 0.225]],
        [[0.25, 0.01875], [1, 0.125], [2, 0.10]],
        [[0.25, "bad"], [1, 0.125], [2, 0.225]],
        # Three long runs cannot distinguish a_up from a_down.
        [[1, 0.125], [2, 0.225], [3, 0.325]],
        # Three short runs never identify v_max.
        [[0.1, 0.003], [0.2, 0.012], [0.3, 0.027]],
    ],
)
def test_invalid_or_unidentifiable_measurements_never_start(env, points):
    module, robot, timers = env
    module.CONVEYOR_Y_CALIBRATION_POINTS = points
    with pytest.raises(ValueError):
        module.CONVEYOR_Y.move_distance(0.1)
    robot.io.setStandardDigitalOut.assert_not_called()
    assert not timers


@pytest.mark.parametrize("distance", [0.001, 0.5])
def test_extrapolation_outside_measured_range(env, distance):
    module, _, timers = env
    model = module.model_from_points(module.CONVEYOR_Y_CALIBRATION_POINTS)
    future = module.CONVEYOR_Y.move_distance(distance)
    on_time, coast_time = model.timing_for(distance)
    assert model.distance_for(on_time) == pytest.approx(distance)
    assert timers[0].interval == pytest.approx(on_time)
    timers[0].fire()
    assert not future.done()
    assert timers[1].interval == pytest.approx(coast_time)
    timers[1].fire()
    assert future.result(timeout=0) is True


def test_current_measurements_support_twenty_centimetres(env):
    module, _, timers = env
    module.CONVEYOR_Y_CALIBRATION_POINTS = [[0.295, 0.04], [1.482, 0.16], [1.08, 0.12]]
    model = module.model_from_points(module.CONVEYOR_Y_CALIBRATION_POINTS)
    future = module.CONVEYOR_Y.move_distance(0.20)
    on_time, coast_time = model.timing_for(0.20)
    assert on_time == pytest.approx(1.884)
    assert model.distance_for(on_time) == pytest.approx(0.20)
    assert timers[0].interval == pytest.approx(on_time)
    timers[0].fire()
    assert not future.done()
    assert timers[1].interval == pytest.approx(coast_time)
    timers[1].fire()
    assert future.result(timeout=0) is True


def test_no_restart_while_braking(env):
    module, _, timers = env
    future = module.CONVEYOR_Y.move_distance(0.1)
    timers[0].fire()
    assert not future.done()
    with pytest.raises(RuntimeError, match="already active"):
        module.CONVEYOR_Y.move_distance(0.1)
    timers[1].fire()
    assert future.result(timeout=0) is True


def test_cancel_during_braking_and_stale_completion(env):
    module, _, timers = env
    first = module.CONVEYOR_Y.move_distance(0.1)
    timers[0].fire()
    module.CONVEYOR_Y.stop()
    assert first.result(timeout=0) is False
    assert timers[1].cancelled
    second = module.CONVEYOR_Y.move_distance(0.1)
    timers[1].fire()
    assert not second.done()


def test_braking_timer_failure_is_reported_after_output_stopped(env, monkeypatch):
    module, robot, timers = env
    future = module.CONVEYOR_Y.move_distance(0.1)
    timer = Mock()
    timer.start.side_effect = RuntimeError("braking timer failed")
    monkeypatch.setattr(module.threading, "Timer", Mock(return_value=timer))
    timers[0].fire()
    assert robot.io.setStandardDigitalOut.call_args.args == (1, False)
    with pytest.raises(RuntimeError, match="braking timer failed"):
        future.result(timeout=0)
