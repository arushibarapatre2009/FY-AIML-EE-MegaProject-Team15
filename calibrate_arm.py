"""
calibrate_arm.py - teach the arm where each spot in the camera image is.

For 9-12 spots spread over the area the arm can reach:
  1. Place an item on the floor and LEFT-CLICK its centre in the video window.
  2. Move the arm with the keys until the open gripper is right around the item.
  3. Press r to record that pair (position in image -> arm angles).
Then press f to fit and save arm_calibration.json, which arm_auto.py uses.

Keys (click the video window first):
    a / d   base left / right          w / s   shoulder up / down
    i / k   elbow up / down            o / c   gripper open / close
    [ / ]   smaller / bigger step      h       home pose
    r       record sample              u       undo last sample
    f       fit and save               q       quit

Do not move the camera or change its zoom/resolution after calibrating.
If the arm moves the wrong way for a key, swap the + and - in KEYS below.
"""

import json
import threading
import time

import cv2
import numpy as np
import serial

# ---------------------------------------------------------------- settings
COM_PORT = "COM5"                 # <-- CHANGE: Arduino USB port (most reliable) or the Bluetooth port
BAUD = 9600

SOURCE = "phone"                  # <-- CHANGE: "phone" or "webcam"
PHONE_IP = "10.222.202.133:8080"    # <-- CHANGE: address shown in the IP Webcam app

# These must match the values in trash_arm.ino
HOME = {"base": 90, "shoulder": 130, "elbow": 90}
GRIP_OPEN = 20
GRIP_CLOSED = 95

OUT_FILE = "arm_calibration.json"
# ------------------------------------------------------------------------

LETTER = {"base": "b", "shoulder": "s", "elbow": "e"}
KEYS = {                          # key -> (joint, direction)
    "a": ("base", -1), "d": ("base", +1),
    "w": ("shoulder", +1), "s": ("shoulder", -1),
    "i": ("elbow", +1), "k": ("elbow", -1),
}


def features(x, y, degree):
    if degree == 1:
        return [1.0, x, y]
    return [1.0, x, y, x * x, x * y, y * y]


class FrameReader:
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
                time.sleep(2)
                continue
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
            time.sleep(1)

    def read(self):
        with self.lock:
            return None if self.frame is None else self.frame.copy()

    def stop(self):
        self.running = False


def fit_and_save(samples):
    n = len(samples)
    if n < 3:
        print("Need at least 3 samples (9-12 is much better).")
        return
    degree = 2 if n >= 6 else 1
    A = np.array([features(s["x"], s["y"], degree) for s in samples])
    cal = {"degree": degree, "coef": {}, "samples": samples}
    errors = {}
    for joint in ("base", "shoulder", "elbow"):
        target = np.array([s[joint] for s in samples], dtype=float)
        coef, *_ = np.linalg.lstsq(A, target, rcond=None)
        cal["coef"][joint] = coef.tolist()
        errors[joint] = float(np.abs(A @ coef - target).mean())

    xs = [s["x"] for s in samples]
    ys = [s["y"] for s in samples]
    m = 0.04
    cal["bounds"] = [max(min(xs) - m, 0.0), max(min(ys) - m, 0.0),
                     min(max(xs) + m, 1.0), min(max(ys) + m, 1.0)]
    cal["limits"] = {j: [max(min(s[j] for s in samples) - 10, 5),
                         min(max(s[j] for s in samples) + 10, 175)]
                     for j in ("base", "shoulder", "elbow")}

    with open(OUT_FILE, "w", encoding="utf-8") as f:
        json.dump(cal, f, indent=2)
    print(f"Saved {OUT_FILE} from {n} samples (model degree {degree}).")
    print("Average error on your samples (degrees): "
          + ", ".join(f"{j} {e:.1f}" for j, e in errors.items()))
    if n < 9:
        print("Warning: fewer than 9 samples. Add more, spread over the whole reachable area.")


def main():
    link = serial.Serial(COM_PORT, BAUD, timeout=0.05)
    time.sleep(2)
    reader = FrameReader()

    angles = dict(HOME)
    state = {"marker": None}
    samples = []
    step = 2

    def send(text):
        link.write((text + "\n").encode())

    def set_angle(joint, value):
        angles[joint] = int(max(5, min(175, value)))
        send(f"{LETTER[joint]}{angles[joint]}")

    def on_mouse(event, x, y, flags, param):
        if event == cv2.EVENT_LBUTTONDOWN:
            state["marker"] = (x, y)

    cv2.namedWindow("Calibrate arm")
    cv2.setMouseCallback("Calibrate arm", on_mouse)
    send("H")
    print(__doc__)

    try:
        while True:
            frame = reader.read()
            if frame is None:
                time.sleep(0.05)
                continue
            h, w = frame.shape[:2]

            for s in samples:
                cv2.circle(frame, (int(s["x"] * w), int(s["y"] * h)), 5, (0, 200, 0), -1)
            if state["marker"]:
                cv2.drawMarker(frame, state["marker"], (0, 0, 255), cv2.MARKER_CROSS, 24, 2)

            text = (f"base {angles['base']}  shoulder {angles['shoulder']}  "
                    f"elbow {angles['elbow']}  step {step}  samples {len(samples)}")
            cv2.putText(frame, text, (10, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
            cv2.imshow("Calibrate arm", frame)

            key = chr(cv2.waitKey(1) & 0xFF)
            while link.in_waiting:
                link.readline()            # discard Arduino replies

            if key == "q":
                break
            elif key in KEYS:
                joint, direction = KEYS[key]
                set_angle(joint, angles[joint] + direction * step)
            elif key == "o":
                send(f"g{GRIP_OPEN}")
            elif key == "c":
                send(f"g{GRIP_CLOSED}")
            elif key == "[":
                step = max(1, step - 1)
            elif key == "]":
                step = min(10, step + 1)
            elif key == "h":
                send("H")
                angles.update(HOME)
            elif key == "r":
                if state["marker"] is None:
                    print("Click the item in the video first.")
                else:
                    mx, my = state["marker"]
                    samples.append({"x": mx / w, "y": my / h, **angles})
                    print(f"Recorded #{len(samples)}: pixel ({mx},{my}) -> {angles}")
                    state["marker"] = None
            elif key == "u" and samples:
                samples.pop()
                print("Removed the last sample.")
            elif key == "f":
                fit_and_save(samples)
    finally:
        reader.stop()
        link.close()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
