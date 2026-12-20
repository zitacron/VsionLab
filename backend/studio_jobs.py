"""A single training slot with explicit device selection and resumable checkpoints."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Event, Lock
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from backend.database import Model, TrainingLog
from backend.studio_devices import (
    MAX_BATCH,
    capabilities,
    local_devices,
)
from backend.studio_worker import Pair, remote_fit

ARCH = {"classification": "Tiny CNN", "detection": "Faster R-CNN MobileNet V3"}


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target: str = Field(default="cpu", max_length=120)


class Train(Target):
    task: Literal["classification", "detection"]
    epochs: int = Field(default=10, ge=1, le=500)
    batch_size: int = Field(default=1, ge=1, le=MAX_BATCH)
    micro_batch: int = Field(default=0, ge=0, le=MAX_BATCH)


def studio_model(db, key):
    m = db.get(Model, key)
    if not m or m.project.project_type != "studio" or "version" not in m.metrics:
        raise HTTPException(404, "Training run not found.")
    return m


class Jobs:
    def __init__(self, engine, root):
        self.engine = engine
        self.root = root
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.lock = Lock()
        self.active = None
        self.stop = Event()
        self.keep = False
        self.workers = {}

    def pair(self, raw):
        try:
            pair = Pair.model_validate_json(raw)
            with pair.open() as ws:
                spec = pair.authenticate(ws)
        except Exception:  # noqa: BLE001 - never echo user-supplied pairing credentials
            raise HTTPException(
                422, "Cannot pair. Check the worker, file and network."
            ) from None
        with self.lock:
            self.workers[pair.key] = (pair, spec)
        return {"target": pair.key}

    def targets(self):
        result = [
            {"id": d, **capabilities(d), "name": "This computer · " + label}
            for d, label in local_devices().items()
        ]
        with self.lock:
            result.extend(
                {
                    "id": key,
                    **spec,
                    "name": f"LAN · {p.host}:{p.port} · {spec['device']}",
                }
                for key, (p, spec) in self.workers.items()
            )
        return result

    def close(self):
        self.stop.set()
        self.pool.shutdown()

    def path(self, key):
        return self.root / f"model-{key}.pt"

    def start(self, project_id, version, paths, opts, resume_id=None):
        if opts.task not in version.info["tasks"]:
            raise HTTPException(
                422, "This version lacks training examples for that task."
            )
        with self.lock, Session(self.engine) as db:
            if self.active:
                raise HTTPException(409, "Wait for the active run or pause it.")
            pair, spec = self.workers.get(
                opts.target, (None, capabilities(opts.target))
            )
            device = spec["device"]
            if not pair and device not in local_devices():
                raise HTTPException(
                    422,
                    "Training target unavailable. Select a device or pair the worker again.",
                )
            if not spec["detection"] and opts.task == "detection":
                raise HTTPException(422, "Detection needs Torchvision on CPU or CUDA.")
            if (
                opts.batch_size > spec["max_batch"]
                or opts.micro_batch > opts.batch_size
                or (opts.task == "detection" and opts.micro_batch > 1)
            ):
                raise HTTPException(422, "Unsupported batch size for this target.")
            self.root.mkdir(exist_ok=True)
            self.stop.clear()
            self.keep = False
            if resume_id is not None:
                run = studio_model(db, resume_id)
                if (
                    run.status not in ("paused", "stopped")
                    or run.project_id != project_id
                    or run.metrics["version"] != version.id
                    or (
                        run.metrics["steps"]
                        and not self.path(run.id).with_suffix(".resume").is_file()
                    )
                ):
                    raise HTTPException(409, "This run cannot be resumed.")
                run.completed_at = None
            else:
                name = ARCH[opts.task]
                run = Model(
                    project_id=project_id,
                    architecture=name,
                    name=f"{name} · v{version.id}",
                    batch_size=opts.batch_size,
                    epochs=opts.epochs,
                    metrics={
                        "version": version.id,
                        "task": opts.task,
                        "micro_batch": opts.micro_batch,
                        "epoch": 0,
                        "steps": 0,
                    },
                )
                db.add(run)
            if "error" in run.metrics:
                run.metrics = {k: v for k, v in run.metrics.items() if k != "error"}
            run.status = "training"
            run.metrics = {**run.metrics, "target": opts.target, "device": device}
            db.commit()
            self.active = run.id
            self.pool.submit(self.train, run.id, version, paths, opts, pair, device)
            return {"id": run.id}

    def cancel(self, key, keep):
        with self.lock:
            if self.active != key:
                raise HTTPException(409, "Run is no longer active.")
            if self.stop.is_set():
                raise HTTPException(409, "Checkpoint save already requested.")
            self.keep = keep
            self.stop.set()
            return {"stopping": key}

    def delete(self, key):
        with self.lock, Session(self.engine) as db:
            run = studio_model(db, key)
            if run.status == "training" or self.active == key:
                raise HTTPException(409, "Pause the run before deleting it.")
            path = self.path(key)
            path.unlink(missing_ok=True)
            path.with_suffix(".resume").unlink(missing_ok=True)
            db.delete(run)
            db.commit()
            return {"deleted": key}

    def train(self, key, version, paths, opts, pair, device):
        def report(epoch, loss, metrics):
            with Session(self.engine) as db:
                run = db.get(Model, key)
                run.metrics = {**run.metrics, "epoch": epoch, "loss": loss, **metrics}
                db.add(
                    TrainingLog(
                        model_id=key, epoch=epoch, train_loss=loss, metrics=metrics
                    )
                )
                db.commit()

        path = self.path(key)
        error = None
        try:
            if pair:
                result = remote_fit(
                    pair,
                    device,
                    opts.task,
                    version,
                    paths,
                    opts.epochs,
                    path,
                    report,
                    self.stop,
                    opts.batch_size,
                    opts.micro_batch,
                )
            else:
                from backend.studio_ml import fit

                result = fit(
                    opts.task,
                    version,
                    paths,
                    opts.epochs,
                    path,
                    report,
                    self.stop,
                    device,
                    opts.batch_size,
                    opts.micro_batch,
                )
        except Exception as exc:  # noqa: BLE001 - persist a sanitized worker failure
            error = type(exc).__name__
        with self.lock:
            try:
                with Session(self.engine) as db:
                    run = db.get(Model, key)
                    run.completed_at = datetime.now(UTC)
                    if error:
                        run.status = (
                            "paused"
                            if path.with_suffix(".resume").exists()
                            else "failed"
                        )
                        run.metrics = {**run.metrics, "error": error}
                    else:
                        run.metrics = {**run.metrics, "steps": result["steps"]}
                        if result["finished"]:
                            run.status = "completed"
                            path.with_suffix(".resume").unlink(missing_ok=True)
                        else:
                            run.status = (
                                "stopped" if self.keep and result["steps"] else "paused"
                            )
                        if run.status in ("completed", "stopped"):
                            run.weights_path = str(path)
                    db.commit()
            finally:
                self.active = None

    def describe(self, run):
        status = run.status
        if status == "training" and run.id != self.active:
            status = "interrupted"
        return {
            "id": run.id,
            "name": run.name,
            "epochs": run.epochs,
            "batch_size": run.batch_size,
            "status": status,
            "created": run.created_at.isoformat() + "Z",
            "metrics": run.metrics,
        }
