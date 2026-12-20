"""Offline hardware checks for contributors. Run with python -m backend.studio_hardware."""

import argparse
import json
import math
import platform
import re
import tempfile
import time
from pathlib import Path
from threading import Event
from types import SimpleNamespace

from backend.studio_devices import MAX_BATCH

# Portable even when the vendor SDK has no PyTorch integration.
FIXTURE = {
    "name": "conv-relu-v1",
    "dtype": "float32",
    "input_nchw": [[[[-2, -1], [1, 2]]]],
    "weight_oihw": [[[[2]]]],
    "operations": ["conv2d stride 1 no padding no bias", "relu", "mean", "sgd"],
    "learning_rate": 0.25,
    "expected": {
        "output_nchw": [[[[0, 0], [2, 4]]]],
        "loss": 1.5,
        "weight_gradient": 0.75,
        "updated_weight": 1.8125,
    },
}


def require(condition):
    if not condition:
        raise ValueError("Hardware check failed")


def probe(torch, device, report):
    expected = FIXTURE["expected"]
    report.update(stage="allocation", fixture=FIXTURE["name"])
    x = torch.tensor(FIXTURE["input_nchw"], device=device, dtype=torch.float32)
    w = torch.tensor(
        FIXTURE["weight_oihw"], device=device, dtype=torch.float32, requires_grad=True
    )
    report["observed"] = str(x.device)
    require(x.device == w.device == device)
    report["stage"] = "forward"
    y = torch.nn.functional.conv2d(x, w).relu()
    loss = y.mean()
    require(y.device == loss.device == device)
    require(y.detach().cpu().tolist() == expected["output_nchw"])
    require(loss.item() == expected["loss"])
    report["forward"] = True
    report["stage"] = "backward"
    loss.backward()
    require(w.grad.device == device and w.grad.item() == expected["weight_gradient"])
    report["backward"] = True
    report["stage"] = "update"
    with torch.no_grad():
        w.add_(w.grad, alpha=-FIXTURE["learning_rate"])
    require(w.item() == expected["updated_weight"])
    report["updated_weight"] = w.item()


def dataset(folder):
    from PIL import Image, ImageDraw

    classes = [{"id": 1, "name": "red"}, {"id": 2, "name": "blue"}]
    info = {"classes": classes, "seed": 42, "mirror": False}
    paths, rows = {}, []
    for i in range(6):
        label = classes[i % 2]
        x = 8 + i * 3
        image = Image.new("RGB", (80, 80), "black")
        ImageDraw.Draw(image).rectangle((x, 20, x + 39, 59), fill=label["name"])
        paths[i] = folder / f"{i}.png"
        image.save(paths[i])
        box = {"class_id": label["id"], "x": x, "y": 20, "width": 40, "height": 40}
        rows.append(
            {
                "id": i,
                "split": "train" if i < 4 else "val",
                "labels": [label["id"]],
                "boxes": [box],
            }
        )
    return SimpleNamespace(id=1, rows=rows, info=info), paths


def train(torch, device, report, folder):
    from PIL import Image
    from torch.optim.optimizer import register_optimizer_step_pre_hook

    from backend.studio_ml import fit, predict

    version, paths = dataset(folder)
    dest = folder / "weights.pt"
    losses = []
    snapshots = []
    report.update(stage="training", fixture="squares-v1", epochs=2, seed=42)

    def observe(optimizer, args, kwargs):
        # Inspect the real optimizer, without changing Studio's training API.
        for group in optimizer.param_groups:
            for p in group["params"]:
                if p.grad is None:
                    continue
                report["observed"] = str(p.device)
                require(p.device == p.grad.device == device)
                if not snapshots:
                    snapshots.append((p, p.detach().cpu().clone()))

    def progress(epoch, loss, metrics):
        require(math.isfinite(loss))
        losses.append(loss)
        report["physical_batch"] = metrics["physical_batch"]

    if device.type == "cuda":
        torch.cuda.reset_peak_memory_stats(device)
    start = time.perf_counter()
    with register_optimizer_step_pre_hook(observe):
        result = fit(
            report["task"],
            version,
            paths,
            2,
            dest,
            progress,
            Event(),
            report["requested"],
            report["batch_size"],
            report["micro_batch"],
        )
    if device.type == "cuda":
        torch.cuda.synchronize(device)
        report["peak_tensor_bytes"] = torch.cuda.max_memory_allocated(device)
    report.update(
        fit_seconds=round(time.perf_counter() - start, 4),
        losses=losses,
        steps=result["steps"],
    )
    require(
        result["finished"]
        and len(losses) == 2
        and result["steps"] == 2 * math.ceil(4 / report["batch_size"])
    )
    report["stage"] = "weight_update"
    require(snapshots)
    p, before = snapshots[0]
    require(not torch.equal(before, p.detach().cpu()))
    report["weights_changed"] = True
    report["stage"] = "cpu_prediction"
    with Image.open(paths[4]) as image:
        prediction = predict(dest, image, 0.0)
    if report["task"] == "classification":
        scores = prediction["scores"]
        require(
            len(scores) == 2
            and math.isclose(sum(s["score"] for s in scores), 1, abs_tol=1e-5)
        )
    else:
        require(prediction["width"] == prediction["height"] == 80)
        require(all(math.isfinite(v) for b in prediction["boxes"] for v in b["xyxy"]))
    json.dumps(prediction, allow_nan=False)
    report["cpu_prediction"] = True


