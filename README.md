# 4-Axis Robotic Arm — USB Serial & Python GUI Control

A stationary 4-DOF robotic arm built with an **Arduino Uno R3** and four **SG90 micro servos**, controlled in real time from a laptop via a custom Python desktop interface (`arm_gui.py`) over USB Serial (`9600` baud).

---

## Features

- **Live Desktop Remote (`arm_gui.py`):** Control all four joints using sliders or keyboard shortcuts without typing raw serial commands.
- **Automatic Joint Remapping:** `arm_gui.py` maps controls cleanly onto `final.ino` in software, so no pin rewiring or firmware edits are required.
- **Smooth Motion & Limits (`final.ino`):** Steps servos smoothly 1° at a time and clamps angles between `10°` and `170°` to protect the gears.
- **Saved Poses:** Calibrate and store **Home**, **Bin**, **Claw Open**, **Claw Closed**, and **8 custom pose slots** locally on the laptop in `arm_gui_settings.json`.
- **Minimalist USB Setup:** Runs directly off laptop USB 5V power—no external battery, buck converter, Bluetooth module, or extra passives required for single-joint operation.

---

## Hardware & Pin Mapping

### Components
- 1× Arduino Uno R3
- 4× SG90 9g Micro Servos
- 1× Solderless Breadboard
- Male-to-Male Jumper Wires
- 1× USB Cable (Laptop 5V Power + Serial Data)

### Wiring

| Joint | Arduino Pin | Servo Signal Wire | Power (`+5V`) | Ground (`GND`) |
| :--- | :---: | :--- | :--- | :--- |
| **Base** | `D3` | Orange | Breadboard `+` Rail | Breadboard `−` Rail |
| **Elbow** | `D5` | Orange | Breadboard `+` Rail | Breadboard `−` Rail |
| **Shoulder** | `D6` | Orange | Breadboard `+` Rail | Breadboard `−` Rail |
| **Claw (Gripper)** | `D9` | Orange | Breadboard `+` Rail | Breadboard `−` Rail |

- Connect **Arduino `5V`** → Breadboard **`+` (Red) Rail**
- Connect **Arduino `GND`** → Breadboard **`−` (Blue) Rail**

---

## Project Structure

```text
├── final.ino               # Arduino firmware (smooth PWM servo driver & serial parser)
├── arm_gui.py              # Python desktop GUI remote (pyserial)
└── arm_gui_settings.json   # Auto-generated local storage for calibrated & saved poses
