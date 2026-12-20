"""
arm_control.py - control panel for the arm, served as a web page.

Run it on the laptop, then open the address it prints in the browser of your phone
(or a tablet / the laptop itself). The phone and laptop must be on the same Wi-Fi.

  MANUAL mode: sliders and buttons move the arm by hand, with a live camera view.
  AUTO mode:   the camera finds waste, the arm grabs it and drops it in the bin.
               Auto needs arm_calibration.json (made by calibrate_arm.py).

Install once:  pip install flask
Run:           python arm_control.py
"""

import json
import socket
import threading
import time
from collections import deque

import cv2
import numpy as np
from flask import Flask, Response, jsonify, request
from ultralytics import YOLO

# ---------------------------------------------------------------- settings
DRY_RUN = True                    # <-- True = test the page without moving the arm
COM_PORT = "COM5"                 # <-- CHANGE: Bluetooth (or USB) COM port of the Arduino
BAUD = 9600
PORT = 5000
ACCESS_PIN = "1234"               # <-- CHANGE: the page asks for this ("" = no PIN)

SOURCE = "phone"                  # <-- CHANGE: "phone" (IP Webcam) or "webcam"
PHONE_IP = "10.222.202.133:8080"    # <-- CHANGE: address shown in the IP Webcam app

MODEL_PATH = "best.pt"
IMAGE_SIZE = 800
START_CONFIDENCE = 0.55
TARGET_CLASSES = ["Plastic", "Metal", "Glass", "Paper"]

CAL_FILE = "arm_calibration.json"
STABLE_FRAMES = 6                 # auto: the item must stay put this many frames before grabbing
STABLE_MOVE = 0.015
SETTLE_SECONDS = 1.0
MAX_TRIES = 2

# Must match trash_arm.ino
HOME = (90, 130, 90)              # base, shoulder, elbow
GRIP_OPEN = 20
GRIP_CLOSED = 95
SAFE_MIN, SAFE_MAX = 10, 170
# ------------------------------------------------------------------------

JOINTS = ("base", "shoulder", "elbow", "gripper")
RANGES = {
    "base": (SAFE_MIN, SAFE_MAX),
    "shoulder": (SAFE_MIN, SAFE_MAX),
    "elbow": (SAFE_MIN, SAFE_MAX),
    "gripper": (max(1, min(GRIP_OPEN, GRIP_CLOSED) - 10), min(179, max(GRIP_OPEN, GRIP_CLOSED) + 10)),
}
DRY_SECONDS = {"G": 6.0, "P": 6.0, "D": 4.0, "H": 2.0, "M": 1.0}
DRY_REPLY = {"G": "DONE", "P": "DONE", "D": "DONE", "H": "HOME", "M": "OK"}


# ------------------------------------------------------------ calibration
def features(x, y, degree):
    if degree == 1:
        return [1.0, x, y]
    return [1.0, x, y, x * x, x * y, y * y]


