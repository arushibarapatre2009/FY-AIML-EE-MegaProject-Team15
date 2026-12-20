"""
Step 1: Teach the model what each trash type looks like.

Setup (once):
    pip install ultralytics roboflow opencv-python

Dataset options
---------------
A) Roboflow Universe (ready-made, thousands of labeled photos):
   1. Search "waste" or "trash" on https://universe.roboflow.com
   2. Pick a dataset -> Download -> format "YOLOv8" -> "show download code"
   3. Paste your API key / workspace / project into DOWNLOAD_FROM_ROBOFLOW below.

B) Your own photos (30-50 per class minimum):
   Label them with Roboflow, CVAT or LabelImg, export in YOLO format, and put the
   folder next to this script with a data.yaml inside it.
"""

from pathlib import Path
import shutil

from ultralytics import YOLO

# ---------------------------------------------------------------- settings
DOWNLOAD_FROM_ROBOFLOW = False          # set True to pull a dataset automatically
ROBOFLOW_API_KEY = "YOUR_API_KEY"
ROBOFLOW_WORKSPACE = "your-workspace"
ROBOFLOW_PROJECT = "your-waste-project"
ROBOFLOW_VERSION = 1

DATA_YAML = "dataset/data.yaml"         # path to the dataset's data.yaml
BASE_MODEL = "yolov8n.pt"               # small + fast; use yolov8s.pt for more accuracy
EPOCHS = 50
IMAGE_SIZE = 640
# ------------------------------------------------------------------------


def download_dataset() -> str:
    from roboflow import Roboflow

    rf = Roboflow(api_key=ROBOFLOW_API_KEY)
    project = rf.workspace(ROBOFLOW_WORKSPACE).project(ROBOFLOW_PROJECT)
    dataset = project.version(ROBOFLOW_VERSION).download("yolov8", location="dataset")
    return str(Path(dataset.location) / "data.yaml")


def main():
    data_yaml = download_dataset() if DOWNLOAD_FROM_ROBOFLOW else DATA_YAML

    model = YOLO(BASE_MODEL)
    model.train(
        data=data_yaml,
        epochs=EPOCHS,
        imgsz=IMAGE_SIZE,
        batch=16,
        project="runs",
        name="trash",
        exist_ok=True,
        # device=0,   # uncomment if you have an NVIDIA GPU
    )

    # Training saves the best weights here; copy them next to the scripts.
    best = Path("runs/trash/weights/best.pt")
    if best.exists():
        shutil.copy(best, "best.pt")
        print("\nDone. Your model is saved as best.pt")
    else:
        print("\nTraining finished, but best.pt was not found. Check the runs/ folder.")


if __name__ == "__main__":
    main()
