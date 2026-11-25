"""
This file contains unit tests for the `main.py` module.
"""

import runpy
from pathlib import Path

import pytest


def test_main_requires_robot_host(monkeypatch):
    """
    main() should throw a ValueError if the `ROBOT_HOST` environment variable
    is not set.

    Args:
        monkeypatch (pytest.MonkeyPatch): A pytest fixture that allows to
        modify environment variables.
    """

    monkeypatch.setattr("sys.argv", ["main.py"])
    monkeypatch.delenv("ROBOT_HOST", raising=False)
    main_path = Path(__file__).resolve().parents[1] / "main.py"

    with pytest.raises(
        ValueError, match=r"^ROBOT_HOST environment variable is not set\.$"
    ):
        runpy.run_path(str(main_path), run_name="__main__")


@pytest.fixture
def entry():
    path = Path(__file__).resolve().parents[1] / "main.py"
    return runpy.run_path(str(path))


def test_unknown_then_confirm(monkeypatch, entry):
    import sys
    from types import SimpleNamespace
    from unittest.mock import Mock

    scan = Mock(side_effect=["not-a-recipe", "pallet_A"])
    monkeypatch.setitem(
        sys.modules,
        "visionTesting",
        SimpleNamespace(scanner=SimpleNamespace(main=scan)),
    )
    execute = Mock()
    entry["main"].__globals__["execute_recipe"] = execute
    assert entry["main"](dry_run=True) == "pallet_A"
    assert scan.call_count == 2
    execute.assert_called_once_with("pallet_A", dry_run=True)


def test_cancel_does_not_execute(monkeypatch, entry):
    import sys
    from types import SimpleNamespace
    from unittest.mock import Mock

    monkeypatch.setitem(
        sys.modules,
        "visionTesting",
        SimpleNamespace(scanner=SimpleNamespace(main=lambda: None)),
    )
    execute = Mock()
    entry["main"].__globals__["execute_recipe"] = execute
    assert entry["main"](dry_run=True) is None
    execute.assert_not_called()


def test_recipe_cleanup_after_failure(monkeypatch, entry):
    import sys
    from types import SimpleNamespace
    from unittest.mock import Mock

    robot = Mock()
    conveyor = Mock()
    recipe = Mock(side_effect=RuntimeError("motion failed"))
    monkeypatch.setitem(
        sys.modules, "hal", SimpleNamespace(ROBOT=robot, CONVEYOR_Y=conveyor)
    )
    monkeypatch.setitem(
        sys.modules, "movement.pallets", SimpleNamespace(pallet_A=recipe)
    )
    with pytest.raises(RuntimeError, match="motion failed"):
        entry["execute_recipe"]("pallet_A")
    robot.gripper.open.assert_called_once()
    recipe.assert_called_once()
    conveyor.stop.assert_called_once()
    robot.control.stopScript.assert_called_once()
    robot.disconnect.assert_called_once()


def test_dry_run_never_imports_hardware(monkeypatch, entry):
    import sys

    monkeypatch.setitem(sys.modules, "hal", None)
    entry["execute_recipe"]("pallet_A", dry_run=True)
    with pytest.raises(ValueError, match="Unknown recipe"):
        entry["execute_recipe"]("arbitrary code")
