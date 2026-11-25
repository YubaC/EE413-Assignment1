import time
from pathlib import Path

import cv2
import mediapipe as mp
from mediapipe.tasks import python
from mediapipe.tasks.python import vision

from visionTesting.camera import select_camera

reader = cv2.QRCodeDetector()
latest_result = None
latest_result_timestamp = -1


def render_callback(result, output_image: mp.Image, timestamp_ms: int):
    global latest_result, latest_result_timestamp
    latest_result = result
    latest_result_timestamp = timestamp_ms


def readCode(frame):
    try:
        data, _bbox, _ = reader.detectAndDecode(frame)
        if data:
            return data
    except cv2.error:
        # OpenCV error
        pass
    return None


def readGesture(frame, recognizer, *, after_timestamp_ms=0):
    rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)
    frame_timestamp_ms = time.monotonic_ns() // 1_000_000

    recognizer.recognize_async(mp_image, frame_timestamp_ms)

    if (
        latest_result is not None
        and latest_result_timestamp >= after_timestamp_ms
        and latest_result.gestures
    ):
        for hand_index, hand_gestures in enumerate(latest_result.gestures):
            if hand_gestures:
                top_gesture = hand_gestures[0]
                gesture_name = top_gesture.category_name
                score = top_gesture.score

                text = f"Hand {hand_index}: {gesture_name} ({score:.2f})"
                cv2.putText(
                    frame,
                    text,
                    (10, 50 + (hand_index * 40)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    1,
                    (0, 255, 0),
                    2,
                    cv2.LINE_AA,
                )

                if gesture_name == "Thumb_Up":
                    return "Thumbs up"
                if gesture_name == "Thumb_Down":
                    return "Thumbs down"
    return None


def main() -> str | None:
    """Block until a QR is confirmed with Thumbs Up, or return None on q.

    Thumbs Down discards the current QR and keeps scanning with the same camera.
    Remove the rejected QR from view before presenting another one. Camera or
    recognition errors propagate after releasing resources.
    """
    # Portable path anchored to this script's folder (works on any laptop)
    model_path = Path(__file__).resolve().parent / "task" / "gesture_recognizer.task"

    options = vision.GestureRecognizerOptions(
        base_options=python.BaseOptions(model_asset_path=str(model_path)),
        running_mode=vision.RunningMode.LIVE_STREAM,
        result_callback=render_callback,
    )

    cap = select_camera()
    global latest_result, latest_result_timestamp
    latest_result = None
    latest_result_timestamp = -1
    qrCode = None
    waiting_for_clear = False
    confirmation_started = 0

    try:
        print("Initializing gesture recognizer...", flush=True)
        with vision.GestureRecognizer.create_from_options(options) as recognizer:
            print(
                "Detection started. Press q in the camera window to quit.", flush=True
            )
            while cap.isOpened():
                ret, frame = cap.read()
                if not ret:
                    raise RuntimeError("Camera opened but failed to read a frame.")

                # Require removal after rejection so the same visible QR isn't
                # immediately selected again.
                if waiting_for_clear:
                    waiting_for_clear = readCode(frame) is not None
                elif qrCode is None:
                    qrCode = readCode(frame)
                    if qrCode is not None:
                        confirmation_started = time.monotonic_ns() // 1_000_000
                        latest_result = None
                        print("QR Code detected:", qrCode)
                        print("Show Thumbs Up to confirm or Thumbs Down to skip...")

                # once QR code is found scan frames for a gesture
                else:
                    cv2.putText(
                        frame,
                        f"QR: {qrCode} - Show Thumb Up/Down",
                        (10, 30),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.7,
                        (255, 255, 0),
                        2,
                    )
                    gesture = readGesture(
                        frame, recognizer, after_timestamp_ms=confirmation_started
                    )

                    if gesture == "Thumbs up":
                        print("Gesture detected:", gesture)
                        print("Confirmed QR content:", qrCode)
                        return qrCode

                    elif gesture == "Thumbs down":
                        print("Gesture detected:", gesture)
                        print("Remove this QR code, then show the next one...")
                        qrCode = None
                        latest_result = None
                        waiting_for_clear = True

                cv2.imshow("Detection", frame)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break

    finally:
        cap.release()
        cv2.destroyAllWindows()
    return None
