"""Loopback workspace for datasets, annotations, OCR and training."""

import io
import json
import os
import re
import shutil
import uuid
import zipfile
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryFile
from typing import Literal

import psutil
from fastapi import FastAPI, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image as PILImage
from PIL import ImageOps
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import (
    Column,
    ForeignKey,
    Integer,
    Text,
    cast,
    create_engine,
    delete,
    func,
    select,
    update,
)
from sqlalchemy.orm import Session, defer, selectinload
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backend import __version__
from backend.database import (
    Annotation,
    Base,
    Dataset,
    Image,
    Model,
    Project,
    ProjectClass,
)
from backend.studio_devices import DETECTION_AVAILABLE, ML_AVAILABLE
from backend.studio_jobs import Jobs, Target, Train, studio_model
from backend.studio_ocr import languages, recognize
from backend.studio_versions import Recipe, Version, export_version, snapshot

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "web"
MAX_BYTES = 20 * 1024 * 1024
COLORS = ["#4075eb", "#008775", "#c55212", "#8b55c7", "#b33c65", "#287493"]


class Review(Base):
    __tablename__ = "studio_reviews"
    image_id = Column(
        Integer, ForeignKey("images.id", ondelete="CASCADE"), primary_key=True
    )
    revision = Column(Integer, nullable=False, default=0)
    transcript = Column(Text, nullable=False, default="")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Settings(Strict):
    name: str
    description: str = Field(default="", max_length=800)


class NewDataset(Strict):
    name: str = Field(min_length=1, max_length=90)
    classes: list[str] = Field(default_factory=list, max_length=100)


class Box(Strict):
    class_id: int = Field(gt=0)
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    text: str = Field(default="", max_length=2000)


class Edit(Strict):
    revision: int = Field(ge=0)
    labels: list[int] = Field(default_factory=list, max_length=100)
    boxes: list[Box] = Field(default_factory=list, max_length=1000)
    transcript: str = Field(default="", max_length=100000)
    reviewed: bool = False


def clean(text, limit=60):
    text = text.strip()
    if not text or len(text) > limit or not text.isprintable():
        raise HTTPException(422, f"Use 1 to {limit} printable characters.")
    return text


def dataset(db, key):
    item = db.get(Dataset, key)
    if not item or item.project.project_type != "studio":
        raise HTTPException(404, "Studio dataset not found.")
    return item


def image_row(db, key):
    image = db.get(Image, key)
    if not image or not db.get(Review, key):
        raise HTTPException(404, "Studio image not found.")
    dataset(db, image.dataset_id)
    return image


def summary(image):
    return {
        "id": image.id,
        "name": image.filename,
        "width": image.width,
        "height": image.height,
        "reviewed": image.is_annotated,
    }


def record(image, review):
    return dict(
        **summary(image),
        dataset_id=image.dataset_id,
        revision=review.revision,
        transcript=review.transcript,
        labels=[
            a.class_id
            for a in image.annotations
            if a.annotation_type == "classification"
        ],
        boxes=[
            dict(class_id=a.class_id, **a.data)
            for a in image.annotations
            if a.annotation_type == "bbox"
        ],
    )


def classes(item):
    return [
        {"id": c.id, "name": c.name, "color": c.color} for c in item.project.classes
    ]


def add_class(project, name):
    name = clean(name)
    if any(c.name.casefold() == name.casefold() for c in project.classes):
        raise HTTPException(409, "This class already exists.")
    if len(project.classes) >= 100:
        raise HTTPException(422, "Limit of 100 classes per dataset.")
    project.classes.append(
        ProjectClass(name=name, color=COLORS[len(project.classes) % len(COLORS)])
    )


def decode(data):
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "Image exceeds 20 MiB.")
    try:
        with PILImage.open(io.BytesIO(data), formats=["PNG", "JPEG", "WEBP"]) as img:
            if img.width * img.height > 25_000_000:
                raise HTTPException(413, "Image exceeds 25 megapixels.")
            result = ImageOps.exif_transpose(img).convert("RGB")
            result.info.clear()
            return result
    except (ValueError, OSError, PILImage.DecompressionBombError):
        raise HTTPException(422, "Use a valid PNG, JPEG or WebP image.")


