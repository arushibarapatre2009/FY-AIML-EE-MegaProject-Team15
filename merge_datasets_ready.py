"""
Merge several YOLO detection datasets (with different class lists) into ONE dataset
that uses your target class list.

How it works
------------
1. Your target classes are defined in TARGET_CLASSES (same order as your first dataset).
2. For every extra dataset you list its folder and a MAPPING:
       "class name in that dataset" -> "class name in your list"   (or None to drop it)
3. The script rewrites every label file with the new class numbers, copies the images,
   and writes a fresh data.yaml.

Images that contain a class mapped to None are SKIPPED entirely, because that object
would otherwise be an unlabeled item in the picture and confuse training.

Run:  python merge_datasets.py
Then train with:  yolo detect train data=dataset_merged/data.yaml model=best_v1.pt ...
"""

import shutil
from pathlib import Path

import yaml

# ------------------------------------------------------------------ settings
BASE_DATASET = Path("dataset")            # your original, already-working dataset
OUTPUT = Path("dataset_merged")           # will be created (deleted first if it exists)

TARGET_CLASSES = [
    "Paper", "Plastic", "Glass", "Metal", "Organic", "Electronics", "Miscellaneous",
]

# One entry per extra dataset. Fill the mapping using each dataset's own names:
# list (from its data.yaml). Names are matched ignoring upper/lower case.
EXTRA_DATASETS = [
    {
        # dataset2: Trash, cardboard, glass, metal, paper, plastic
        "path": Path("dataset2"),
        "prefix": "ds2",
        "mapping": {
            "Trash": "Miscellaneous",
            "cardboard": "Paper",
            "glass": "Glass",
            "metal": "Metal",
            "paper": "Paper",
            "plastic": "Plastic",
        },
    },
    {
        # dataset3: cardboard, glass, metal, organic waste, paper, plastic
        "path": Path("dataset3"),
        "prefix": "ds3",
        "mapping": {
            "cardboard": "Paper",
            "glass": "Glass",
            "metal": "Metal",
            "organic waste": "Organic",
            "paper": "Paper",
            "plastic": "Plastic",
        },
    },
]
# ---------------------------------------------------------------------------

SPLIT_ALIASES = {"train": ["train"], "valid": ["valid", "val"], "test": ["test"]}
IMG_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def load_names(dataset_dir: Path):
    with open(dataset_dir / "data.yaml", "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    names = data["names"]
    if isinstance(names, dict):                       # {0: 'a', 1: 'b'} form
        names = [names[k] for k in sorted(names)]
    return names


def find_split_dir(dataset_dir: Path, split: str):
    for alias in SPLIT_ALIASES[split]:
        d = dataset_dir / alias
        if (d / "images").exists():
            return d
    return None


def copy_dataset(src: Path, prefix: str, id_map: dict):
    """Copy one dataset into OUTPUT, translating class ids with id_map.
    id_map: {old_id: new_id or None}. Returns (copied, skipped)."""
    copied = skipped = 0
    for split in SPLIT_ALIASES:
        split_dir = find_split_dir(src, split)
        if split_dir is None:
            continue
        out_img = OUTPUT / split / "images"
        out_lbl = OUTPUT / split / "labels"
        out_img.mkdir(parents=True, exist_ok=True)
        out_lbl.mkdir(parents=True, exist_ok=True)

        for img in (split_dir / "images").iterdir():
            if img.suffix.lower() not in IMG_EXTS:
                continue
            lbl = split_dir / "labels" / (img.stem + ".txt")
            new_lines = []
            drop_image = False

            if lbl.exists():
                for line in lbl.read_text().splitlines():
                    parts = line.split()
                    if len(parts) < 5:
                        continue
                    old_id = int(float(parts[0]))
                    new_id = id_map.get(old_id)
                    if new_id is None:
                        drop_image = True
                        break
                    new_lines.append(" ".join([str(new_id)] + parts[1:]))

            if drop_image:
                skipped += 1
                continue

            name = f"{prefix}_{img.name}"
            shutil.copy(img, out_img / name)
            (out_lbl / f"{prefix}_{img.stem}.txt").write_text("\n".join(new_lines))
            copied += 1
    return copied, skipped


def main():
    if OUTPUT.exists():
        shutil.rmtree(OUTPUT)

    # 1) copy the base dataset unchanged (same class order as TARGET_CLASSES)
    base_names = load_names(BASE_DATASET)
    if [n.lower() for n in base_names] != [n.lower() for n in TARGET_CLASSES]:
        raise SystemExit(f"Base dataset classes {base_names} differ from TARGET_CLASSES.")
    identity = {i: i for i in range(len(TARGET_CLASSES))}
    c, s = copy_dataset(BASE_DATASET, "base", identity)
    print(f"base: copied {c}, skipped {s}")

    # 2) translate and copy each extra dataset
    target_lookup = {n.lower(): i for i, n in enumerate(TARGET_CLASSES)}
    for ds in EXTRA_DATASETS:
        if not ds["mapping"]:
            print(f"{ds['prefix']}: mapping is empty, skipping this dataset.")
            continue
        their_names = load_names(ds["path"])
        mapping_lc = {k.lower(): v for k, v in ds["mapping"].items()}

        id_map = {}
        for old_id, their in enumerate(their_names):
            if their.lower() not in mapping_lc:
                print(f"  note: '{their}' is not in the mapping -> treated as dropped")
                id_map[old_id] = None
                continue
            target = mapping_lc[their.lower()]
            if target is None:
                id_map[old_id] = None
            else:
                if target.lower() not in target_lookup:
                    raise SystemExit(f"'{target}' is not in TARGET_CLASSES.")
                id_map[old_id] = target_lookup[target.lower()]

        c, s = copy_dataset(ds["path"], ds["prefix"], id_map)
        print(f"{ds['prefix']}: copied {c}, skipped {s} (contained dropped classes)")

    # 3) write data.yaml
    data = {
        "path": str(OUTPUT.resolve()).replace("\\", "/"),
        "train": "train/images",
        "val": "valid/images",
        "nc": len(TARGET_CLASSES),
        "names": TARGET_CLASSES,
    }
    if (OUTPUT / "test" / "images").exists():
        data["test"] = "test/images"
    with open(OUTPUT / "data.yaml", "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, sort_keys=False)
    print("\nDone. New dataset:", OUTPUT.resolve())


if __name__ == "__main__":
    main()
