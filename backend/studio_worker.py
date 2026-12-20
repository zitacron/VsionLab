"""Opt-in training worker. Its TLS identity and pairing secret last one process."""

import argparse
import json
import os
import secrets
import ssl
from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address, ip_network
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from types import SimpleNamespace

from pydantic import BaseModel, Field, SecretStr, field_validator
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect
from websockets.sync.server import serve

from backend.studio_devices import MAX_BATCH, capabilities, local_devices

NETWORKS = tuple(
    map(ip_network, ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
)
MAX_FRAME = 16 * 1024 * 1024


class Pair(BaseModel):
    host: IPv4Address
    port: int = Field(ge=1, le=65535)
    certificate: str
    secret: SecretStr

    @field_validator("host")
    @classmethod
    def private_address(cls, ip):
        if not any(ip in net for net in NETWORKS):
            raise ValueError("Use a LAN IPv4 address.")
        return ip

    @property
    def key(self):
        return f"lan:{self.host}:{self.port}"

    def open(self):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cadata=self.certificate)
        return connect(
            f"wss://{self.host}:{self.port}",
            ssl=context,
            proxy=None,
            compression=None,
            max_size=MAX_FRAME,
            open_timeout=5,
            close_timeout=2,
        )

    def authenticate(self, ws):
        ws.send(self.secret.get_secret_value())
        hello = json.loads(ws.recv(timeout=10))
        device = hello["device"]
        if not isinstance(device, str) or len(device) > 40:
            raise ValueError("Invalid worker device")
        # Workers predating batch support always train one image per update.
        detection = device == "cpu" or device.startswith("cuda:")
        return {
            "device": device,
            "detection": detection and hello.get("detection", True) is True,
            "max_batch": min(MAX_BATCH, int(hello.get("max_batch", 1))),
        }


def send_file(ws, path):
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            ws.send(chunk)
    ws.send(b"")


def receive_file(ws, path, limit=512 * 1024 * 1024):
    tmp = path.with_suffix(path.suffix + ".part")
    try:
        with tmp.open("wb") as out:
            while True:
                chunk = ws.recv(timeout=60)
                if not isinstance(chunk, bytes) or len(chunk) > limit:
                    raise ValueError("Invalid file transfer")
                if not chunk:
                    break
                out.write(chunk)
                limit -= len(chunk)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def remote_fit(
    pair,
    device,
    task,
    version,
    paths,
    epochs,
    dest,
    report,
    cancel,
    batch_size=1,
    micro_batch=0,
):
    rows = []
    for row in version.rows:
        if row["split"] == "test":
            continue
        item = {"id": row["id"], "split": row["split"], "labels": [], "boxes": []}
        if task == "classification":
            item["labels"] = row["labels"]
        else:
            item["width"] = row["width"]
            item["boxes"] = [
                {k: b[k] for k in ("x", "y", "width", "height", "class_id")}
                for b in row["boxes"]
            ]
        rows.append(item)
    ids = {i for row in rows for i in row["labels"]} | {
        box["class_id"] for row in rows for box in row["boxes"]
    }
    info = {
        "classes": [c for c in version.info["classes"] if c["id"] in ids],
        "seed": version.info["seed"],
        "mirror": version.info["mirror"],
    }
    resume = dest.with_suffix(".resume")
    with pair.open() as ws:
        spec = pair.authenticate(ws)
        if (
            spec["device"] != device
            or batch_size > spec["max_batch"]
            or (task == "detection" and not spec["detection"])
        ):
            raise ValueError("Worker capabilities changed")
        ws.send(
            json.dumps(
                {
                    "id": version.id,
                    "task": task,
                    "epochs": epochs,
                    "batch_size": batch_size,
                    "micro_batch": micro_batch,
                    "rows": rows,
                    "info": info,
                    "resume": resume.exists(),
                }
            )
        )
        if ws.recv(timeout=10) != "ready":
            raise RuntimeError("Worker busy")
        if resume.exists():
            send_file(ws, resume)
        for row in rows:
            if cancel.is_set() and not resume.exists():
                return {"steps": 0, "finished": False}
            send_file(ws, paths[row["id"]])
        stopping = False
        while True:
            if cancel.is_set() and not stopping:
                ws.send("stop")
                stopping = True
            try:
                msg = json.loads(ws.recv(timeout=0.25))
            except TimeoutError:
                continue
            if "epoch" in msg:
                report(
                    int(msg["epoch"]),
                    float(msg["loss"]),
                    {
                        k: float(v) if v is not None else None
                        for k, v in msg["metrics"].items()
                        if k in ("accuracy", "precision", "recall", "physical_batch")
                    },
                )
            else:
                result = {
                    "steps": int(msg["steps"]),
                    "finished": msg["finished"] is True,
                }
                if result["steps"]:
                    if not result["finished"]:
                        receive_file(ws, resume)
                    receive_file(ws, dest)
                return result


