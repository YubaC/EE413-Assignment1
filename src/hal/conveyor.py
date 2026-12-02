"""
Conveyor HAL module.

This file is part of the HAL (Hardware Abstraction Layer) module for
controlling the conveyors in the system. It provides a simple interface
to start and stop the conveyors using the robot's digital outputs.

Classes:
    _Conveyor: A conveyor controller class.

The robot instance is injected into the conveyor so it can use the existing
dashboard connection.
"""

import math
import threading
from concurrent.futures import Future
from dataclasses import dataclass

from .robot import ROBOT

# Each row is [motor ON time in seconds, total travel after stopping in metres].
# Supply one short run (below full speed) and two longer runs (at full speed).
# Empty arrays disable distance moves until measured values are entered.
CONVEYOR_X_CALIBRATION_POINTS: list[list[float]] = [
    [0.295, 0.04],
    [1.482, 0.16],
    [1.08, 0.12],
]
CONVEYOR_Y_CALIBRATION_POINTS: list[list[float]] = [
    [0.295, 0.04],
    [1.482, 0.16],
    [1.08, 0.12],
]


@dataclass(frozen=True)
class ConveyorMotionModel:
    """Constant acceleration, capped speed and constant braking from rest."""

    a_up: float
    v_max: float
    a_down: float
    min_distance_m: float
    max_distance_m: float

    def __post_init__(self):
        if not all(
            math.isfinite(v) and v > 0 for v in (self.a_up, self.v_max, self.a_down)
        ):
            raise ValueError("a_up, v_max and a_down must be finite and positive.")
        if not 0 < self.min_distance_m < self.max_distance_m < math.inf:
            raise ValueError("Invalid calibrated distance range.")

    def distance_for(self, on_time_s: float) -> float:
        """Total distance, including coasting after switching OFF."""
        if not math.isfinite(on_time_s) or on_time_s < 0:
            raise ValueError("Motor ON time must be finite and non-negative.")
        acceleration_time = self.v_max / self.a_up
        peak_speed = min(self.a_up * on_time_s, self.v_max)
        if on_time_s < acceleration_time:
            powered_distance = 0.5 * self.a_up * on_time_s**2
        else:
            powered_distance = self.v_max * (on_time_s - 0.5 * acceleration_time)
        return powered_distance + peak_speed**2 / (2 * self.a_down)

    def timing_for(self, distance_m: float) -> tuple[float, float]:
        """Estimate ON/braking durations, including outside measured distances."""
        if not math.isfinite(distance_m) or distance_m < 0:
            raise ValueError("Distance must be finite and non-negative.")
        if distance_m == 0:
            return 0.0, 0.0
        acceleration_time = self.v_max / self.a_up
        transition_distance = self.distance_for(acceleration_time)
        if distance_m < transition_distance:
            # Short move: switch OFF before reaching v_max (no cruise phase).
            on_time = math.sqrt(
                2 * distance_m / (self.a_up * (1 + self.a_up / self.a_down))
            )
            peak_speed = self.a_up * on_time
        else:
            on_time = (
                acceleration_time + (distance_m - transition_distance) / self.v_max
            )
            peak_speed = self.v_max
        coast_time = peak_speed / self.a_down
        if not all(math.isfinite(t) and t > 0 for t in (on_time, coast_time)):
            raise ValueError("Motion model produced invalid durations.")
        return on_time, coast_time


def model_from_points(points) -> ConveyorMotionModel:
    """Identify three physical parameters from one short and two long runs.

    Three long runs alone cannot separate acceleration from deceleration.
    Assumes no startup delay, constant acceleration/braking and rest at start.
    """
    if len(points) != 3 or any(
        not isinstance(row, (list, tuple)) or len(row) != 2 for row in points
    ):
        raise ValueError("Calibration needs three [ON time, total distance] rows.")
    try:
        rows = sorted((float(t), float(d)) for t, d in points)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "Calibration rows must contain numeric time and distance."
        ) from exc
    if not all(math.isfinite(v) and v > 0 for row in rows for v in row):
        raise ValueError("Calibration times and distances must be finite and positive.")
    (t1, d1), (t2, d2), (t3, d3) = rows
    if not (t1 < t2 < t3 and d1 < d2 < d3):
        raise ValueError("Calibration times and distances must strictly increase.")
    v_max = (d3 - d2) / (t3 - t2)
    intercept = d2 - v_max * t2
    q = intercept / v_max**2
    k = d1 / t1**2
    discriminant = 1 + 4 * q * k
    if not math.isfinite(discriminant) or discriminant <= 0:
        raise ValueError(
            "Measurements cannot identify positive acceleration and braking."
        )
    a_up = 2 * k / (1 + math.sqrt(discriminant))
    inverse_a_down = 2 * q + 1 / a_up
    if not math.isfinite(inverse_a_down) or inverse_a_down <= 0:
        raise ValueError("Measurements cannot identify positive braking acceleration.")
    model = ConveyorMotionModel(a_up, v_max, 1 / inverse_a_down, d1, d3)
    acceleration_time = v_max / a_up
    if not (
        t1 < acceleration_time
        and not math.isclose(t1, acceleration_time, rel_tol=1e-8)
        and acceleration_time <= t2
    ):
        raise ValueError(
            "Use one short run below full speed and two runs reaching full speed."
        )
    for t, d in rows:
        if not math.isclose(model.distance_for(t), d, rel_tol=1e-8, abs_tol=1e-10):
            raise ValueError("Measurements do not match the three-phase model.")
    return model


