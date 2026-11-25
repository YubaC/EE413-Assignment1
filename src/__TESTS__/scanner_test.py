from pathlib import Path
from unittest.mock import MagicMock, Mock

import pytest


@pytest.fixture
def scanner_env(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from visionTesting import scanner

    cap = Mock()
    cap.read.return_value = (True, object())
    select = Mock(return_value=cap)
    monkeypatch.setattr(scanner, "select_camera", select)
    create = MagicMock()
    monkeypatch.setattr(scanner.vision.GestureRecognizer, "create_from_options", create)
    monkeypatch.setattr(scanner.cv2, "imshow", Mock())
    monkeypatch.setattr(scanner.cv2, "putText", Mock())
    monkeypatch.setattr(scanner.cv2, "waitKey", Mock(return_value=-1))
    cleanup = Mock()
    monkeypatch.setattr(scanner.cv2, "destroyAllWindows", cleanup)
    return scanner, cap, select, create, cleanup


def test_blocks_through_rejection_until_next_confirmation(monkeypatch, scanner_env):
    scanner, cap, select, create, cleanup = scanner_env
    # A is rejected, remains visible, is removed, then B is confirmed.
    monkeypatch.setattr(scanner, "readCode", Mock(side_effect=["A", "A", None, "B"]))
    gesture = Mock(side_effect=["Thumbs down", "Thumbs up"])
    monkeypatch.setattr(scanner, "readGesture", gesture)
    assert scanner.main() == "B"
    assert cap.read.call_count == 6
    select.assert_called_once()
    create.assert_called_once()
    cap.release.assert_called_once()
    cleanup.assert_called_once()


def test_quit_returns_none(monkeypatch, scanner_env):
    scanner, cap, _, _, cleanup = scanner_env
    monkeypatch.setattr(scanner, "readCode", Mock(return_value=None))
    monkeypatch.setattr(scanner.cv2, "waitKey", Mock(return_value=ord("q")))
    assert scanner.main() is None
    cap.release.assert_called_once()
    cleanup.assert_called_once()


def test_initialization_failure_releases_camera(scanner_env):
    scanner, cap, _, create, cleanup = scanner_env
    create.side_effect = RuntimeError("model failed")
    with pytest.raises(RuntimeError, match="model failed"):
        scanner.main()
    cap.release.assert_called_once()
    cleanup.assert_called_once()


def test_stale_gesture_cannot_confirm_new_qr(monkeypatch, scanner_env):
    from types import SimpleNamespace

    scanner, _, _, _, _ = scanner_env
    monkeypatch.setattr(scanner.cv2, "cvtColor", Mock(return_value=object()))
    monkeypatch.setattr(scanner.mp, "Image", Mock())
    monkeypatch.setattr(
        scanner,
        "latest_result",
        SimpleNamespace(
            gestures=[[SimpleNamespace(category_name="Thumb_Up", score=1.0)]]
        ),
    )
    monkeypatch.setattr(scanner, "latest_result_timestamp", 10)
    assert scanner.readGesture(object(), Mock(), after_timestamp_ms=11) is None