def load_calibration():
    try:
        with open(CAL_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def in_reach(cal, x, y):
    x1, y1, x2, y2 = cal["bounds"]
    return x1 <= x <= x2 and y1 <= y <= y2


def predict_angles(cal, x, y):
    feats = np.array(features(x, y, cal["degree"]))
    out = []
    for joint in ("base", "shoulder", "elbow"):
        value = float(np.dot(cal["coef"][joint], feats))
        lo, hi = cal["limits"][joint]
        out.append(int(round(max(lo, min(hi, value)))))
    return out


# -------------------------------------------------------------------- arm
class Arm:
    """Serial link to the Arduino, plus the 'arm is busy' bookkeeping."""

    def __init__(self):
        self.lock = threading.Lock()
        self.busy = False
        self.busy_until = 0.0
        self.last_motion = ""
        self.grabs_done = 0
        self.angles = {"base": HOME[0], "shoulder": HOME[1], "elbow": HOME[2], "gripper": GRIP_OPEN}
        self.log = deque(maxlen=40)
        self.ser = None
        if not DRY_RUN:
            import serial
            self.ser = serial.Serial(COM_PORT, BAUD, timeout=0.1)
            time.sleep(2)
            threading.Thread(target=self._reader, daemon=True).start()
            self.ser.write(b"q\n")
        self.say("Test mode: nothing is sent to the arm." if DRY_RUN else f"Connected on {COM_PORT}.")

    def say(self, msg):
        line = time.strftime("%H:%M:%S ") + msg
        self.log.append(line)
        print(line)

    def is_busy(self):
        if self.busy and time.time() > self.busy_until:
            self.busy = False
            self.say("No reply from the arm, continuing.")
        return self.busy

    def send(self, text, kind, timeout):
        with self.lock:
            self.busy = True
            self.busy_until = time.time() + timeout
            self.last_motion = kind
            self.say(f"-> {text}")
            if self.ser:
                self.ser.write((text + "\n").encode())
            else:
                threading.Timer(DRY_SECONDS.get(kind, 2.0), self.handle_line, args=(DRY_REPLY.get(kind, "OK"),)).start()

    def move_to(self, angles):
        self.angles = dict(angles)
        self.send("M{base},{shoulder},{elbow},{gripper}".format(**angles), "M", 20)

    def handle_line(self, line):
        up = line.upper()
        if up.startswith(("DONE", "OK", "HOME", "ERR")):
            if up.startswith("DONE") and self.last_motion == "G":
                self.grabs_done += 1
            if up.startswith(("DONE", "HOME")):
                self.angles = {"base": HOME[0], "shoulder": HOME[1], "elbow": HOME[2], "gripper": GRIP_OPEN}
            if up.startswith("ERR"):
                self.say("The Arduino refused the command (angles out of range?).")
            elif up.startswith(("DONE", "HOME")):
                self.say("Arm: " + line)
            self.busy = False
        elif up.startswith("ANGLES"):
            parts = line.split()[1:]
            if len(parts) == 4:
                try:
                    self.angles = dict(zip(JOINTS, (int(p) for p in parts)))
                except ValueError:
                    pass

    def _reader(self):
        while True:
            try:
                line = self.ser.readline().decode(errors="ignore").strip()
            except Exception:
                time.sleep(0.2)
                continue
            if line:
                self.handle_line(line)


# ----------------------------------------------------------- shared state
class State:
    def __init__(self):
        self.mode = "manual"
        self.armed = False
        self.conf = START_CONFIDENCE
        self.targets = {t.lower() for t in TARGET_CLASSES}
        self.show_det = False
        self.status = "Ready"
        self.detections = []
        self.jpeg = None


S = State()
arm = Arm()
cal = load_calibration()
reader = None


class FrameReader:
    def __init__(self):
        self.frame = None
        self.lock = threading.Lock()
        threading.Thread(target=self._loop, daemon=True).start()

    def _open(self):
        if SOURCE == "phone":
            return cv2.VideoCapture(f"http://{PHONE_IP}/video", cv2.CAP_FFMPEG)
        return cv2.VideoCapture(0)

    def _loop(self):
        while True:
            cap = self._open()
            if not cap.isOpened():
                time.sleep(2)
                continue
            fails = 0
            while True:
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


# ------------------------------------------------------------ vision loop
def vision_loop(model):
    names = model.names
    ref, stable = None, 0
    tries, gave_up = {}, set()
    was_busy = False

    while True:
        frame = reader.read()
        if frame is None:
            S.status = "Waiting for the camera..."
            time.sleep(0.1)
            continue
        h, w = frame.shape[:2]
        busy = arm.is_busy()
        auto = S.mode == "auto"

        if was_busy and not busy and auto:
            time.sleep(SETTLE_SECONDS)
            ref, stable = None, 0
        was_busy = busy

        best = None
        detections = []
        if auto or S.show_det:
            result = model.predict(frame, imgsz=IMAGE_SIZE, conf=S.conf, iou=0.5,
                                   agnostic_nms=True, device=0, verbose=False)[0]
            for box in result.boxes:
                name = names[int(box.cls[0])]
                conf = float(box.conf[0])
                x1, y1, x2, y2 = box.xyxy[0].tolist()
                is_target = name.lower() in S.targets
                cx, cy = (x1 + x2) / 2 / w, (y1 + y2) / 2 / h
                reachable = cal is None or in_reach(cal, cx, cy)
                if not is_target:
                    color = (150, 150, 150)
                elif auto and not reachable:
                    color = (0, 0, 255)
                else:
                    color = (0, 220, 0)
                cv2.rectangle(frame, (int(x1), int(y1)), (int(x2), int(y2)), color, 2)
                label = f"{name} {conf * 100:.0f}%" + (" OUT OF REACH" if is_target and auto and not reachable else "")
                cv2.putText(frame, label, (int(x1), max(int(y1) - 8, 15)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)
                detections.append({"name": name, "conf": round(conf, 2)})
                if is_target and reachable and (best is None or conf > best[0]):
                    best = (conf, cx, cy)
        S.detections = sorted(detections, key=lambda d: -d["conf"])[:6]

        if auto and cal is not None:
            bx1, by1, bx2, by2 = cal["bounds"]
            cv2.rectangle(frame, (int(bx1 * w), int(by1 * h)), (int(bx2 * w), int(by2 * h)), (255, 255, 0), 1)

        # ---- automatic mode logic
        if not auto:
            S.status = "Manual mode"
            ref, stable = None, 0
        elif cal is None:
            S.status = "Auto needs arm_calibration.json (run calibrate_arm.py)"
        elif busy:
            S.status = "Arm moving..."
            ref, stable = None, 0
        elif not S.armed:
            S.status = "Auto is paused. Press Start auto."
            ref, stable = None, 0
        elif best is None:
            S.status = "Searching for waste..."
            ref, stable = None, 0
        else:
            _, cx, cy = best
            if ref is not None and abs(cx - ref[0]) + abs(cy - ref[1]) <= STABLE_MOVE:
                stable += 1
            else:
                ref, stable = (cx, cy), 1
            S.status = f"Item found, waiting for it to stay still {min(stable, STABLE_FRAMES)}/{STABLE_FRAMES}"
            if stable >= STABLE_FRAMES:
                key = (round(cx * 20), round(cy * 20))
                if key in gave_up:
                    stable = 0
                elif tries.get(key, 0) >= MAX_TRIES:
                    arm.say(f"Giving up on an item that is still there after {MAX_TRIES} tries.")
                    gave_up.add(key)
                    stable = 0
                else:
                    tries[key] = tries.get(key, 0) + 1
                    b, s_, e = predict_angles(cal, cx, cy)
                    arm.send(f"G{b},{s_},{e}", "G", 90)
                    ref, stable = None, 0

        small = frame if w <= 640 else cv2.resize(frame, (640, int(h * 640 / w)))
        ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 70])
        if ok:
            S.jpeg = buf.tobytes()
        time.sleep(0.01)


