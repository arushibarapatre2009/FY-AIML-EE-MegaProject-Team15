"""
Live trash detector - all tuning in one script.

Keys (click the video window first):
    +  or  =   raise confidence threshold by 0.05
    -          lower confidence threshold by 0.05
    i          switch image size between 800 and 640 (speed vs accuracy)
    s          save the current frame to the my_photos folder (for later training)
    q          quit (prints your final threshold and average FPS)

Only change the lines marked  <-- CHANGE.
"""

import threading
import time
from pathlib import Path

import cv2
from ultralytics import YOLO

# ---------------------------------------------------------------- settings
SOURCE = "phone"                 # <-- CHANGE: "webcam" or "phone"
PHONE_IP = "10.222.202.133:8080"    # <-- CHANGE: address from the phone app (if SOURCE = "phone")

MODEL_PATH = "best.pt"            # the model to use (copy your newest weights to best.pt)
IMAGE_SIZE = 800                  # match the training size (try 640 if it is too slow)
CONFIDENCE_THRESHOLD = 0.40       # starting value, change it live with + and -
SAVE_DIR = "my_photos"
# ------------------------------------------------------------------------

PALETTE = [
    (0, 200, 0), (255, 120, 0), (0, 140, 255), (200, 0, 200),
    (0, 220, 220), (60, 60, 255), (160, 160, 0), (255, 0, 100),
]


class FrameReader:
    """Reads video in the background, keeps only the newest frame, reconnects if the phone drops."""

    def __init__(self):
        self.frame = None
        self.lock = threading.Lock()
        self.running = True
        threading.Thread(target=self._loop, daemon=True).start()

    def _open(self):
        if SOURCE == "phone":
            return cv2.VideoCapture(f"http://{PHONE_IP}/video", cv2.CAP_FFMPEG)
        return cv2.VideoCapture(0)

    def _loop(self):
        while self.running:
            cap = self._open()
            if not cap.isOpened():
                print("Cannot open the video source, retrying in 2 seconds...")
                time.sleep(2)
                continue
            print("Video connected.")
            fails = 0
            while self.running:
                ok, frame = cap.read()
                if not ok:
                    fails += 1
                    if fails > 10:
                        break
                    time.sleep(0.05)
                    continue
                fails = 0
                with self.lock:
                    self.frame = frame
            cap.release()
            print("Video dropped, reconnecting...")
            time.sleep(1)

    def read(self):
        with self.lock:
            return None if self.frame is None else self.frame.copy()

    def stop(self):
        self.running = False


def draw_detections(frame, result, names):
    count = 0
    for box in result.boxes:
        conf = float(box.conf[0])
        cls = int(box.cls[0])
        label = f"{names[cls]} {conf * 100:.0f}%"
        color = PALETTE[cls % len(PALETTE)]
        x1, y1, x2, y2 = map(int, box.xyxy[0])
        cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)
        (tw, th), base = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2)
        top = max(y1 - th - base - 6, 0)
        cv2.rectangle(frame, (x1, top), (x1 + tw + 8, top + th + base + 6), color, -1)
        cv2.putText(frame, label, (x1 + 4, top + th + 2),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
        count += 1
    return count


def main():
    threshold = CONFIDENCE_THRESHOLD
    imgsz = IMAGE_SIZE
    model = YOLO(MODEL_PATH)
    print("Classes:", list(model.names.values()))
    print("Keys: + / - confidence | i image size | s save frame | q quit")

    Path(SAVE_DIR).mkdir(exist_ok=True)
    reader = FrameReader()
    saved = 0
    fps_avg = 0.0
    frames_seen = 0
    prev = time.time()

    try:
        while True:
            frame = reader.read()
            if frame is None:
                time.sleep(0.05)
                continue
            raw = frame.copy()          # clean copy for saving

            result = model.predict(
                frame, imgsz=imgsz, conf=threshold,
                iou=0.5, agnostic_nms=True, device=0, verbose=False,
            )[0]
            found = draw_detections(frame, result, model.names)

            now = time.time()
            fps = 1.0 / max(now - prev, 1e-6)
            prev = now
            fps_avg = fps if frames_seen == 0 else 0.9 * fps_avg + 0.1 * fps
            frames_seen += 1

            cv2.putText(frame, f"Items: {found}  Conf: {threshold:.2f}  Size: {imgsz}  FPS: {fps_avg:.1f}",
                        (10, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)

            cv2.imshow("Trash detector", frame)
            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            elif key in (ord("+"), ord("=")):
                threshold = min(threshold + 0.05, 0.95)
            elif key == ord("-"):
                threshold = max(threshold - 0.05, 0.05)
            elif key == ord("i"):
                imgsz = 640 if imgsz == 800 else 800
            elif key == ord("s"):
                cv2.imwrite(f"{SAVE_DIR}/{int(time.time() * 1000)}.jpg", raw)
                saved += 1
                print(f"Saved frame {saved} to {SAVE_DIR}")
    finally:
        reader.stop()
        cv2.destroyAllWindows()
        print(f"\nFinal confidence threshold: {threshold:.2f}")
        print(f"Image size: {imgsz}   Average FPS: {fps_avg:.1f}   Frames saved: {saved}")


if __name__ == "__main__":
    main()