def check(args):
    report = {
        "os": platform.system(),
        "arch": platform.machine(),
        "python": platform.python_version(),
        "stage": "import_torch",
        "status": "failed",
    }
    if args.device:
        report["requested"] = args.device
    try:
        import torch

        report.update(
            torch=torch.__version__, cuda=torch.version.cuda, hip=torch.version.hip
        )
        if not args.probe:
            report["stage"] = "studio_devices"
            from backend.studio_devices import capabilities, local_devices

            devices = local_devices()
            if args.list:
                report["devices"] = devices
            else:
                report.update(
                    task=args.task,
                    studio_target=args.device in devices,
                    batch_size=args.batch_size or 1,
                    micro_batch=args.micro_batch or 0,
                )
                if args.device not in devices and not args.experimental:
                    report["status"] = "unavailable"
                    return report
                if args.task == "detection" and (
                    args.device == "mps"
                    or (
                        not capabilities(args.device)["detection"]
                        and not args.experimental
                    )
                ):
                    report["status"] = "unsupported"
                    return report
        if not args.list:
            report["stage"] = "device"
            device = torch.device(args.device)
            if device.type == "mps":
                device = torch.device("mps:0")
            if device.type == "cuda":
                report["model"] = torch.cuda.get_device_name(device)
            if args.probe:
                probe(torch, device, report)
            else:
                if args.task == "detection":
                    report["stage"] = "import_torchvision"
                    import torchvision

                    report["torchvision"] = torchvision.__version__
                else:
                    from importlib.metadata import PackageNotFoundError, version

                    try:
                        report["torchvision"] = version("torchvision")
                    except PackageNotFoundError:
                        report["torchvision"] = None
                with tempfile.TemporaryDirectory() as folder:
                    report["stage"] = "setup"
                    train(torch, device, report, Path(folder))
        report.update(stage="complete", status="passed")
    except Exception as exc:  # noqa: BLE001 - vendor messages can contain private paths
        report["error_type"] = type(exc).__name__
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--list", action="store_true", help="list Studio training targets"
    )
    mode.add_argument(
        "--fixture", action="store_true", help="emit portable reference JSON"
    )
    mode.add_argument("--device", help="explicit PyTorch ID such as cpu, cuda:0 or mps")
    parser.add_argument(
        "--probe", action="store_true", help="only check the reference operations"
    )
    parser.add_argument(
        "--experimental",
        action="store_true",
        help="try training on an unlisted PyTorch backend",
    )
    parser.add_argument("--task", choices=("classification", "detection"))
    parser.add_argument("--batch-size", type=int, help="images per update")
    parser.add_argument("--micro-batch", type=int, help="images per classifier pass")
    args = parser.parse_args(argv)
    if args.batch_size is not None or args.micro_batch is not None:
        size = args.batch_size if args.batch_size is not None else 1
        if args.probe or not args.device or not 1 <= size <= MAX_BATCH:
            parser.error(f"training requires a batch size from 1 to {MAX_BATCH}")
        if args.task == "detection" and args.micro_batch not in (None, 1):
            parser.error("detection uses one image per pass")
        if args.micro_batch is not None and not 1 <= args.micro_batch <= size:
            parser.error("micro-batch must be between 1 and batch size")
    if (args.task or args.experimental or args.probe) and not args.device:
        parser.error("training and probe options require --device")
    if args.probe and (args.task or args.experimental):
        parser.error("--probe runs separately from training")
    if args.device and not re.fullmatch(
        r"cpu|mps|(?!(?:cpu|mps):)[a-z][a-z0-9_]{0,23}:(?:0|[1-9][0-9]?)", args.device
    ):
        parser.error("use cpu, mps or an indexed device such as cuda:0")
    args.task = args.task or "classification"
    result = FIXTURE if args.fixture else check(args)
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0 if args.fixture or result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
