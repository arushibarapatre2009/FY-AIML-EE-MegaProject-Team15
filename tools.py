"""
tools.py - helpers for improving the trash detector.
Run from the trash_project folder with the venv active.

  python tools.py extract    --video clip.mp4 --out frames --every 0.5
  python tools.py pseudo     --model teacher.pt --images frames --out pseudo_ds --review review_pseudo
  python tools.py mine       --model best.pt --images frames --out review_mistakes --n 300
  python tools.py add        --src pseudo_ds --dst dataset_merged --prefix ps --repeat 1
  python tools.py preprocess --src dataset_merged --dst dataset_pre

Also importable:  from tools import enhance   (the same preprocessing for live use)
"""

import argparse
import shutil
from pathlib import Path

import cv2
import numpy as np

IMG_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


# ----------------------------------------------------------------- helpers
def list_images(folder: Path):
    return sorted(p for p in Path(folder).iterdir() if p.suffix.lower() in IMG_EXTS)


def xyxy_to_xywh(b):
    x1, y1, x2, y2 = b
    return [(x1 + x2) / 2, (y1 + y2) / 2, x2 - x1, y2 - y1]


def yolo_line(cls, xywh):
    return f"{cls} " + " ".join(f"{v:.6f}" for v in xywh)


def iou(a, b):
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(ix2 - ix1, 0) * max(iy2 - iy1, 0)
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


def detect(model, img, imgsz, conf, tta=False):
    """Returns a list of (class_id, confidence, [x1, y1, x2, y2] normalised)."""
    r = model.predict(img, imgsz=imgsz, conf=conf, augment=tta, device=0, verbose=False)[0]
    return [(int(b.cls[0]), float(b.conf[0]), b.xyxyn[0].tolist()) for b in r.boxes]


def enhance(img):
    """Gray-world white balance + CLAHE on the lightness channel.
    If you train with it, you must use it at inference too (and vice versa)."""
    f = img.astype(np.float32)
    means = f.reshape(-1, 3).mean(axis=0)
    f *= means.mean() / np.maximum(means, 1e-6)
    img = np.clip(f, 0, 255).astype(np.uint8)
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    l, a, b = cv2.split(lab)
    l = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(l)
    return cv2.cvtColor(cv2.merge((l, a, b)), cv2.COLOR_LAB2BGR)


# ---------------------------------------------------------------- commands
def cmd_extract(a):
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    cap = cv2.VideoCapture(a.video)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    step = max(int(fps * a.every), 1)
    stem = Path(a.video).stem
    idx = saved = 0
    last = None
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if idx % step == 0:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            small = cv2.resize(gray, (32, 32)).astype(np.float32)
            sharp = cv2.Laplacian(gray, cv2.CV_64F).var()
            duplicate = last is not None and np.abs(small - last).mean() < a.dedupe
            if sharp >= a.min_sharp and not duplicate:
                cv2.imwrite(str(out / f"{stem}_{saved:05d}.jpg"), frame)
                last = small
                saved += 1
        idx += 1
    cap.release()
    print(f"Saved {saved} frames to {out} (blurry and near-duplicate frames skipped).")


def cmd_pseudo(a):
    """Distillation: a strong teacher labels new images. Confident images go to --out,
    images with any uncertain box go to --review for a quick human check."""
    from ultralytics import YOLO

    model = YOLO(a.model)
    out, rev = Path(a.out), Path(a.review)
    for d in (out / "images", out / "labels", rev / "images", rev / "labels"):
        d.mkdir(parents=True, exist_ok=True)
    kept = reviewed = skipped = 0
    for p in list_images(a.images):
        img = cv2.imread(str(p))
        if img is None:
            continue
        boxes = detect(model, img, a.imgsz, a.low, tta=a.tta)
        if not boxes:
            skipped += 1
            continue
        lines = "\n".join(yolo_line(c, xyxy_to_xywh(b)) for c, _, b in boxes)
        if any(conf < a.high for _, conf, _ in boxes):
            dest = rev
            reviewed += 1
        else:
            dest = out
            kept += 1
        shutil.copy(p, dest / "images" / p.name)
        (dest / "labels" / f"{p.stem}.txt").write_text(lines)
    print(f"Confident: {kept} -> {out} | needs review: {reviewed} -> {rev} | no detections: {skipped}")


def disagreement(A, B):
    """How much two prediction sets disagree + how many boxes sit near 50% confidence."""
    score, matched = 0.0, set()
    for ca, fa, ba in A:
        best, bj = 0.0, -1
        for j, (cb, fb, bb) in enumerate(B):
            v = iou(ba, bb)
            if v > best:
                best, bj = v, j
        if best < 0.5 or B[bj][0] != ca:
            score += 1
        else:
            matched.add(bj)
    score += len(B) - len(matched)
    score += 0.5 * sum(1 - abs(2 * f - 1) for _, f, _ in A)
    return score