# -------------------------------------------------------------- web server
app = Flask(__name__)


@app.before_request
def check_pin():
    if not ACCESS_PIN or request.path == "/":
        return None
    if request.headers.get("X-Pin") != ACCESS_PIN and request.args.get("pin") != ACCESS_PIN:
        return jsonify(ok=False, error="PIN required"), 401
    return None


def need_manual_idle():
    if S.mode != "manual":
        return "Switch to manual mode first."
    if arm.is_busy():
        return "The arm is still moving."
    return None


@app.get("/")
def index():
    return Response(PAGE, mimetype="text/html")


@app.get("/video")
def video():
    def gen():
        while True:
            jpg = S.jpeg
            if jpg:
                yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpg + b"\r\n"
            time.sleep(0.06)
    return Response(gen(), mimetype="multipart/x-mixed-replace; boundary=frame")


@app.get("/api/state")
def api_state():
    return jsonify(
        mode=S.mode, armed=S.armed, busy=arm.is_busy(), angles=arm.angles, conf=S.conf,
        targets=sorted(S.targets), all_targets=TARGET_CLASSES, show_det=S.show_det,
        status=S.status, detections=S.detections, grabs=arm.grabs_done,
        log=list(arm.log)[-12:], dry_run=DRY_RUN, cal_ok=cal is not None,
        ranges={k: list(v) for k, v in RANGES.items()},
    )


