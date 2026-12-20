"""Frozen labels, deterministic splits and portable local exports."""

import json
import random
import zipfile
from collections import Counter, defaultdict
from datetime import UTC, datetime
from tempfile import TemporaryFile

from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import JSON, Column, ForeignKey, Integer, String

from backend.database import Base


class Version(Base):
    __tablename__ = "studio_versions"
    id = Column(Integer, primary_key=True)
    dataset_id = Column(Integer, ForeignKey("datasets.id"), nullable=False, index=True)
    created = Column(String, default=lambda: datetime.now(UTC).isoformat())
    info = Column(JSON, nullable=False)
    rows = Column(JSON, nullable=False)


class Recipe(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    validation: int = Field(default=20, ge=0, le=80)
    test: int = Field(default=0, ge=0, le=80)
    mirror: bool = False
    seed: int = Field(default=42, ge=0, le=2147483647)


def snapshot(key, recipe, classes, rows):
    if not rows:
        raise HTTPException(422, "Review at least one image first.")
    if recipe.validation + recipe.test >= 100:
        raise HTTPException(422, "Leave at least 1% for training.")
    # Preserve a training sample per image class, even with very small datasets.
    groups = defaultdict(list)
    for row in rows:
        groups[tuple(sorted(row["labels"]))].append(row)
    rng = random.Random(recipe.seed)
    for group in groups.values():
        rng.shuffle(group)
        n = len(group)
        val = min(
            n - 1, max(int(recipe.validation > 0), round(n * recipe.validation / 100))
        )
        test = min(n - val - 1, max(int(recipe.test > 0), round(n * recipe.test / 100)))
        for i, row in enumerate(group):
            row["split"] = "val" if i < val else "test" if i < val + test else "train"
    # Keep at least one positive training image per object class too.
    covered = {b["class_id"] for r in rows if r["split"] == "train" for b in r["boxes"]}
    for row in rows:
        present = {b["class_id"] for b in row["boxes"]}
        if present - covered:
            row["split"] = "train"
            covered.update(present)
    train = [r for r in rows if r["split"] == "train"]
    tags = {t for r in train for t in r["labels"]}
    tasks = []
    if len(tags) >= 2 and all(len(r["labels"]) == 1 for r in rows):
        tasks.append("classification")
    if any(r["boxes"] for r in train):
        tasks.append("detection")
    info = dict(
        **recipe.model_dump(),
        classes=classes,
        counts=dict(Counter(r["split"] for r in rows)),
        tasks=tasks,
        boxes=sum(len(r["boxes"]) for r in rows),
        images=len(rows),
    )
    return Version(dataset_id=key, info=info, rows=rows)


def samples(rows, mirror):
    for row in rows:
        yield row, False
        if mirror and row["split"] == "train":
            boxes = [
                dict(b, x=row["width"] - b["x"] - b["width"]) for b in row["boxes"]
            ]
            yield dict(row, boxes=boxes), True


def export_version(version, paths, fmt):
    classes = version.info["classes"]
    index = {c["id"]: i for i, c in enumerate(classes)}
    names = [c["name"] for c in classes]
    splits = version.info["counts"]
    archive = TemporaryFile()  # noqa: SIM115
    try:
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("version.json", json.dumps(version.info))
            coco = {
                s: {
                    "images": [],
                    "annotations": [],
                    "categories": [
                        {"id": i + 1, "name": name} for i, name in enumerate(names)
                    ],
                }
                for s in splits
            }
            if fmt == "yolo":
                config = {s: f"images/{s}" for s in splits}
                config.update(names=names, nc=len(names))
                z.writestr("data.yaml", json.dumps(config, ensure_ascii=False))
            for uid, (row, flipped) in enumerate(
                samples(version.rows, version.info["mirror"]), 1
            ):
                stem = str(row["id"]) + ("-flip" if flipped else "")
                split = row["split"]
                file = f"images/{split}/{stem}.png"
                path = paths[row["id"]]
                if flipped:
                    with Image.open(path) as image, z.open(file, "w") as stream:
                        ImageOps.mirror(image).save(stream, "PNG")
                else:
                    z.write(path, file)
                w, h = row["width"], row["height"]
                if fmt == "yolo":
                    lines = []
                    for box in row["boxes"]:
                        x, y, bw, bh = (box[k] for k in ("x", "y", "width", "height"))
                        lines.append(
                            f"{index[box['class_id']]} {(x + bw / 2) / w:.8f} {(y + bh / 2) / h:.8f} {bw / w:.8f} {bh / h:.8f}"
                        )
                    z.writestr(f"labels/{split}/{stem}.txt", "\n".join(lines))
                elif fmt == "coco":
                    data = coco[split]
                    data["images"].append(
                        {"id": uid, "file_name": file, "width": w, "height": h}
                    )
                    for box in row["boxes"]:
                        bbox = [box[k] for k in ("x", "y", "width", "height")]
                        data["annotations"].append(
                            {
                                "id": len(data["annotations"]) + 1,
                                "image_id": uid,
                                "category_id": index[box["class_id"]] + 1,
                                "bbox": bbox,
                                "area": bbox[2] * bbox[3],
                                "iscrowd": 0,
                            }
                        )
                else:
                    z.writestr(
                        f"records/{stem}.json",
                        json.dumps(dict(row, file=file, mirrored=flipped)),
                    )
            if fmt == "coco":
                for split, data in coco.items():
                    z.writestr(f"annotations/instances_{split}.json", json.dumps(data))
        archive.seek(0)
    except Exception:
        archive.close()
        raise

    def stream():
        with archive:
            while chunk := archive.read(65536):
                yield chunk

    return StreamingResponse(
        stream(),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="version-{version.id}-{fmt}.zip"'
        },
    )