class StopRequest:
    def __init__(self, ws):
        self.ws = ws
        self.stopped = False

    def is_set(self):
        if not self.stopped:
            try:
                self.stopped = self.ws.recv(timeout=0) == "stop"
            except TimeoutError:
                pass
        return self.stopped


def run_job(ws, job, device, folder):
    from backend.studio_ml import fit

    task = job["task"]
    batch_size = job.get("batch_size", 1)
    micro_batch = job.get("micro_batch", 0)
    if (
        task not in ("classification", "detection")
        or (task == "detection" and not capabilities(device)["detection"])
        or type(batch_size) is not int
        or not 1 <= batch_size <= MAX_BATCH
        or type(micro_batch) is not int
        or not 0 <= micro_batch <= batch_size
        or (task == "detection" and micro_batch > 1)
        or not 1 <= job["epochs"] <= 500
    ):
        raise ValueError("Unsupported task or epoch count")
    rows = job["rows"]
    version = SimpleNamespace(id=job["id"], rows=rows, info=job["info"])
    dest = folder / "model.pt"
    ws.send("ready")
    if job["resume"]:
        receive_file(ws, dest.with_suffix(".resume"))
    paths = {}
    for index, row in enumerate(rows):
        path = folder / f"{index}.png"
        receive_file(ws, path, 100 * 1024 * 1024)
        paths[row["id"]] = path

    def report(epoch, loss, metrics):
        ws.send(json.dumps({"epoch": epoch, "loss": loss, "metrics": metrics}))

    result = fit(
        task,
        version,
        paths,
        job["epochs"],
        dest,
        report,
        StopRequest(ws),
        device,
        batch_size,
        micro_batch,
    )
    ws.send(json.dumps(result))
    if result["steps"]:
        if not result["finished"]:
            send_file(ws, dest.with_suffix(".resume"))
        send_file(ws, dest)


def identity(host, folder):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name(
        [x509.NameAttribute(x509.NameOID.COMMON_NAME, "Vsion Lab worker")]
    )
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=30))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(host)]), critical=False
        )
        .sign(key, hashes.SHA256())
    )
    pem = cert.public_bytes(serialization.Encoding.PEM)
    path = folder / "worker.pem"
    path.write_bytes(
        pem
        + key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(path)
    path.unlink()
    return context, pem.decode()


def worker(host, port, device, pair_file):
    if device not in local_devices():
        raise ValueError("Requested training device is unavailable.")
    ip = Pair.private_address(IPv4Address(host))
    with TemporaryDirectory() as root:
        context, cert = identity(ip, Path(root))
    secret = secrets.token_urlsafe(32)
    lock = Lock()

    def handle(ws):
        try:
            supplied = ws.recv(timeout=5)
            if not isinstance(supplied, str) or not secrets.compare_digest(
                supplied.encode(), secret.encode()
            ):
                ws.close(1008)
                return
            ws.send(json.dumps(capabilities(device)))
            job = json.loads(ws.recv(timeout=15))
            if not lock.acquire(blocking=False):
                ws.send("busy")
                return
            try:
                with TemporaryDirectory() as tmp:
                    run_job(ws, job, device, Path(tmp))
            finally:
                lock.release()
        except (ConnectionClosed, TimeoutError):
            return
        except Exception:  # noqa: BLE001 - never put request data or pairing credentials into logs
            ws.close(1011, "Worker could not complete training")

    server = serve(
        handle,
        str(ip),
        port,
        ssl=context,
        origins=[None],
        compression=None,
        max_size=MAX_FRAME,
        close_timeout=2,
    )
    try:
        fd = os.open(pair_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w") as out:
            json.dump(
                {
                    "host": str(ip),
                    "port": server.socket.getsockname()[1],
                    "certificate": cert,
                    "secret": secret,
                },
                out,
            )
    except Exception:
        server.shutdown()
        raise
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", default=8443, type=int)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--pair-file", required=True, type=Path)
    args = parser.parse_args()
    server = worker(args.host, args.port, args.device, args.pair_file)
    print("Worker ready. Import the private pairing file in Studio.", flush=True)
    try:
        with server:
            server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
