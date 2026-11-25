import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


@pytest.fixture
def camera_module(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from visionTesting import camera

    return camera


def test_selects_named_camera_with_returned_index_and_backend(
    monkeypatch, capsys, camera_module
):
    camera = camera_module
    enumerate_cameras = Mock(
        return_value=[
            SimpleNamespace(name="Built-in", index=7, backend=1200),
            SimpleNamespace(name="USB Camera", index=12, backend=1200),
        ]
    )
    monkeypatch.setitem(
        sys.modules,
        "cv2_enumerate_cameras",
        SimpleNamespace(enumerate_cameras=enumerate_cameras),
    )
    monkeypatch.setattr(camera.sys, "platform", "darwin")
    answers = iter(["text", "-1", "2", "1"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    cap = Mock()
    capture = Mock(return_value=cap)
    monkeypatch.setattr(camera.cv2, "VideoCapture", capture)

    assert camera.select_camera() is cap
    enumerate_cameras.assert_called_once_with(camera.cv2.CAP_AVFOUNDATION)
    capture.assert_called_once_with(12, 1200)
    output = capsys.readouterr().out
    assert "[0] Built-in" in output
    assert "[1] USB Camera" in output
    assert output.count("Invalid selection") == 3


def test_no_cameras_does_not_prompt_or_open(monkeypatch, camera_module):
    monkeypatch.setitem(
        sys.modules,
        "cv2_enumerate_cameras",
        SimpleNamespace(enumerate_cameras=lambda backend: []),
    )
    capture = Mock()
    prompt = Mock()
    monkeypatch.setattr(camera_module.cv2, "VideoCapture", capture)
    monkeypatch.setattr("builtins.input", prompt)
    with pytest.raises(RuntimeError, match="No cameras found"):
        camera_module.select_camera()
    capture.assert_not_called()
    prompt.assert_not_called()


def test_failed_open_releases_camera(monkeypatch, camera_module):
    monkeypatch.setitem(
        sys.modules,
        "cv2_enumerate_cameras",
        SimpleNamespace(
            enumerate_cameras=lambda backend: [
                SimpleNamespace(name="USB", index=5, backend=1200)
            ]
        ),
    )
    monkeypatch.setattr("builtins.input", lambda prompt: "0")
    cap = Mock()
    cap.isOpened.return_value = False
    monkeypatch.setattr(camera_module.cv2, "VideoCapture", Mock(return_value=cap))
    with pytest.raises(RuntimeError, match="Failed to open camera: USB"):
        camera_module.select_camera()
    cap.release.assert_called_once()
