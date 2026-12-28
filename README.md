<div align="center">

# 🦾 4-Axis Robotic Arm — USB Serial & Python GUI Control

**A sleek, stationary 4-DOF robotic arm powered by Arduino Uno R3 and controlled in real time from a laptop via a custom Python desktop remote.**

[![Arduino](https://img.shields.io/badge/Arduino-Uno%20R3-00979D?style=for-the-badge&logo=arduino&logoColor=white)](#)
[![Python](https://img.shields.io/badge/Python-3.x-3776AB?style=for-the-badge&logo=python&logoColor=white)](#)
[![PySerial](https://img.shields.io/badge/Serial-9600%20Baud-FF6F00?style=for-the-badge&logo=usb&logoColor=white)](#)
[![Onshape](https://img.shields.io/badge/3D%20CAD-Onshape-1B5FAA?style=for-the-badge&logo=onshape&logoColor=white)](https://cad.onshape.com/documents/0734d59027b28a5a8e905ebd/w/66a2d49faa1c5317089f5321/e/8626927e85b4cda194738903?renderMode=0&uiState=6b3139b1a05dd67d4e7becad)

[📐 View 3D CAD Model](https://cad.onshape.com/documents/0734d59027b28a5a8e905ebd/w/66a2d49faa1c5317089f5321/e/8626927e85b4cda194738903?renderMode=0&uiState=6b3139b1a05dd67d4e7becad) • [⚡ Wiring](#-hardware--pin-mapping) • [🚀 Quick Start](#-quick-start) • [⌨️ Controls](#️-keyboard-controls)

</div>

---

## ✨ Key Features

- 🖥️ **Live Desktop Remote (`arm_gui.py`):** Control all four joints smoothly with sliders and keyboard shortcuts—zero raw serial typing required.
- 🔀 **Smart Software Remapping:** Automatically maps the GUI controls onto `final.ino` in the background, so no pin rewiring or firmware edits are needed.
- 🛡️ **Smooth Stepping & Gear Protection (`final.ino`):** Moves servos 1° at a time and clamps all angles between `10°` and `170°` to prevent gear stripping.
- 💾 **Local Pose Memory:** Calibrate and save **Home**, **Bin**, **Claw Open**, **Claw Closed**, and **8 custom pose slots** right on your laptop (`arm_gui_settings.json`).
- 🔌 **Minimalist USB Setup:** Runs directly off laptop USB 5V power—no external battery, buck converter, Bluetooth module, or extra passives needed for single-joint operation.

---

## 📐 3D CAD Model (Onshape)

Explore the full 3D mechanical assembly, arm linkages, and gripper design directly in your browser:

[![Open in Onshape](https://img.shields.io/badge/Open%203D%20Model%20in%20Onshape-1B5FAA?style=for-the-badge&logo=onshape&logoColor=white)](https://cad.onshape.com/documents/0734d59027b28a5a8e905ebd/w/66a2d49faa1c5317089f5321/e/8626927e85b4cda194738903?renderMode=0&uiState=6b3139b1a05dd67d4e7becad)

---

## ⚡ Hardware & Pin Mapping

### 🧰 Components
| Component | Qty | Role |
| :--- | :---: | :--- |
| **Arduino Uno R3** | 1 | Microcontroller & USB-to-Serial bridge (`final.ino`) |
| **SG90 9g Micro Servos** | 4 | Base, Elbow, Shoulder, and Claw actuators |
| **Solderless Breadboard** | 1 | 5V & GND power distribution |
| **Male-to-Male Jumper Wires** | 1 set | Power & PWM signal routing |
| **USB Cable** | 1 | Laptop 5V power + `9600` baud serial link |

### 🔌 Wiring Table
| Joint | Arduino Pin | Signal Wire | Power (`+5V`) | Ground (`GND`) |
| :--- | :---: | :--- | :--- | :--- |
| 🔄 **Base** | `D3` | 🟠 Orange | 🔴 Breadboard `+` Rail | 🟤 Breadboard `−` Rail |
| 💪 **Elbow** | `D5` | 🟠 Orange | 🔴 Breadboard `+` Rail | 🟤 Breadboard `−` Rail |
| 🏗️ **Shoulder** | `D6` | 🟠 Orange | 🔴 Breadboard `+` Rail | 🟤 Breadboard `−` Rail |
| 🤏 **Claw (Gripper)** | `D9` | 🟠 Orange | 🔴 Breadboard `+` Rail | 🟤 Breadboard `−` Rail |

> [!NOTE]
> Connect **Arduino `5V`** → Breadboard **Red (`+`) Rail** and **Arduino `GND`** → Breadboard **Blue (`−`) Rail**.

---

## 📂 Project Structure

```text
📦 4-axis-robotic-arm
 ┣ 📜 final.ino               # Arduino firmware (smooth PWM servo driver & serial parser)
 ┣ 🐍 arm_gui.py              # Python desktop GUI remote (pyserial)
 ┗ ⚙️ arm_gui_settings.json   # Auto-generated local storage for calibrated & saved poses
```

---

## 🚀 Quick Start

### 1️⃣ Upload Arduino Firmware
1. Open `final.ino` in the **Arduino IDE**.
2. Select **Arduino Uno** and your active COM port, then click **Upload**.
3. **Close the Arduino IDE Serial Monitor** *(only one app can use the COM port at a time)*.

### 2️⃣ Launch the Python Remote
```bash
pip install pyserial
python arm_gui.py
```
1. Pick the Arduino's **COM port** from the dropdown and click **Connect**.
2. *(Connecting resets the Arduino, briefly moving the arm to its default start-up pose.)*

### 3️⃣ First-Time Pose Calibration
1. Position the arm using the sliders in `arm_gui.py`.
2. Click **Set Home = current**, **Set Bin = current**, **Set claw OPEN = current**, and **Set claw CLOSED = current**.
3. Everything saves automatically to `arm_gui_settings.json`.

---

## ⌨️ Keyboard Controls

Click anywhere inside the `arm_gui.py` window to activate keyboard control:

| Joint | Keys |
| :--- | :--- |
| 🔄 **Base** | `O` (down) / `C` (up) &nbsp;or&nbsp; `⬅️` / `➡️` |
| 🤏 **Claw** | `A` (down) / `D` (up) |
| 🏗️ **Shoulder** | `W` (up) / `S` (down) &nbsp;or&nbsp; `⬆️` / `⬇️` |
| 💪 **Elbow** | `I` (up) / `K` (down) |

---

## ⚠️ Usage & Safety Notes

> [!IMPORTANT]
> **USB Power Limit:** Move **one servo at a time** when powered directly from laptop USB 5V to avoid current spikes or Arduino brownouts.

> [!TIP]
> **Pick & Place Sequence:** Always click **Lift** before **Swing to bin** so the arm clears obstacles cleanly.

> [!WARNING]
> **Emergency Stop:** There is no software stop button mid-move—unplug the USB cable to halt the arm immediately.

