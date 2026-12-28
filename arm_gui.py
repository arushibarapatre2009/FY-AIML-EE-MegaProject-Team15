"""
arm_gui.py - laptop control panel for the 4-servo arm (no typing of values).

Works with your final.ino exactly as it is: NO pin or sketch changes needed.
Install once:  pip install pyserial
Run:  python arm_gui.py        (close the Arduino IDE Serial Monitor first: only one program can use the port)

Controls
  - Sliders: drag, the arm moves when you let go.   - / + buttons: nudge a joint by the step size.
  - Keyboard (click the window first):   O / C  base - / +      A / D  claw - / +
                                          W / S  shoulder + / -   I / K  elbow + / -
                                          arrow keys: Left / Right = base, Up / Down = shoulder
  - Home / Lift / Bin, Open / Close claw, 8 saved poses (stored on this laptop).
  - "Set ... = current" buttons record your own Home, Bin, claw open and claw closed angles.
There is no stop button because the Arduino finishes each move once started: to stop at once, switch off the servo power.
"""

import json
import os
import re
import time
import tkinter as tk
from collections import deque
from tkinter import ttk, messagebox

import serial
import serial.tools.list_ports

# ---------------------------------------------------------------- settings
BAUD = 9600
SETTINGS_FILE = "arm_gui_settings.json"

# True = your wiring as it is in final.ino: the servo the sketch calls "Base" (D9) is really the CLAW,
# and the servo it calls "Gripper" (D3) is really the BASE. The panel translates for you.
# (Set to False only if you ever re-wire so that the sketch's names match the real joints.)
SWAPPED = True

LIMIT_MIN, LIMIT_MAX = 10, 170          # must match LIMIT_MIN / LIMIT_MAX in the sketch
# ------------------------------------------------------------------------

JOINTS = [("base", "Base (turn)"), ("shoulder", "Shoulder"), ("elbow", "Elbow"), ("claw", "Claw")]
# which of the four numbers in the sketch's M command each joint uses
SLOT = {"base": 3, "shoulder": 1, "elbow": 2, "claw": 0} if SWAPPED else {"base": 0, "shoulder": 1, "elbow": 2, "claw": 3}

KEYS = {"o": ("base", -1), "c": ("base", +1), "a": ("claw", -1), "d": ("claw", +1),
        "w": ("shoulder", +1), "s": ("shoulder", -1), "i": ("elbow", +1), "k": ("elbow", -1),
        "left": ("base", -1), "right": ("base", +1), "up": ("shoulder", +1), "down": ("shoulder", -1)}

DEFAULTS = {
    "home": {"base": 90, "shoulder": 120, "elbow": 90},
    "bin": {"base": 165, "shoulder": 110, "elbow": 90},
    "claw_open": 20, "claw_closed": 95,
    "step": 5, "speed": 20, "port": "", "poses": {},
    "calibrated": {"home": False, "bin": False, "open": False, "closed": False},
}
POS_RE = re.compile(r"Base:(\d+)\s+Shoulder:(\d+)\s+Elbow:(\d+)\s+Gripper:(\d+)")
ACK_PREFIXES = ("POS", "ERR", "Delay=", "Step=")


def clamp(v):
    return max(LIMIT_MIN, min(LIMIT_MAX, int(round(v))))