@app.post("/api/mode")
def api_mode():
    mode = (request.get_json(silent=True) or {}).get("mode")
    if mode not in ("manual", "auto"):
        return jsonify(ok=False, error="Unknown mode.")
    if mode == "auto" and cal is None:
        return jsonify(ok=False, error="Auto mode needs arm_calibration.json. Run calibrate_arm.py first.")
    S.mode = mode
    S.armed = False
    arm.say(f"Mode: {mode}")
    return jsonify(ok=True)


@app.post("/api/auto")
def api_auto():
    if S.mode != "auto":
        return jsonify(ok=False, error="Switch to auto mode first.")
    S.armed = bool((request.get_json(silent=True) or {}).get("run"))
    arm.say("Auto started." if S.armed else "Auto paused.")
    return jsonify(ok=True)


@app.post("/api/settings")
def api_settings():
    body = request.get_json(silent=True) or {}
    if "conf" in body:
        try:
            S.conf = max(0.1, min(0.95, float(body["conf"])))
        except (TypeError, ValueError):
            pass
    if "targets" in body:
        allowed = {t.lower() for t in TARGET_CLASSES}
        S.targets = {str(t).lower() for t in body["targets"]} & allowed
    if "show_det" in body:
        S.show_det = bool(body["show_det"])
    return jsonify(ok=True)


@app.post("/api/move")
def api_move():
    err = need_manual_idle()
    if err:
        return jsonify(ok=False, error=err)
    body = request.get_json(silent=True) or {}
    new = dict(arm.angles)
    try:
        for k in JOINTS:
            if k in body:
                lo, hi = RANGES[k]
                new[k] = int(max(lo, min(hi, float(body[k]))))
    except (TypeError, ValueError):
        return jsonify(ok=False, error="Bad angle.")
    arm.move_to(new)
    return jsonify(ok=True)


@app.post("/api/action")
def api_action():
    err = need_manual_idle()
    if err:
        return jsonify(ok=False, error=err)
    name = (request.get_json(silent=True) or {}).get("name")
    a = arm.angles
    if name == "home":
        arm.send("H", "H", 30)
    elif name == "open":
        arm.move_to({**a, "gripper": GRIP_OPEN})
    elif name == "close":
        arm.move_to({**a, "gripper": GRIP_CLOSED})
    elif name == "grab_here":
        arm.send(f"G{a['base']},{a['shoulder']},{a['elbow']}", "G", 90)
    elif name == "drop":
        arm.send("D", "D", 60)
    elif name == "test_pick":
        arm.send("P", "P", 90)
    else:
        return jsonify(ok=False, error="Unknown action.")
    return jsonify(ok=True)


