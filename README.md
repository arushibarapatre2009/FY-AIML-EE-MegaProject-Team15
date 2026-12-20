# FY-AIML-EE-MegaProject-Team15
It is a join project by team:



<div align="center">

# 🤖 AI-Powered Autonomous Waste-Sorting Robotic Arm

**Real-time Computer Vision (YOLO) + 4-DOF Stationary Robotic Arm + Web-Based Manual & Auto Control**

![Python](https://img.shields.io/badge/Python-3.10+-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Ultralytics YOLO](https://img.shields.io/badge/YOLO-Ultralytics-00FFFF?style=for-the-badge&logo=yolo&logoColor=black)
![OpenCV](https://img.shields.io/badge/OpenCV-Computer%20Vision-5C3EE8?style=for-the-badge&logo=opencv&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-Web%20Control%20UI-000000?style=for-the-badge&logo=flask&logoColor=white)
![Arduino](https://img.shields.io/badge/Arduino-Uno%20R3-00979D?style=for-the-badge&logo=arduino&logoColor=white)
![Bluetooth](https://img.shields.io/badge/HC--05-Bluetooth%20Serial-0082FC?style=for-the-badge&logo=bluetooth&logoColor=white)

</div>

---

## 📋 Project Overview

This project is an **AI-driven stationary robotic arm** designed to detect, classify, pick up, and sort waste items automatically. Using a smartphone as a wireless IP camera, a laptop runs a custom-trained **YOLO object detection model** to identify waste categories (`Plastic`, `Metal`, `Glass`, `Paper`). 

Once a target item is confirmed inside the arm's reachable workspace, the system translates its 2D camera pixel coordinates into 3D servo angles using a calibrated polynomial model and transmits grab commands over **HC-05 Bluetooth** to an **Arduino Uno R3**, which drives a **4-DOF SG90 robotic arm** to pick up the item and rotate to drop it into the bin.

The system also includes a **mobile-friendly Flask web interface** supporting both **Manual Mode** (live sliders and action buttons) and **Auto Mode** (hands-free continuous sorting).

---

## 🏗️ System Architecture

```mermaid
flowchart LR
    A[📱 Smartphone<br/>IP Webcam] -->|Wi-Fi MJPEG Stream| B[💻 Laptop Backend<br/>OpenCV + YOLO]
    B -->|Live Feed & API| C[🌐 Flask Web UI<br/>Manual / Auto Mode]
    C -->|User Commands| B
    B -->|Pixel → Angle<br/>arm_calibration.json| D[📐 Calibration Engine]
    D -->|HC-05 Bluetooth<br/>9600 Baud Serial| E[🔌 Arduino Uno R3<br/>trash_arm.ino]
    E -->|PWM Signals| F[🦾 4x SG90 Servos<br/>Base, Shoulder, Elbow, Gripper]
    E -->|DONE / OK Reply| B

    style A fill:#1e3a8a,stroke:#3b82f6,color:#ffffff
    style B fill:#065f46,stroke:#10b981,color:#ffffff
    style C fill:#581c87,stroke:#a855f7,color:#ffffff
    style D fill:#78350f,stroke:#f59e0b,color:#ffffff
    style E fill:#164e63,stroke:#06b6d4,color:#ffffff
    style F fill:#7f1d1d,stroke:#ef4444,color:#ffffff