def cmd_mine(a):
    """Active learning: find the frames the model is least sure about
    (prediction changes when the image is mirrored, or confidence is near 50%)."""
    from ultralytics import YOLO

    model = YOLO(a.model)
    scored = []
    for p in list_images(a.images):
        img = cv2.imread(str(p))
        if img is None:
            continue
        A = detect(model, img, a.imgsz, a.conf)
        B = detect(model, cv2.flip(img, 1), a.imgsz, a.conf)
        B = [(c, f, [1 - b[2], b[1], 1 - b[0], b[3]]) for c, f, b in B]
        scored.append((disagreement(A, B), p, A))
    scored.sort(key=lambda t: t[0], reverse=True)

    out = Path(a.out)
    (out / "images").mkdir(parents=True, exist_ok=True)
    (out / "labels").mkdir(parents=True, exist_ok=True)
    count = 0
    for score, p, A in scored[: a.n]:
        if score <= 0:
            break
        shutil.copy(p, out / "images" / p.name)
        lines = "\n".join(yolo_line(c, xyxy_to_xywh(b)) for c, _, b in A)
        (out / "labels" / f"{p.stem}.txt").write_text(lines)
        count += 1
    print(f"Saved {count} most uncertain frames to {out}. Open them in a labeling tool, "
          f"fix the boxes (pre-labels are already there), then run the 'add' command.")


def cmd_add(a):
    """Add a reviewed folder (images + labels) to a dataset. The last part of the
    sorted list goes to valid so near-identical frames don't leak between splits."""
    src, dst = Path(a.src), Path(a.dst)
    imgs = list_images(src / "images")
    n_val = int(len(imgs) * a.val_frac)
    val_set = set(imgs[len(imgs) - n_val:]) if n_val else set()
    for p in imgs:
        split = "valid" if p in val_set else "train"
        lbl = src / "labels" / f"{p.stem}.txt"
        text = lbl.read_text() if lbl.exists() else ""
        reps = 1 if split == "valid" else a.repeat
        for r in range(reps):
            name = f"{a.prefix}{r}_{p.name}"
            (dst / split / "images").mkdir(parents=True, exist_ok=True)
            (dst / split / "labels").mkdir(parents=True, exist_ok=True)
            shutil.copy(p, dst / split / "images" / name)
            (dst / split / "labels" / f"{Path(name).stem}.txt").write_text(text)
    print(f"Added {len(imgs) - n_val} train images (x{a.repeat}) and {n_val} valid images to {dst}")


def cmd_preprocess(a):
    import yaml

    src, dst = Path(a.src), Path(a.dst)
    for split in ("train", "valid", "test"):
        si = src / split / "images"
        if not si.exists():
            continue
        (dst / split / "images").mkdir(parents=True, exist_ok=True)
        (dst / split / "labels").mkdir(parents=True, exist_ok=True)
        for p in list_images(si):
            img = cv2.imread(str(p))
            if img is not None:
                cv2.imwrite(str(dst / split / "images" / p.name), enhance(img))
        for l in (src / split / "labels").glob("*.txt"):
            shutil.copy(l, dst / split / "labels" / l.name)
    data = yaml.safe_load(open(src / "data.yaml", encoding="utf-8"))
    data["path"] = str(dst.resolve()).replace("\\", "/")
    with open(dst / "data.yaml", "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, sort_keys=False)
    print("Preprocessed dataset written to", dst.resolve())


# --------------------------------------------------------------------- CLI
def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("extract")
    p.add_argument("--video", required=True)
    p.add_argument("--out", default="frames")
    p.add_argument("--every", type=float, default=0.5, help="seconds between frames")
    p.add_argument("--dedupe", type=float, default=4.0, help="higher = drop more similar frames")
    p.add_argument("--min-sharp", dest="min_sharp", type=float, default=60.0)
    p.set_defaults(fn=cmd_extract)

    p = sub.add_parser("pseudo")
    p.add_argument("--model", required=True)
    p.add_argument("--images", required=True)
    p.add_argument("--out", default="pseudo_ds")
    p.add_argument("--review", default="review_pseudo")
    p.add_argument("--imgsz", type=int, default=960)
    p.add_argument("--low", type=float, default=0.25)
    p.add_argument("--high", type=float, default=0.70)
    p.add_argument("--tta", action="store_true")
    p.set_defaults(fn=cmd_pseudo)

    p = sub.add_parser("mine")
    p.add_argument("--model", required=True)
    p.add_argument("--images", required=True)
    p.add_argument("--out", default="review_mistakes")
    p.add_argument("--n", type=int, default=300)
    p.add_argument("--imgsz", type=int, default=640)
    p.add_argument("--conf", type=float, default=0.25)
    p.set_defaults(fn=cmd_mine)

    p = sub.add_parser("add")
    p.add_argument("--src", required=True)
    p.add_argument("--dst", default="dataset_merged")
    p.add_argument("--prefix", default="new")
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--val-frac", dest="val_frac", type=float, default=0.1)
    p.set_defaults(fn=cmd_add)

    p = sub.add_parser("preprocess")
    p.add_argument("--src", default="dataset_merged")
    p.add_argument("--dst", default="dataset_pre")
    p.set_defaults(fn=cmd_preprocess)

    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