def create_app(root):
    root = Path(root).resolve()
    store = root / "studio"
    engine = create_engine(
        f"sqlite:///{root / 'visionlab.db'}", connect_args={"timeout": 10}
    )

    jobs = Jobs(engine, root / "studio_models")

    @asynccontextmanager
    async def lifespan(app):
        store.mkdir(parents=True, exist_ok=True)
        Base.metadata.create_all(engine)
        yield
        jobs.close()
        engine.dispose()

    app = FastAPI(
        title="Vsion Lab Studio",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
    )
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
    )

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        origin = request.headers.get("origin")
        if origin and origin != f"{request.url.scheme}://{request.headers['host']}":
            return Response(status_code=403)
        if request.headers.get("sec-fetch-site") == "cross-site":
            return Response(status_code=403)
        if (
            request.method not in ("GET", "HEAD")
            and request.headers.get("X-Studio") != "1"
        ):
            return Response(status_code=403)
        if request.method == "POST" and request.url.path.endswith(
            ("/images", "/predict", "/pair")
        ):
            length = request.headers.get("content-length", "")
            if not length.isdecimal() or int(length) > MAX_BYTES + 65536:
                return Response(status_code=413)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def image_path(image):
        path = Path(image.filepath).resolve()
        if not path.is_relative_to(store) or not path.is_file():
            raise HTTPException(404, "Image file unavailable.")
        return path

    @app.get("/api/datasets")
    def list_sets():
        with Session(engine) as db:
            items = db.scalars(
                select(Dataset)
                .join(Project)
                .where(Project.project_type == "studio")
                .order_by(Dataset.id.desc())
            )
            return {
                "datasets": [{"id": d.id, "name": d.name} for d in items],
                "languages": languages(),
            }

    @app.post("/api/datasets", status_code=201)
    def create(body: NewDataset):
        with Session(engine) as db:
            project = Project(name=clean(body.name, 90), project_type="studio")
            for name in body.classes:
                add_class(project, name)
            item = Dataset(project=project, name=project.name)
            db.add(item)
            db.commit()
            return {"id": item.id, "name": item.name}

    @app.get("/api/datasets/{key}")
    def details(key: int):
        with Session(engine) as db:
            item = dataset(db, key)
            images = db.scalars(
                select(Image)
                .join(Review)
                .where(Image.dataset_id == key)
                .order_by(Image.id)
            )
            return {
                "id": key,
                "name": item.name,
                "classes": classes(item),
                "images": [summary(i) for i in images],
            }

    @app.post("/api/datasets/{key}/classes", status_code=201)
    def new_class(key: int, body: dict[str, str]):
        with Session(engine) as db:
            item = dataset(db, key)
            add_class(item.project, body.get("name", ""))
            db.commit()
            return classes(item)

    @app.post("/api/datasets/{key}/images", status_code=201)
    def upload(key: int, file: UploadFile):
        name = clean((file.filename or "image").replace("\\", "/").split("/")[-1], 255)
        with Session(engine) as db:
            dataset(db, key)
            img = decode(file.file.read(MAX_BYTES + 1))
            dest = store / f"{uuid.uuid4().hex}.png"
            try:
                img.save(dest)
                image = Image(
                    dataset_id=key,
                    filename=name,
                    filepath=str(dest),
                    width=img.width,
                    height=img.height,
                )
                db.add(image)
                db.flush()
                db.add(Review(image_id=image.id))
                db.commit()
            except Exception:
                dest.unlink(missing_ok=True)
                raise
            return summary(image)

    @app.get("/api/images/{key}/file")
    def pixels(key: int, thumbnail: bool = False):
        with Session(engine) as db:
            path = image_path(image_row(db, key))
        if not thumbnail:
            return FileResponse(path, media_type="image/png")
        with PILImage.open(path) as img:
            img.thumbnail((150, 120))
            out = io.BytesIO()
            img.save(out, "PNG")
            return Response(out.getvalue(), media_type="image/png")

    @app.get("/api/images/{key}")
    def read(key: int):
        with Session(engine) as db:
            return record(image_row(db, key), db.get(Review, key))

    @app.put("/api/images/{key}")
    def save(key: int, body: Edit):
        with Session(engine) as db:
            image = image_row(db, key)
            allowed = {c.id for c in image.dataset.project.classes}
            if not (set(body.labels) | {b.class_id for b in body.boxes}) <= allowed:
                raise HTTPException(422, "Class does not belong to this dataset.")
            if any(
                b.x + b.width > image.width or b.y + b.height > image.height
                for b in body.boxes
            ):
                raise HTTPException(422, "Box is outside the image.")
            changed = db.execute(
                update(Review)
                .where(Review.image_id == key, Review.revision == body.revision)
                .values(revision=Review.revision + 1, transcript=body.transcript)
            )
            if not changed.rowcount:
                raise HTTPException(
                    409, "Someone saved a newer version. Reload before editing."
                )
            db.execute(
                delete(Annotation).where(
                    Annotation.image_id == key,
                    Annotation.annotation_type.in_(["classification", "bbox"]),
                )
            )
            for cid in dict.fromkeys(body.labels):
                db.add(
                    Annotation(
                        image_id=key,
                        class_id=cid,
                        annotation_type="classification",
                        data={},
                    )
                )
            for box in body.boxes:
                db.add(
                    Annotation(
                        image_id=key,
                        class_id=box.class_id,
                        annotation_type="bbox",
                        data=box.model_dump(exclude={"class_id"}),
                    )
                )
            image.is_annotated = body.reviewed
            db.commit()
            return record(image, db.get(Review, key))

    @app.post("/api/images/{key}/ocr")
    def ocr(key: int, language: str = "eng"):
        with Session(engine) as db:
            path = image_path(image_row(db, key))
        return recognize(path, language)

    def folder_entries(db, item):
        names = {c.id: c.name for c in item.project.classes}
        counts = Counter()
        entries = []
        query = (
            select(Image)
            .join(Review)
            .where(Image.dataset_id == item.id, Image.is_annotated.is_(True))
            .options(selectinload(Image.annotations))
        )
        for image in db.scalars(query):
            labels = [
                a.class_id
                for a in image.annotations
                if a.annotation_type == "classification"
            ]
            if len(labels) != 1 or labels[0] not in names:
                raise HTTPException(
                    422,
                    "Every reviewed image needs exactly one image label for this export.",
                )
            name = names[labels[0]]
            if (
                not re.fullmatch(r"[\w -]+", name)
                or name.casefold() in {"train", "val", "aux", "con", "prn", "nul"}
                or re.fullmatch(r"(com|lpt)[1-9]", name, re.IGNORECASE)
            ):
                raise HTTPException(
                    422,
                    "Use folder-safe labels with letters, digits, spaces, underscores or hyphens. Avoid reserved names like train and val.",
                )
            entries.append((image_path(image), f"{name}/{image.id}.png"))
            counts[name] += 1
        if len(counts) < 2 or min(counts.values()) < 2:
            raise HTTPException(
                422, "Review at least two images in each of two or more classes."
            )
        return entries

    @app.get("/api/datasets/{key}/classifier")
    def classifier_status(key: int):
        with Session(engine) as db:
            item = dataset(db, key)
            try:
                entries = folder_entries(db, item)
            except HTTPException as exc:
                if exc.status_code != 422:
                    raise
                return {"count": 0, "reason": exc.detail}
            return {"count": len(entries)}

    def write_full(db, item, out):
        out.writestr("classes.json", json.dumps(classes(item), ensure_ascii=False))
        rows = (
            select(Image, Review)
            .join(Review)
            .where(Image.dataset_id == item.id)
            .options(selectinload(Image.annotations))
            .order_by(Image.id)
            .execution_options(yield_per=100)
        )
        with TemporaryFile() as manifest:
            for image, review in db.execute(rows):
                entry = record(image, review)
                entry["file"] = f"images/{image.id}.png"
                out.write(image_path(image), entry["file"])
                manifest.write((json.dumps(entry, ensure_ascii=False) + "\n").encode())
            manifest.seek(0)
            with out.open("annotations.jsonl", "w") as data:
                shutil.copyfileobj(manifest, data)

    @app.get("/api/datasets/{key}/export")
    def export(key: int, folders: bool = False):
        archive = TemporaryFile()  # noqa: SIM115 - stays open until the response finishes streaming
        prefix = "classifier" if folders else "dataset"
        try:
            with Session(engine) as db, zipfile.ZipFile(archive, "w") as out:
                item = dataset(db, key)
                if folders:
                    for path, name in folder_entries(db, item):
                        out.write(path, name)
                else:
                    write_full(db, item, out)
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
                "Content-Disposition": f'attachment; filename="{prefix}-{key}.zip"'
            },
        )

    @app.get("/api/system")
    def system():
        mem = psutil.virtual_memory()
        disk = shutil.disk_usage(root)
        return {
            "cpu": psutil.cpu_percent(interval=0.1),
            "cores": psutil.cpu_count(),
            "memory": mem.total,
            "available": mem.available,
            "free": disk.free,
            "disk": disk.total,
            "paired": len(jobs.workers),
            "active": jobs.active,
        }

    @app.get("/api/targets")
    def targets():
        return jobs.targets()

    @app.post("/api/targets/pair")
    def pair(file: UploadFile):
        return jobs.pair(file.file.read(16384))

    @app.delete("/api/targets/{target}")
    def forget(target: str):
        with jobs.lock:
            jobs.workers.pop(target, None)
        return {"removed": True}

    @app.get("/api/workspace")
    def workspace():
        with Session(engine) as db:
            items = db.scalars(
                select(Dataset)
                .join(Project)
                .where(Project.project_type == "studio")
                .order_by(Dataset.id.desc())
            )
            projects = []
            stats = db.execute(
                select(
                    Image.dataset_id,
                    func.count(),
                    func.sum(cast(Image.is_annotated, Integer)),
                    func.max(Image.id),
                )
                .join(Review)
                .group_by(Image.dataset_id)
            )
            counts = {key: (total, done, cover) for key, total, done, cover in stats}
            boxes = dict(
                db.execute(
                    select(Image.dataset_id, func.count())
                    .join(Annotation)
                    .where(Annotation.annotation_type == "bbox")
                    .group_by(Image.dataset_id)
                ).all()
            )
            version_counts = dict(
                db.execute(
                    select(Version.dataset_id, func.count()).group_by(
                        Version.dataset_id
                    )
                ).all()
            )
            for item in items:
                total, done, cover = counts.get(item.id, (0, 0, None))
                projects.append(
                    {
                        "id": item.id,
                        "name": item.name,
                        "description": item.project.description,
                        "images": total,
                        "reviewed": done,
                        "cover": cover,
                        "classes": len(item.project.classes),
                        "models": len(item.project.models),
                        "boxes": boxes.get(item.id, 0),
                        "versions": version_counts.get(item.id, 0),
                        "recent": [
                            jobs.describe(m)
                            for m in sorted(item.project.models, key=lambda x: -x.id)[
                                :4
                            ]
                            if "version" in m.metrics
                        ],
                    }
                )
            return {
                "projects": projects,
                "ml": ML_AVAILABLE,
                "languages": languages(),
                "training_targets": True,
            }

    @app.put("/api/datasets/{key}")
    def settings(key: int, body: Settings):
        with Session(engine) as db:
            item = dataset(db, key)
            item.name = item.project.name = clean(body.name, 90)
            item.project.description = body.description.strip()
            db.commit()
            return {"name": item.name}

    @app.get("/api/datasets/{key}/library")
    def library(key: int):
        with Session(engine) as db:
            item = dataset(db, key)
            images = []
            query = (
                select(Image, Review)
                .join(Review)
                .where(Image.dataset_id == key)
                .options(selectinload(Image.annotations))
                .order_by(Image.id)
            )
            for image, review in db.execute(query):
                images.append(
                    dict(
                        **summary(image),
                        labels=[
                            a.class_id
                            for a in image.annotations
                            if a.annotation_type == "classification"
                        ],
                        objects=[
                            a.class_id
                            for a in image.annotations
                            if a.annotation_type == "bbox"
                        ],
                        has_text=bool(review.transcript.strip()),
                    )
                )
            return {
                "id": key,
                "name": item.name,
                "description": item.project.description,
                "classes": classes(item),
                "images": images,
            }

    @app.get("/api/datasets/{key}/versions")
    def versions(key: int):
        with Session(engine) as db:
            dataset(db, key)
            return [
                {"id": v.id, "created": v.created, **v.info}
                for v in db.scalars(
                    select(Version)
                    .where(Version.dataset_id == key)
                    .options(defer(Version.rows))
                    .order_by(Version.id.desc())
                )
            ]

    @app.post("/api/datasets/{key}/versions", status_code=201)
    def generate(key: int, body: Recipe):
        with Session(engine) as db:
            db.connection().exec_driver_sql("BEGIN")
            item = dataset(db, key)
            body.name = clean(body.name, 80)
            query = (
                select(Image, Review)
                .join(Review)
                .where(Image.dataset_id == key, Image.is_annotated.is_(True))
                .options(selectinload(Image.annotations))
                .order_by(Image.id)
            )
            rows = [record(image, review) for image, review in db.execute(query)]
            v = snapshot(key, body, classes(item), rows)
            db.add(v)
            db.commit()
            return {"id": v.id, **v.info}

    def resolve_version(key):
        with Session(engine) as db:
            v = db.get(Version, key)
            if not v:
                raise HTTPException(404, "Unknown version.")
            item = dataset(db, v.dataset_id)
            ids = {r["id"] for r in v.rows}
            paths = {
                im.id: image_path(im)
                for im in db.scalars(
                    select(Image).join(Review).where(Image.dataset_id == v.dataset_id)
                )
                if im.id in ids
            }
            if len(ids) != len(paths):
                raise HTTPException(409, "Version source images are missing.")
            return item.project_id, v, paths

    @app.get("/api/versions/{key}/export")
    def download(key: int, fmt: Literal["native", "yolo", "coco"] = "native"):
        _, v, paths = resolve_version(key)
        if fmt != "native" and not v.info["boxes"]:
            raise HTTPException(
                422, "Use the native archive for a version without boxes."
            )
        return export_version(v, paths, fmt)

    @app.post("/api/versions/{key}/train", status_code=202)
    def train(key: int, body: Train):
        project_id, v, paths = resolve_version(key)
        return jobs.start(project_id, v, paths, body)

    @app.get("/api/datasets/{key}/models")
    def models(key: int):
        with Session(engine) as db:
            item = dataset(db, key)
            return [
                jobs.describe(m)
                for m in sorted(item.project.models, key=lambda m: -m.id)
                if "version" in m.metrics
            ]

    @app.post("/api/models/{key}/stop")
    def stop(key: int, keep: bool = True):
        return jobs.cancel(key, keep)

    @app.post("/api/models/{key}/resume", status_code=202)
    def resume(key: int, body: Target):
        with Session(engine) as db:
            m = studio_model(db, key)
            opts = Train(
                task=m.metrics["task"],
                epochs=m.epochs,
                target=body.target,
                batch_size=m.batch_size or 1,
                micro_batch=m.metrics.get("micro_batch", 0),
            )
            project_id, v, paths = resolve_version(m.metrics["version"])
        return jobs.start(project_id, v, paths, opts, resume_id=key)

    @app.delete("/api/models/{key}")
    def remove_model(key: int):
        return jobs.delete(key)

    def weights(key):
        with Session(engine) as db:
            m = db.get(Model, key)
            path = jobs.path(key)
            if (
                not m
                or m.project.project_type != "studio"
                or m.status not in ("completed", "stopped")
                or m.weights_path != str(path)
                or not path.is_file()
            ):
                raise HTTPException(404, "Trained model unavailable.")
            return path

    @app.get("/api/models/{key}/weights")
    def checkpoint(key: int):
        return FileResponse(weights(key), filename=f"model-{key}.pt")

    @app.post("/api/models/{key}/predict")
    def inference(
        key: int, file: UploadFile, threshold: float = Query(default=0.5, ge=0.05, le=1)
    ):
        path = weights(key)
        if not ML_AVAILABLE:
            raise HTTPException(503, "Install the Studio ML requirements first.")
        if not DETECTION_AVAILABLE:
            with Session(engine) as db:
                if studio_model(db, key).metrics["task"] == "detection":
                    raise HTTPException(
                        503, "Install Torchvision to test detection models."
                    )
        image = decode(file.file.read(MAX_BYTES + 1))
        from backend.studio_ml import predict

        return predict(path, image, threshold)

    @app.get("/", include_in_schema=False)
    def home():
        return FileResponse(UI / "workspace.html")

    app.mount("/", StaticFiles(directory=UI, html=True), name="studio")
    return app


app = create_app(os.environ.get("VSION_DATA_DIR", ROOT / "data"))