class _Conveyor:
    """
    A conveyor controller class.

    The _Conveyor class provides methods to start and stop a conveyor using
    the robot's digital outputs. Each conveyor is identified by an ID (0 or 1).

    Raises:
        ValueError: If the conveyor ID is not 0 or 1.
        RuntimeError: If the robot is not connected when attempting to start or
            stop the conveyor.
    """

    id: int

    def __init__(self, id: int) -> None:
        if id not in (0, 1):
            raise ValueError(f"Invalid conveyor id: {id}. Must be 0 or 1.")

        self.id = id
        self._lock = threading.RLock()
        self._timer: threading.Timer | None = None
        self._move_future: Future[bool] | None = None

    def _write(self, running: bool) -> None:
        if not ROBOT.connected:
            raise RuntimeError("Robot is not connected. Cannot command conveyor.")
        if not ROBOT.io.setStandardDigitalOut(self.id, running):
            action = "start" if running else "stop"
            raise RuntimeError(f"Failed to {action} conveyor {self.id}.")

    def start(self) -> None:
        """Start manually; reject commands overlapping a distance move."""
        with self._lock:
            self._require_idle()
            self._write(True)

    def stop(self) -> None:
        """Stop now and cancel any pending distance timer.

        An interrupted distance move completes with False; a failed stop is
        reported both here and through the move's Future.
        """
        with self._lock:
            future = self._move_future
            if self._timer is not None:
                self._timer.cancel()
            self._timer = None
            self._move_future = None
            try:
                self._write(False)
            except Exception as exc:
                if future is not None:
                    future.set_exception(exc)
                raise
            if future is not None:
                future.set_result(False)

    def _require_idle(self) -> None:
        if self._move_future is not None:
            raise RuntimeError(
                "Conveyor distance move already active; call stop() first."
            )

    def move_distance(self, distance_m: float) -> Future[bool]:
        """Start an estimated-distance move and return without waiting for travel.

        Duration uses three measured rows in CONVEYOR_X_CALIBRATION_POINTS
        or CONVEYOR_Y_CALIBRATION_POINTS. The initial
        output command is synchronous; a background timer issues the stop.
        Future.result() returns True after the stop plus estimated braking, False after manual
        stop(), or raises on stop failure. Use stop() to interrupt; Future.cancel()
        cannot cancel an already-started move. Overlapping moves are rejected.
        This estimates belt travel, not measured cube position.
        """
        if not math.isfinite(distance_m) or distance_m < 0:
            raise ValueError("Distance must be finite and non-negative (metres).")
        duration = coast_time = 0.0
        if distance_m > 0:
            points = (CONVEYOR_X_CALIBRATION_POINTS, CONVEYOR_Y_CALIBRATION_POINTS)[
                self.id
            ]
            if not points:
                raise ValueError(
                    f"Conveyor {self.id} needs three measured calibration points before moving."
                )
            duration, coast_time = model_from_points(points).timing_for(distance_m)

        with self._lock:
            self._require_idle()
            future: Future[bool] = Future()
            future.set_running_or_notify_cancel()
            if distance_m == 0:
                future.set_result(True)
                return future
            timer = threading.Timer(
                duration, self._finish_move, args=(future, coast_time)
            )
            # Keep Python alive until the stop is issued if the caller exits normally.
            timer.daemon = False
            self._write(True)
            self._move_future = future
            self._timer = timer
            try:
                timer.start()
            except Exception as exc:
                try:
                    self.stop()
                except Exception as stop_error:  # noqa: BLE001 - preserve scheduling error
                    exc.add_note(f"Conveyor cleanup stop also failed: {stop_error}")
                raise
            return future

    def _finish_move(self, future: Future[bool], coast_time: float) -> None:
        with self._lock:
            # A cancelled timer may already be waiting for the lock. It must not
            # stop a later move started after a manual stop.
            if self._move_future is not future:
                return
            try:
                self._write(False)
                # Keep the move active during braking so dependent pickup work
                # does not start as soon as the OFF command is sent.
                timer = threading.Timer(coast_time, self._complete_move, args=(future,))
                timer.daemon = False
                self._timer = timer
                timer.start()
            except Exception as exc:  # noqa: BLE001 - propagate worker error via Future
                self._timer = None
                self._move_future = None
                future.set_exception(exc)

    def _complete_move(self, future: Future[bool]) -> None:
        with self._lock:
            if self._move_future is future:
                self._timer = None
                self._move_future = None
                future.set_result(True)


CONVEYOR_X = _Conveyor(0)  # Conveyor in X direction
CONVEYOR_Y = _Conveyor(1)  # Conveyor in Y direction
