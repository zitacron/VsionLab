"""Optional offline training and prediction. Loaded only for model work."""

import math
import random
from functools import lru_cache

import torch
from PIL import Image, ImageOps
from torch import nn

from backend.studio_versions import samples

torch.set_num_threads(min(torch.get_num_threads(), 2))


def network(task, count):
    if task == "detection":
        from torchvision.models.detection import fasterrcnn_mobilenet_v3_large_320_fpn

        return fasterrcnn_mobilenet_v3_large_320_fpn(
            weights=None,
            weights_backbone=None,
            num_classes=count + 1,
            box_detections_per_img=100,
        )
    return nn.Sequential(
        nn.Conv2d(3, 16, 3, padding=1),
        nn.ReLU(),
        nn.MaxPool2d(2),
        nn.Conv2d(16, 32, 3, padding=1),
        nn.ReLU(),
        nn.MaxPool2d(2),
        nn.Conv2d(32, 48, 3, padding=1),
        nn.ReLU(),
        nn.AdaptiveAvgPool2d(2),
        nn.Flatten(),
        nn.Linear(192, count),
    )


def pixels(image, task):
    if task == "classification":
        rgb = image.convert("RGB").resize((64, 64))
        data = torch.frombuffer(bytearray(rgb.tobytes()), dtype=torch.uint8)
        return (
            data.view(64, 64, 3)
            .permute(2, 0, 1)
            .contiguous()
            .float()
            .div_(255)
            .unsqueeze(0)
        )
    from torchvision.transforms.functional import to_tensor

    return [to_tensor(image)]


def read_pixels(path, flip, task):
    with Image.open(path) as img:
        return pixels(ImageOps.mirror(img) if flip else img, task)


def example(row, flip, paths, task, ids, device, read=read_pixels):
    x = read(paths[row["id"]], flip, task)
    if task == "classification":
        return x.to(device), torch.tensor([ids.index(row["labels"][0])], device=device)
    boxes = row["boxes"]
    return [x[0].to(device)], [
        {
            "boxes": torch.tensor(
                [
                    [b["x"], b["y"], b["x"] + b["width"], b["y"] + b["height"]]
                    for b in boxes
                ],
                dtype=torch.float32,
                device=device,
            ).reshape(-1, 4),
            "labels": torch.tensor(
                [1 + ids.index(b["class_id"]) for b in boxes],
                dtype=torch.long,
                device=device,
            ),
        }
    ]


@torch.inference_mode()
def evaluate(model, rows, paths, task, ids, cancel, device, read):
    model.eval()
    correct = predicted = actual = 0
    for row in rows:
        if cancel.is_set():
            return {}
        x, y = example(row, False, paths, task, ids, device, read)
        if task == "classification":
            correct += int(model(x).argmax() == y[0])
        else:
            from torchvision.ops import box_iou

            target = y[0]
            result = model(x)[0]
            keep = result["scores"] >= 0.5
            overlap = box_iou(result["boxes"][keep], target["boxes"])
            actual += len(target["labels"])
            predicted += int(keep.sum())
            for scores, label in zip(overlap, result["labels"][keep], strict=True):
                scores[target["labels"] != label] = 0
                if scores.numel() and scores.max() >= 0.5:
                    correct += 1
                    overlap[:, scores.argmax()] = 0
    if task == "classification":
        return {"accuracy": correct / len(rows)}
    return {
        "precision": correct / predicted if predicted else None,
        "recall": correct / actual if actual else None,
    }


def backward(model, group, limit, paths, task, ids, device, read):
    """Weight every image equally, including a shorter final microbatch."""
    total = 0.0
    for start in range(0, len(group), limit):
        chunk = group[start : start + limit]
        if task == "classification":
            pairs = [
                example(row, flip, paths, task, ids, "cpu", read) for row, flip in chunk
            ]
            x, y = (
                pairs[0]
                if len(chunk) == 1
                else (
                    torch.cat([a for a, _ in pairs]),
                    torch.cat([b for _, b in pairs]),
                )
            )
            loss = nn.functional.cross_entropy(model(x.to(device)), y.to(device))
        else:
            row, flip = chunk[0]
            x, y = example(row, flip, paths, task, ids, device)
            loss = sum(model(x, y).values())
        if len(chunk) == len(group):
            total = loss.detach() * len(chunk) if len(chunk) > 1 else loss.detach()
            loss.backward()
        else:
            total = total + loss.detach() * len(chunk)
            (loss * (len(chunk) / len(group))).backward()
    value = total.item()
    if not math.isfinite(value):
        raise ValueError("Non-finite loss")
    return value


