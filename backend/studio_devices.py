"""Studio device discovery. No driver or model imports during editor startup."""

import logging
from importlib.util import find_spec

ML_AVAILABLE = find_spec("torch") is not None
DETECTION_AVAILABLE = ML_AVAILABLE and find_spec("torchvision") is not None
MAX_BATCH = 64


def capabilities(device):
    return {
        "device": device,
        "detection": DETECTION_AVAILABLE
        and (device == "cpu" or device.startswith("cuda:")),
        "max_batch": MAX_BATCH,
    }


def local_devices():
    if not ML_AVAILABLE:
        return {}
    import torch

    devices = {"cpu": "CPU"}
    # Drivers can fail independently, including on machines with several runtimes.
    kinds = ["cuda", "mps", "xpu", "npu", "hpu", "mtia"]
    try:
        current = torch.accelerator.current_accelerator()
        if current and current.type not in (*kinds, "cpu", "meta"):
            kinds.append(current.type)
    except Exception:  # noqa: BLE001 - older builds and unavailable drivers
        logging.getLogger(__name__).debug("No generic accelerator discovery available")
    for kind in kinds:
        try:
            if kind == "mps":
                if torch.backends.mps.is_available():
                    devices["mps"] = "Apple GPU (classification)"
                continue
            backend = getattr(torch, kind, None)
            if backend is None or not backend.is_available():
                continue
            for i in range(backend.device_count()):
                key = f"{kind}:{i}"
                devices[key] = (
                    f"GPU {i}"
                    if kind == "cuda"
                    else f"{key} (experimental, classification)"
                )
                if hasattr(backend, "get_device_name"):
                    try:
                        devices[key] += f" · {backend.get_device_name(i)}"
                    except Exception:  # noqa: BLE001 - names are optional
                        logging.getLogger(__name__).debug("No device label available")
        except Exception:  # noqa: BLE001 - a broken optional backend must leave CPU usable
            logging.getLogger(__name__).debug("Optional accelerator discovery failed")
    return devices