class App:
    def __init__(self, root):
        self.root = root
        root.title("Arm control panel")
        self.ser = None
        self.buf = ""
        self.busy = False
        self.busy_since = 0.0
        self.queue = deque()
        self.updating = False
        self.dragging = None
        self.got_pos = False
        self.q_sent = False
        self.connect_time = 0.0
        self.current = {j: 90 for j, _ in JOINTS}
        self.target = dict(self.current)
        self.settings = self.load_settings()
        self.scales, self.readouts, self.ctl = {}, {}, []
        self.build_ui()
        self.refresh_ports()
        letters = "bseg"
        self.log("Joint to sketch letter: " + ", ".join(f"{j} = {letters[SLOT[j]]}" for j, _ in JOINTS)
                 + ("  (your wiring: base is g, claw is b)" if SWAPPED else ""))
        self.set_enabled(False)
        root.bind("<KeyPress>", self.on_key)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(30, self.poll)

    # ------------------------------------------------------------ settings
    def load_settings(self):
        data = json.loads(json.dumps(DEFAULTS))
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
            for k, v in saved.items():
                data[k] = v
        except Exception:
            pass
        for k in DEFAULTS["calibrated"]:
            data["calibrated"].setdefault(k, False)
        return data

    def save_settings(self):
        try:
            with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
                json.dump(self.settings, f, indent=2)
        except Exception as e:
            self.log(f"Could not save settings: {e}")

    # ------------------------------------------------------------------ UI
    def build_ui(self):
        pad = {"padx": 8, "pady": 4}
        top = ttk.LabelFrame(self.root, text="Connection")
        top.grid(row=0, column=0, sticky="ew", **pad)
        self.port_var = tk.StringVar()
        self.port_box = ttk.Combobox(top, textvariable=self.port_var, width=34, state="readonly")
        self.port_box.grid(row=0, column=0, padx=6, pady=6)
        ttk.Button(top, text="Refresh", command=self.refresh_ports).grid(row=0, column=1, padx=4)
        self.conn_btn = ttk.Button(top, text="Connect", command=self.toggle_connect)
        self.conn_btn.grid(row=0, column=2, padx=4)
        self.status = tk.Label(top, text="Not connected", fg="#a33", font=("Segoe UI", 11, "bold"))
        self.status.grid(row=0, column=3, padx=12)

        jf = ttk.LabelFrame(self.root, text="Joints")
        jf.grid(row=1, column=0, sticky="ew", **pad)
        for r, (j, label) in enumerate(JOINTS):
            ttk.Label(jf, text=label, width=12, font=("Segoe UI", 11, "bold")).grid(row=r, column=0, padx=6, pady=8)
            b1 = ttk.Button(jf, text="-", width=4, command=lambda j=j: self.jog(j, -1))
            b1.grid(row=r, column=1)
            sc = tk.Scale(jf, from_=LIMIT_MIN, to=LIMIT_MAX, orient="horizontal", length=460, showvalue=0,
                          command=lambda v, j=j: self.on_slide(j, v))
            sc.grid(row=r, column=2, padx=6)
            sc.bind("<ButtonPress-1>", lambda e, j=j: self.set_dragging(j))
            sc.bind("<ButtonRelease-1>", lambda e, j=j: self.commit(j))
            b2 = ttk.Button(jf, text="+", width=4, command=lambda j=j: self.jog(j, +1))
            b2.grid(row=r, column=3)
            ro = ttk.Label(jf, text="90", width=5, font=("Segoe UI", 12, "bold"))
            ro.grid(row=r, column=4, padx=8)
            self.scales[j], self.readouts[j] = sc, ro
            self.ctl += [b1, b2, sc]
        claw_row = len(JOINTS)
        cf = ttk.Frame(jf)
        cf.grid(row=claw_row, column=0, columnspan=5, pady=6)
        for text, cmd in (("Open claw", self.open_claw), ("Close claw", self.close_claw)):
            b = ttk.Button(cf, text=text, command=cmd, width=16)
            b.pack(side="left", padx=8)
            self.ctl.append(b)
        ttk.Label(cf, text="Step (deg):").pack(side="left", padx=(24, 4))
        self.step_var = tk.IntVar(value=int(self.settings["step"]))
        sp = ttk.Spinbox(cf, from_=1, to=30, width=4, textvariable=self.step_var, command=self.on_settings_change)
        sp.pack(side="left")
        ttk.Label(cf, text="Speed (ms per degree, lower = faster):").pack(side="left", padx=(24, 4))
        self.speed_scale = tk.Scale(cf, from_=5, to=60, orient="horizontal", length=140, showvalue=1)
        self.speed_scale.set(int(self.settings["speed"]))
        self.speed_scale.pack(side="left")
        self.speed_scale.bind("<ButtonRelease-1>", lambda e: self.on_speed())
        self.ctl += [sp, self.speed_scale]

        mid = ttk.Frame(self.root)
        mid.grid(row=2, column=0, sticky="ew")
        qf = ttk.LabelFrame(mid, text="Quick moves (the claw stays as it is)")
        qf.grid(row=0, column=0, sticky="n", **pad)
        for text, cmd in (("Home", self.go_home), ("Lift (raise the arm)", self.go_lift), ("Swing to bin", self.go_bin)):
            b = ttk.Button(qf, text=text, command=cmd, width=24)
            b.pack(padx=8, pady=4)
            self.ctl.append(b)
        ttk.Label(qf, text="Tip: press Lift before Swing to bin.", foreground="#555").pack(pady=(2, 8))
        cal = ttk.LabelFrame(mid, text="Calibrate (move the arm there first)")
        cal.grid(row=1, column=0, sticky="n", **pad)
        self.cal_labels = {}
        for row, (text, key) in enumerate((("Set Home = current", "home"), ("Set Bin = current", "bin"),
                                           ("Set claw OPEN = current", "open"), ("Set claw CLOSED = current", "closed"))):
            b = ttk.Button(cal, text=text, width=24, command=lambda k=key: self.calibrate(k))
            b.grid(row=row, column=0, padx=8, pady=3)
            lab = ttk.Label(cal, text="", width=9)
            lab.grid(row=row, column=1, padx=(0, 8))
            self.cal_labels[key] = lab
            self.ctl.append(b)
        self.refresh_cal_labels()

        pf = ttk.LabelFrame(mid, text="Saved poses (kept on this laptop)")
        pf.grid(row=0, column=1, rowspan=2, sticky="n", **pad)
        self.pose_labels = {}
        for n in range(1, 9):
            ttk.Label(pf, text=f"Pose {n}", width=7).grid(row=n - 1, column=0, padx=4, pady=3)
            b1 = ttk.Button(pf, text="Save", width=6, command=lambda n=n: self.save_pose(n))
            b1.grid(row=n - 1, column=1)
            b2 = ttk.Button(pf, text="Go", width=6, command=lambda n=n: self.go_pose(n))
            b2.grid(row=n - 1, column=2, padx=4)
            lab = ttk.Label(pf, text="", width=22, foreground="#555")
            lab.grid(row=n - 1, column=3, padx=4)
            self.pose_labels[n] = lab
            self.ctl += [b1, b2]
        self.refresh_pose_labels()

        lf = ttk.LabelFrame(self.root, text="Log and raw commands")
        lf.grid(row=3, column=0, sticky="ew", **pad)
        self.logbox = tk.Text(lf, height=8, width=100, state="disabled", font=("Consolas", 9))
        self.logbox.grid(row=0, column=0, columnspan=3, padx=6, pady=4)
        self.raw_var = tk.StringVar()
        ent = ttk.Entry(lf, textvariable=self.raw_var, width=40)
        ent.grid(row=1, column=0, padx=6, pady=4, sticky="w")
        ent.bind("<Return>", lambda e: self.send_raw())
        b = ttk.Button(lf, text="Send", command=self.send_raw)
        b.grid(row=1, column=1, sticky="w")
        self.ctl.append(b)
        ttk.Label(lf, text="Keys: O/C base  A/D claw  W/S shoulder  I/K elbow  (arrow keys: base, shoulder)",
                  foreground="#555").grid(row=1, column=2, padx=10)

    def set_enabled(self, on):
        for w in self.ctl:
            try:
                w.configure(state="normal" if on else "disabled")
            except tk.TclError:
                pass

    def set_status(self, text, color):
        self.status.configure(text=text, fg=color)

    def log(self, msg):
        self.logbox.configure(state="normal")
        self.logbox.insert("end", msg + "\n")
        lines = int(self.logbox.index("end-1c").split(".")[0])
        if lines > 300:
            self.logbox.delete("1.0", f"{lines - 300}.0")
        self.logbox.see("end")
        self.logbox.configure(state="disabled")

    # ---------------------------------------------------------- connection
    def refresh_ports(self):
        ports = [f"{p.device} - {p.description}" for p in serial.tools.list_ports.comports()]
        self.port_box["values"] = ports
        want = self.settings.get("port", "")
        for p in ports:
            if p.startswith(want) and want:
                self.port_var.set(p)
                return
        if ports and not self.port_var.get():
            self.port_var.set(ports[0])

    def toggle_connect(self):
        if self.ser:
            self.disconnect()
        else:
            self.connect()

    def connect(self):
        choice = self.port_var.get()
        if not choice:
            messagebox.showinfo("Port", "Pick the Arduino's COM port first (use Refresh).")
            return
        port = choice.split(" ")[0]
        try:
            self.ser = serial.Serial(port, BAUD, timeout=0, write_timeout=2)
        except Exception as e:
            messagebox.showerror("Could not open the port",
                                 f"{e}\n\nClose the Arduino IDE Serial Monitor and any other program using {port}.")
            self.ser = None
            return
        self.settings["port"] = port
        self.save_settings()
        self.buf, self.queue = "", deque()
        self.got_pos = self.q_sent = False
        self.busy, self.busy_since = True, time.time()          # wait while the Arduino restarts
        self.connect_time = time.time()
        self.conn_btn.configure(text="Disconnect")
        self.set_status("Connecting... the arm moves to home", "#b60")
        self.log(f"Connected on {port}")

    def disconnect(self, reason=""):
        if self.ser:
            try:
                self.ser.close()
            except Exception:
                pass
        self.ser = None
        self.queue.clear()
        self.busy = False
        self.conn_btn.configure(text="Connect")
        self.set_enabled(False)
        self.set_status("Not connected" + (f" ({reason})" if reason else ""), "#a33")
        self.log("Disconnected" + (f": {reason}" if reason else ""))

    def on_close(self):
        self.disconnect()
        self.root.destroy()

    # ------------------------------------------------------------ protocol
    def write(self, text):
        self.log("> " + text)
        self.ser.write((text + "\n").encode())

    def enqueue(self, text, coalesce_move=False):
        if coalesce_move:
            self.queue = deque(c for c in self.queue if not c.startswith("M"))
        self.queue.append(text)

    def request_move(self):
        if not self.ser:
            return
        slots = [0, 0, 0, 0]
        for j, _ in JOINTS:
            slots[SLOT[j]] = clamp(self.target[j])
        self.enqueue("M%d,%d,%d,%d" % tuple(slots), coalesce_move=True)

    def poll(self):
        if self.ser:
            try:
                n = self.ser.in_waiting
                if n:
                    self.buf += self.ser.read(n).decode(errors="ignore")
            except Exception as e:
                self.disconnect(str(e))
                self.root.after(30, self.poll)
                return
            while "\n" in self.buf:
                line, self.buf = self.buf.split("\n", 1)
                self.handle_line(line.strip())
            now = time.time()
            if self.busy and now - self.busy_since > (8 if not self.got_pos else 30):
                self.busy = False
                self.log("No reply from the Arduino. Continuing.")
            if not self.got_pos and not self.q_sent and now - self.connect_time > 4.0:
                self.q_sent = True
                self.enqueue("q")
                self.busy = False
            if not self.busy and self.queue:
                self.write(self.queue.popleft())
                self.busy, self.busy_since = True, time.time()
                if self.got_pos:
                    self.set_status("Moving...", "#b60")
        self.root.after(30, self.poll)

    def handle_line(self, line):
        if not line:
            return
        self.log(line)
        m = POS_RE.search(line)
        if m:
            slots = [int(x) for x in m.groups()]
            self.current = {j: slots[SLOT[j]] for j, _ in JOINTS}
            if not self.got_pos:
                self.got_pos = True
                self.target = dict(self.current)
                self.set_enabled(True)
            if not self.queue:
                self.sync_sliders()
                self.set_status("Ready", "#2a7a2a")
        if line.startswith(ACK_PREFIXES):
            self.busy = False
            if line.startswith("ERR"):
                self.set_status("The Arduino refused a command (see the log)", "#a33")

    # -------------------------------------------------------------- sliders
    def sync_sliders(self):
        self.updating = True
        for j, _ in JOINTS:
            if self.dragging != j:
                self.scales[j].set(self.current[j])
                self.readouts[j].configure(text=str(self.current[j]))
                self.target[j] = self.current[j]
        self.updating = False

    def set_slider(self, j, value):
        value = clamp(value)
        self.updating = True
        self.scales[j].set(value)
        self.readouts[j].configure(text=str(value))
        self.updating = False
        self.target[j] = value

    def on_slide(self, j, v):
        if self.updating:
            return
        self.target[j] = clamp(float(v))
        self.readouts[j].configure(text=str(self.target[j]))

    def set_dragging(self, j):
        self.dragging = j

    def commit(self, j):
        self.dragging = None
        self.request_move()

    def step(self):
        try:
            return max(1, min(30, int(self.step_var.get())))
        except (tk.TclError, ValueError):
            return 5

    def jog(self, j, direction):
        self.set_slider(j, self.target[j] + direction * self.step())
        self.request_move()

    def on_key(self, event):
        focus = self.root.focus_get()
        if isinstance(focus, (tk.Entry, ttk.Entry, tk.Spinbox, ttk.Spinbox)) or not self.ser or not self.got_pos:
            return
        key = event.keysym.lower()
        if key in KEYS:
            j, d = KEYS[key]
            self.jog(j, d)

    def on_settings_change(self):
        self.settings["step"] = self.step()
        self.save_settings()

    def on_speed(self):
        v = int(self.speed_scale.get())
        self.settings["speed"] = v
        self.save_settings()
        if self.ser:
            self.enqueue(f"v={v}")

    # ---------------------------------------------------------- quick moves
    def need(self, key, message):
        if self.settings["calibrated"].get(key):
            return True
        messagebox.showinfo("Set this first", message)
        return False

    def refresh_cal_labels(self):
        for key, lab in self.cal_labels.items():
            ok = self.settings["calibrated"].get(key)
            lab.configure(text="set" if ok else "NOT SET", foreground="#2a7a2a" if ok else "#a33")

    def open_claw(self):
        if self.need("open", "Move the claw to its OPEN position with the Claw slider, then click 'Set claw OPEN = current'."):
            self.set_slider("claw", self.settings["claw_open"]); self.request_move()

    def close_claw(self):
        if self.need("closed", "Move the claw to its CLOSED position with the Claw slider, then click 'Set claw CLOSED = current'."):
            self.set_slider("claw", self.settings["claw_closed"]); self.request_move()

    def go_home(self):
        if self.need("home", "Move the arm to the home pose with the sliders, then click 'Set Home = current'."):
            for k, v in self.settings["home"].items():
                self.set_slider(k, v)
            self.request_move()

    def go_lift(self):
        if self.need("home", "Lift uses the home angles of the shoulder and elbow. Set Home first."):
            for k in ("shoulder", "elbow"):
                self.set_slider(k, self.settings["home"][k])
            self.request_move()

    def go_bin(self):
        if self.need("bin", "Move the arm over the bin with the sliders, then click 'Set Bin = current'."):
            for k, v in self.settings["bin"].items():
                self.set_slider(k, v)
            self.request_move()

    def calibrate(self, what):
        if not self.ser or not self.got_pos:
            self.log("Connect first, then move the arm and set the pose.")
            return
        cur = self.current
        if what == "home":
            self.settings["home"] = {k: cur[k] for k in ("base", "shoulder", "elbow")}
        elif what == "bin":
            self.settings["bin"] = {k: cur[k] for k in ("base", "shoulder", "elbow")}
        elif what == "open":
            self.settings["claw_open"] = cur["claw"]
        elif what == "closed":
            self.settings["claw_closed"] = cur["claw"]
        self.settings["calibrated"][what] = True
        self.save_settings()
        self.refresh_cal_labels()
        self.log(f"Saved {what} from the current pose: {cur}")

    # ---------------------------------------------------------------- poses
    def refresh_pose_labels(self):
        for n, lab in self.pose_labels.items():
            p = self.settings["poses"].get(str(n))
            lab.configure(text=("%d / %d / %d / %d" % (p["base"], p["shoulder"], p["elbow"], p["claw"])) if p else "(empty)")

    def save_pose(self, n):
        self.settings["poses"][str(n)] = dict(self.current)
        self.save_settings()
        self.refresh_pose_labels()
        self.log(f"Saved pose {n}")

    def go_pose(self, n):
        p = self.settings["poses"].get(str(n))
        if not p:
            self.log(f"Pose {n} is empty")
            return
        for j, _ in JOINTS:
            self.set_slider(j, p[j])
        self.request_move()

    def send_raw(self):
        text = self.raw_var.get().strip()
        if text and self.ser:
            self.enqueue(text)
            self.raw_var.set("")


def main():
    try:                                    # sharper text on Windows high-DPI screens
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