def fit(
    task,
    version,
    paths,
    epochs,
    dest,
    report,
    cancel,
    device="cpu",
    batch_size=1,
    micro_batch=0,
):
    """Keep the next example index even if the stop arrives during an epoch."""
    info = version.info
    train = list(
        samples([r for r in version.rows if r["split"] == "train"], info["mirror"])
    )
    val = [r for r in version.rows if r["split"] == "val"]
    # Only cache fixed-size classifier inputs, at most 12 MiB per active run.
    read = (
        lru_cache(maxsize=256)(read_pixels) if task == "classification" else read_pixels
    )
    limit = (
        min(micro_batch or batch_size, len(train)) if task == "classification" else 1
    )
    if not train or not 1 <= limit <= batch_size:
        raise ValueError("Invalid training or batch size")
    updates = math.ceil(len(train) / batch_size)
    seed = info["seed"]
    torch.random.default_generator.manual_seed(seed)
    if device.startswith("cuda:"):
        with torch.cuda.device(device):
            torch.cuda.manual_seed(seed)
    elif device == "mps":
        torch.mps.manual_seed(seed)
    used = {
        label
        for r in version.rows
        for label in (
            r["labels"]
            if task == "classification"
            else [b["class_id"] for b in r["boxes"]]
        )
    }
    classes = [c for c in info["classes"] if c["id"] in used]
    ids = [c["id"] for c in classes]
    model = network(task, len(ids)).to(device)
    expected = torch.device("mps:0" if device == "mps" else device)
    if next(model.parameters()).device != expected:
        raise RuntimeError("Model is not on the selected device")
    # Tiny CNN has no stochastic device ops. Initialization and shuffling use host seeds.
    experimental = device not in ("cpu", "mps") and not device.startswith("cuda:")
    optimizer = torch.optim.AdamW(
        model.parameters(),
        lr=0.001 if task == "classification" else 0.0001,
        foreach=False if experimental else None,
    )
    resume = dest.with_suffix(".resume")
    start = offset = 0
    total = 0.0
    if resume.exists():
        state = torch.load(resume, map_location="cpu", weights_only=True)
        if (state["task"], state["version"], state["classes"]) != (
            task,
            version.id,
            classes,
        ):
            raise ValueError("Checkpoint does not match the run.")
        if state.get("batch_size", 1) != batch_size:
            raise ValueError("Checkpoint batch size changed.")
        if device == state["device"]:
            limit = min(limit, state.get("physical_batch", limit))
        model.load_state_dict(state["state_dict"])
        optimizer.load_state_dict(state["optimizer"])
        start, offset, total = state["epoch"], state["offset"], state["total"]
        torch.set_rng_state(state["rng"])
        if device == state["device"]:
            if device.startswith("cuda:"):
                torch.cuda.set_rng_state(state["device_rng"], device)
            elif device == "mps":
                torch.mps.set_rng_state(state["device_rng"])
        del state

    def save(epoch, index, loss_sum, finished):
        steps = epoch * updates + math.ceil(index / batch_size)
        if steps:
            weights = {
                "state_dict": model.state_dict(),
                "task": task,
                "classes": classes,
                "version": version.id,
            }
            if experimental:
                weights["state_dict"] = {
                    k: v.cpu() for k, v in weights["state_dict"].items()
                }
            if not finished:
                optimizer_state = optimizer.state_dict()
                if experimental:
                    for key, values in optimizer_state["state"].items():
                        optimizer_state["state"][key] = {
                            k: v.cpu() if torch.is_tensor(v) else v
                            for k, v in values.items()
                        }
                rng = None
                if device.startswith("cuda:"):
                    rng = torch.cuda.get_rng_state(device)
                elif device == "mps":
                    rng = torch.mps.get_rng_state()
                atomic_save(
                    {
                        **weights,
                        "epoch": epoch,
                        "offset": index,
                        "batch_size": batch_size,
                        "physical_batch": limit,
                        "total": loss_sum,
                        "optimizer": optimizer_state,
                        "rng": torch.get_rng_state(),
                        "device": device,
                        "device_rng": rng,
                    },
                    resume,
                )
            atomic_save(weights, dest)
        return {"steps": steps, "finished": finished}

    for epoch in range(start, epochs):
        model.train()
        order = list(train)
        random.Random(seed + epoch).shuffle(order)
        for index in range(offset, len(order), batch_size):
            if cancel.is_set():
                return save(epoch, index, total, False)
            group = order[index : index + batch_size]
            while True:
                optimizer.zero_grad(set_to_none=True)
                try:
                    value = backward(
                        model, group, limit, paths, task, ids, device, read
                    )
                    break
                except torch.OutOfMemoryError:
                    if min(limit, len(group)) == 1:
                        raise
                    # Retry only before the optimizer has mutated any state.
                    limit = min(limit, len(group)) // 2
            optimizer.step()
            total += value
        metrics = (
            evaluate(model, val, paths, task, ids, cancel, device, read) if val else {}
        )
        metrics["physical_batch"] = limit
        if cancel.is_set():
            return save(epoch, len(order), total, False)
        report(epoch + 1, total / len(order), metrics)
        offset, total = 0, 0.0
    return save(epochs, 0, 0.0, True)


def atomic_save(state, path):
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        torch.save(state, tmp)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


@torch.inference_mode()
def predict(path, image, threshold):
    checkpoint = torch.load(path, map_location="cpu", weights_only=True)
    classes = checkpoint["classes"]
    task = checkpoint["task"]
    model = network(task, len(classes))
    model.load_state_dict(checkpoint["state_dict"])
    result = model.eval()(pixels(image, task))[0]
    if task == "classification":
        scores = result.softmax(0).tolist()
        return {
            "scores": sorted(
                [
                    {"name": c["name"], "score": s}
                    for c, s in zip(classes, scores, strict=True)
                ],
                key=lambda item: -item["score"],
            )
        }
    return {
        "width": image.width,
        "height": image.height,
        "boxes": [
            {
                "name": classes[int(label) - 1]["name"],
                "score": float(score),
                "xyxy": box.tolist(),
            }
            for box, label, score in zip(
                result["boxes"], result["labels"], result["scores"], strict=True
            )
            if score >= threshold
        ],
    }
