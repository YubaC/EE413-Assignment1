"""Interactive camera selection without opening a device during import."""

import sys

import cv2


def select_camera():
    print("Enumerating cameras...", flush=True)
    from cv2_enumerate_cameras import enumerate_cameras

    backend = cv2.CAP_AVFOUNDATION if sys.platform == "darwin" else cv2.CAP_ANY
    cameras = list(enumerate_cameras(backend))
    if not cameras:
        raise RuntimeError("No cameras found. Check camera connection and permissions.")

    print("Available cameras:", flush=True)
    for i, camera in enumerate(cameras):
        print(f"[{i}] {camera.name}", flush=True)

    while True:
        try:
            choice = int(input("Select a camera: "))
        except ValueError:
            pass
        except EOFError as exc:
            raise RuntimeError(
                "Camera selection requires an interactive terminal."
            ) from exc
        else:
            if 0 <= choice < len(cameras):
                break
        print("Invalid selection. Please try again.", flush=True)

    camera = cameras[choice]
    print(f"Opening camera: {camera.name}...", flush=True)
    cap = cv2.VideoCapture(camera.index, camera.backend)
    if not cap.isOpened():
        cap.release()
        raise RuntimeError(f"Failed to open camera: {camera.name}")
    print("Camera opened successfully.", flush=True)
    return cap