PAGE = r"""<!doctype html>
<html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Arm control</title>
<style>
:root{--bg:#10151c;--card:#1a222d;--fg:#e8edf3;--mut:#8da0b5;--acc:#3b82f6;--ok:#22c55e;--bad:#ef4444;--warn:#f59e0b}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font-family:system-ui,-apple-system,sans-serif;padding:10px;max-width:640px;margin:auto}
h1{font-size:18px;margin:4px 0 8px}
.card{background:var(--card);border-radius:12px;padding:12px;margin-bottom:10px}
.pill{display:inline-block;padding:4px 10px;border-radius:999px;background:#273445;font-size:13px}
.pill.busy{background:var(--warn);color:#000}
.banner{background:var(--warn);color:#000;border-radius:8px;padding:6px 10px;font-size:13px;margin-bottom:8px;display:none}
.modes{display:flex;gap:8px}
button{font:inherit;color:var(--fg);background:#273445;border:0;border-radius:10px;padding:12px 10px;cursor:pointer}
button:disabled{opacity:.4}
.modes button{flex:1;font-weight:600}
button.on{background:var(--acc)}
button.go{background:var(--ok);color:#000;font-weight:700}
button.stop{background:var(--bad);font-weight:700}
img{width:100%;border-radius:10px;background:#000;display:block;min-height:120px}
.row{margin:10px 0}
.lab{font-size:14px;color:var(--mut);margin-bottom:4px}
.lab b{color:var(--fg)}
.ctl-row{display:flex;gap:8px;align-items:center}
.ctl-row input{flex:1;height:34px}
.step{width:54px;padding:10px 0}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:8px}
label{display:flex;align-items:center;gap:6px;font-size:15px;margin:6px 0}
pre{margin:0;font-size:12px;white-space:pre-wrap;color:var(--mut)}
#msg{color:var(--warn);font-size:13px;min-height:18px;margin-top:6px}
</style></head><body>
<h1>Trash arm</h1>
<div id="dry" class="banner">TEST MODE: nothing is sent to the arm.</div>
<div class="card">
  <div class="modes">
    <button id="mManual" onclick="setMode('manual')">Manual</button>
    <button id="mAuto" onclick="setMode('auto')">Auto</button>
  </div>
  <div style="margin-top:10px"><span id="pill" class="pill">...</span></div>
  <div id="msg"></div>
</div>
<div class="card"><img id="video" alt="camera"></div>

<div id="manual" class="card">
  <div id="sliders"></div>
  <div class="grid">
    <button class="act" onclick="act('home')">Home</button>
    <button class="act" onclick="act('drop')">Drop in bin</button>
    <button class="act" onclick="act('open')">Open gripper</button>
    <button class="act" onclick="act('close')">Close gripper</button>
    <button class="act" onclick="act('grab_here')">Grab here</button>
    <button class="act" onclick="act('test_pick')">Test pick</button>
  </div>
  <label><input type="checkbox" id="showdet" onchange="saveSettings()"> Show detections on the video</label>
</div>

<div id="auto" class="card" style="display:none">
  <button id="runBtn" class="go" style="width:100%" onclick="toggleAuto()">Start auto</button>
  <div class="row"><div class="lab">Confidence <b id="confv">0.55</b></div>
    <input type="range" id="conf" min="0.2" max="0.9" step="0.05" value="0.55" style="width:100%"
      oninput="el('confv').textContent=Number(this.value).toFixed(2)" onchange="saveSettings()"></div>
  <div class="lab">Pick up these types</div><div id="targets"></div>
  <div class="lab" style="margin-top:8px">Grabs completed: <b id="grabs">0</b></div>
  <div class="lab">Seen now: <span id="dets">-</span></div>
</div>

<div class="card"><div class="lab">Log</div><pre id="log"></pre></div>

<script>
const J=[["base","Base (turn)"],["shoulder","Shoulder"],["elbow","Elbow"],["gripper","Gripper"]];
let PIN=sessionStorage.getItem("pin");
if(PIN===null){PIN=prompt("PIN (leave empty if none)")||"";sessionStorage.setItem("pin",PIN);}
const el=id=>document.getElementById(id);
el("video").src="/video?pin="+encodeURIComponent(PIN);
let st=null, touched={}, targetsBuilt=false;

async function api(path,body){
  const r=await fetch(path,{method:body?"POST":"GET",headers:{"Content-Type":"application/json","X-Pin":PIN},
    body:body?JSON.stringify(body):undefined});
  if(r.status===401){sessionStorage.removeItem("pin");location.reload();return null;}
  return r.json();
}
function showMsg(t){el("msg").textContent=t||"";if(t)setTimeout(()=>{if(el("msg").textContent===t)el("msg").textContent="";},4000);}
async function call(path,body){const r=await api(path,body);if(r&&!r.ok)showMsg(r.error);refresh();}

function buildSliders(){
  el("sliders").innerHTML=J.map(([k,label])=>`
    <div class="row"><div class="lab">${label}: <b id="v_${k}">-</b>&deg;</div>
    <div class="ctl-row">
      <button class="ctl step" data-k="${k}" data-d="-5">-5</button>
      <input class="ctl" type="range" id="s_${k}" min="10" max="170" value="90">
      <button class="ctl step" data-k="${k}" data-d="5">+5</button>
    </div></div>`).join("");
  J.forEach(([k])=>{
    const s=el("s_"+k);
    s.addEventListener("input",()=>{touched[k]=Date.now()+4000;el("v_"+k).textContent=s.value;});
    s.addEventListener("change",()=>{touched[k]=Date.now()+1500;call("/api/move",{[k]:Number(s.value)});});
  });
  document.querySelectorAll(".step").forEach(b=>b.addEventListener("click",()=>{
    const k=b.dataset.k,v=Number(el("s_"+k).value)+Number(b.dataset.d);
    el("s_"+k).value=v;el("v_"+k).textContent=v;touched[k]=Date.now()+1500;call("/api/move",{[k]:v});
  }));
}
function act(name){call("/api/action",{name});}
function setMode(m){call("/api/mode",{mode:m});}
function toggleAuto(){call("/api/auto",{run:!(st&&st.armed)});}
function saveSettings(){
  const t=[...document.querySelectorAll(".tgt:checked")].map(c=>c.value);
  api("/api/settings",{conf:Number(el("conf").value),targets:t,show_det:el("showdet").checked});
}

async function refresh(){
  const s=await api("/api/state");if(!s)return;st=s;
  el("dry").style.display=s.dry_run?"block":"none";
  el("pill").textContent=s.busy?"Arm moving...":s.status;
  el("pill").className="pill"+(s.busy?" busy":"");
  el("mManual").className=s.mode==="manual"?"on":"";
  el("mAuto").className=s.mode==="auto"?"on":"";
  el("manual").style.display=s.mode==="manual"?"block":"none";
  el("auto").style.display=s.mode==="auto"?"block":"none";
  J.forEach(([k])=>{
    const sl=el("s_"+k),r=s.ranges[k];sl.min=r[0];sl.max=r[1];
    if(!(touched[k]>Date.now())){sl.value=s.angles[k];el("v_"+k).textContent=Math.round(s.angles[k]);}
  });
  document.querySelectorAll("#manual button, #manual input[type=range]").forEach(e=>e.disabled=s.busy);
  if(!targetsBuilt){
    el("targets").innerHTML=s.all_targets.map(t=>`<label><input type="checkbox" class="tgt" value="${t}"
      onchange="saveSettings()"> ${t}</label>`).join("");
    el("conf").value=s.conf;el("confv").textContent=s.conf.toFixed(2);
    el("showdet").checked=s.show_det;targetsBuilt=true;
  }
  document.querySelectorAll(".tgt").forEach(c=>{if(document.activeElement!==c)c.checked=s.targets.includes(c.value.toLowerCase());});
  el("runBtn").textContent=s.armed?"Stop auto":"Start auto";
  el("runBtn").className=s.armed?"stop":"go";
  el("grabs").textContent=s.grabs;
  el("dets").textContent=s.detections.length?s.detections.map(d=>d.name+" "+Math.round(d.conf*100)+"%").join(", "):"-";
  el("log").textContent=s.log.join("\n");
}
buildSliders();setInterval(refresh,500);refresh();
</script></body></html>
"""


def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return "YOUR-LAPTOP-IP"
    finally:
        s.close()


def main():
    global reader
    print("Loading the detection model...")
    model = YOLO(MODEL_PATH)
    reader = FrameReader()
    threading.Thread(target=vision_loop, args=(model,), daemon=True).start()
    print(f"\nOpen this on your phone (same Wi-Fi):  http://{local_ip()}:{PORT}")
    print("PIN:", ACCESS_PIN if ACCESS_PIN else "(none)")
    app.run(host="0.0.0.0", port=PORT, threaded=True)


if __name__ == "__main__":
    main()
