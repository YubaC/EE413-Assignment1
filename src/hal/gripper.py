"""
Gripper HAL module.

This file is part of the HAL (Hardware Abstraction Layer) module for
controlling the gripper on the robot. It provides a simple interface
to open and close the gripper using URP programs on the robot dashboard.

Classes:
    Gripper: A gripper controller class.

The robot instance is injected into the gripper so it can use the existing
dashboard connection.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .robot import _Robot


GRIPPER_ACTUATION_TIME = 0.4  # seconds
GRIPPER_PROGRAM_TIMEOUT = 15.0  # seconds
RTDE_RESTORE_TIMEOUT = 5.0  # seconds
CHECK_STEP_TIME = 0.01  # seconds


class Gripper:
    """
    A gripper controller class.

    The Gripper class provides methods to open and close the gripper using
    URP programs on the robot dashboard. It requires an existing robot
    connection to function properly.

    Raises:
        RuntimeError: If the robot is not connected or if the gripper program fails to run.
        TimeoutError: If the gripper program does not finish within the expected time.
    """

    def __init__(self, robot: _Robot):
        """Create a gripper controller using an existing robot connection."""
        self._robot = robot

    def _run(self, program_name: str) -> None:
        """
        Run a gripper program on the robot.

        Args:
            program_name (str): The name of the URP program to run (e.g., "OpenRG2.urp" or "CloseRG2.urp").

        Raises:
            RuntimeError: If the robot is not connected or if the program fails to run.
            TimeoutError: If the program does not finish within the expected time.
        """

        if not self._robot.connected:
            raise RuntimeError("Robot is not connected. Cannot run gripper program.")

        # ? The Dashboard gripper program and the RTDE control script share the
        # ? same program execution environment of the robot. There is
        # ? competition for execution resources between the two, necessitating
        # ? mutually exclusive execution and explicit handover of control.

        # The caller must finish all arm motion before switching programs.
        self._robot.control.stopScript()
        self._wait_until_stopped()

        # Start the gripper program and wait for it to finish.
        # If it fails, try to restore control.
        try:
            self._robot.dashboard.loadURP(program_name)
            self._wait_until_stopped()
            self._robot.dashboard.play()

        except Exception as exc:
            exc.add_note(f"Failed to load/start gripper program {program_name!r}.")
            exc.add_note(self._failure_details())
            try:
                if self._execution_status()[1]:
                    self._restore_control()
                else:
                    exc.add_note(
                        "RTDE recovery skipped: controller is not fully stopped."
                    )
            except Exception as recovery_error:  # noqa: BLE001 - retain original failure
                exc.add_note(f"RTDE recovery also failed: {recovery_error}")
            # Never retry play: the failed command may already have had effects.
            raise

        # Wait for the gripper actuation time to allow the gripper to complete
        # its motion. If the program is still running after this time, the _wait_until_stopped()
        # method will handle the timeout and raise an exception.

        # TODO: Remove this sleep and rely solely on _wait_until_stopped() for timing,
        # TODO: but currently the gripper program does not report its state correctly.
        time.sleep(GRIPPER_ACTUATION_TIME)

        self._wait_until_stopped()
        self._restore_control()

    def _wait_until_stopped(self) -> None:
        """
        Waits until the current program is stopped.

        Raises:
            RuntimeError: If the program state is unexpected.
            TimeoutError: If the program does not stop within the expected time.
        """

        deadline = time.monotonic() + GRIPPER_PROGRAM_TIMEOUT

        while True:
            state, stopped = self._execution_status()
            if stopped:
                return
            if state.split(maxsplit=1)[:1] not in (["STOPPED"], ["PLAYING"]):
                raise RuntimeError(f"Unexpected gripper program state: {state}")
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    "Controller execution did not stop; RTDE not restored. "
                    + self._failure_details()
                )
            time.sleep(CHECK_STEP_TIME)

    def _execution_status(self) -> tuple[str, bool]:
        """Dashboard program state alone does not track a running RTDE script."""
        dashboard = self._robot.dashboard
        state = dashboard.programState().strip()
        dashboard_running = dashboard.running()
        control_running = self._robot.control.isProgramRunning()
        stopped = (
            state.split(maxsplit=1)[:1] == ["STOPPED"]
            and not dashboard_running
            and not control_running
        )
        return state, stopped

    def _failure_details(self) -> str:
        """Best-effort read-only diagnostics; never mask the original failure."""
        dashboard = self._robot.dashboard
        details = []
        for name in (
            "getLoadedProgram",
            "programState",
            "running",
            "robotmode",
            "safetystatus",
            "isInRemoteControl",
        ):
            try:
                value = getattr(dashboard, name)()
            except Exception as error:  # noqa: BLE001 - diagnostics must not mask failure
                value = f"unavailable ({error})"
            details.append(f"{name}={value}")
        try:
            details.append(
                f"RTDE program running={self._robot.control.isProgramRunning()}"
            )
        except Exception as error:  # noqa: BLE001 - diagnostics must not mask failure
            details.append(f"RTDE program running=unavailable ({error})")
        return "; ".join(details)

    def _restore_control(self) -> None:
        """
        Restore the RTDE control script after the gripper program finishes.

        Raises:
            RuntimeError: If the dashboard program is not stopped or the RTDE
                control script cannot be uploaded.
            TimeoutError: If the RTDE control script does not start within
                the timeout period.
        """

        control = self._robot.control

        state, stopped = self._execution_status()
        if not stopped:
            raise RuntimeError(
                f"Cannot restore RTDE while controller execution is active: {state}"
            )

        if not control.reuploadScript():
            raise RuntimeError("Failed to upload RTDE control script.")

        deadline = time.monotonic() + RTDE_RESTORE_TIMEOUT

        while not control.isProgramRunning():
            if time.monotonic() >= deadline:
                raise TimeoutError("RTDE control script did not start.")

            time.sleep(CHECK_STEP_TIME)

    def open(self) -> None:
        """
        Open the gripper.
        """

        # return
        self._run("OpenRG2.urp")

    def release(self) -> None:
        """Open partially to release a cube without fully spreading the fingers."""

        # return
        self._run("OpenRG2_45.urp")

    def close(self) -> None:
        """
        Close the gripper.
        """

        # return
        self._run("CloseRG2_39.urp")
