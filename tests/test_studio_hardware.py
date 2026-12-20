import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import find_spec
from unittest.mock import patch

from backend import studio_hardware as hardware


def run(*args):
    with redirect_stdout(io.StringIO()) as out:
        status = hardware.main(args)
    return status, json.loads(out.getvalue())


class Hardware(unittest.TestCase):
    def test_fixture_needs_no_torch(self):
        with patch.dict("sys.modules", {"torch": None}):
            status, fixture = run("--fixture")
            self.assertEqual(status, 0)
            self.assertEqual(fixture["expected"]["weight_gradient"], 0.75)
            status, result = run("--device", "cpu", "--probe")
            self.assertEqual(status, 1)
            self.assertEqual(result["stage"], "import_torch")

    def test_invalid_requests(self):
        for args in [
            [],
            ["--device", "cuda"],
            ["--device", "mps:1", "--probe"],
            ["--device", "cpu", "--task", "detection", "--probe"],
            ["--list", "--experimental"],
        ]:
            with (
                self.subTest(args=args),
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as exc,
            ):
                hardware.main(args)
            self.assertEqual(exc.exception.code, 2)


@unittest.skipUnless(find_spec("torch"), "requires PyTorch")
class TorchChecks(unittest.TestCase):
    def test_cpu_probe(self):
        status, result = run("--device", "cpu", "--probe")
        self.assertEqual(status, 0, result)
        self.assertTrue(result["forward"])
        self.assertTrue(result["backward"])
        self.assertEqual(result["updated_weight"], 1.8125)

    def test_inventory_and_rejected_targets(self):
        devices = {"cpu": "CPU", "mps": "Apple GPU"}
        with (
            patch("backend.studio_devices.local_devices", return_value=devices),
            patch.object(hardware, "train") as train,
        ):
            self.assertEqual(run("--list")[1]["devices"], devices)
            status, result = run("--device", "cuda:1")
            self.assertEqual(status, 1)
            self.assertEqual(result["requested"], "cuda:1")
            self.assertEqual(result["status"], "unavailable")
            status, result = run("--device", "mps", "--task", "detection")
            self.assertEqual(status, 1)
            self.assertEqual(result["status"], "unsupported")
            train.assert_not_called()

    def test_unregistered_device_has_no_fallback(self):
        for option in ("--probe", "--experimental"):
            with patch(
                "backend.studio_devices.local_devices", return_value={"cpu": "CPU"}
            ):
                status, result = run("--device", "unknownchip:0", option)
            self.assertEqual(status, 1)
            self.assertEqual(result["stage"], "device")
            self.assertNotIn("observed", result)

    def test_failure_does_not_echo_driver_messages(self):
        with patch.object(
            hardware, "probe", side_effect=RuntimeError("/private/vendor.log")
        ):
            status, result = run("--device", "cpu", "--probe")
        self.assertEqual(status, 1)
        self.assertEqual(result["error_type"], "RuntimeError")
        self.assertNotIn("private", json.dumps(result))

    def test_train_cpu(self):
        with patch("backend.studio_devices.local_devices", return_value={"cpu": "CPU"}):
            status, result = run("--device", "cpu")
        self.assertEqual(status, 0, result)
        self.assertTrue(result["studio_target"])
        self.assertEqual(result["observed"], "cpu")
        self.assertEqual(result["steps"], 8)
        self.assertEqual(len(result["losses"]), 2)
        self.assertTrue(result["weights_changed"])
        self.assertTrue(result["cpu_prediction"])

    def test_registered_backend_survives_broken_driver(self):
        from types import SimpleNamespace

        import torch

        from backend.studio_devices import capabilities, local_devices

        vendor = SimpleNamespace(is_available=lambda: True, device_count=lambda: 2)
        accelerator = SimpleNamespace(
            current_accelerator=lambda: SimpleNamespace(type="vendor")
        )
        with (
            patch.object(torch, "accelerator", accelerator, create=True),
            patch.object(torch, "vendor", vendor, create=True),
            patch.object(torch.cuda, "is_available", side_effect=RuntimeError),
        ):
            devices = local_devices()
        self.assertIn("cpu", devices)
        self.assertIn("experimental", devices["vendor:1"])
        self.assertFalse(capabilities("vendor:0")["detection"])

    def test_classifier_without_torchvision(self):
        if "torchvision" in sys.modules:
            self.addCleanup(
                sys.modules.__setitem__, "torchvision", sys.modules["torchvision"]
            )
        else:
            self.addCleanup(sys.modules.pop, "torchvision", None)
        sys.modules["torchvision"] = None
        with patch("backend.studio_devices.DETECTION_AVAILABLE", False):
            status, result = run(
                "--device", "cpu", "--batch-size", "3", "--micro-batch", "2"
            )
            self.assertEqual(status, 0, result)
            self.assertEqual(result["steps"], 4)
            self.assertEqual(result["physical_batch"], 2)
            self.assertEqual(
                run("--device", "cpu", "--task", "detection")[1]["status"],
                "unsupported",
            )

    def test_memory_retry_discards_partial_gradients(self):
        import tempfile
        import threading
        from pathlib import Path

        import torch

        from backend import studio_ml

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            version, paths = hardware.dataset(root)

            def train(limit):
                dest = root / "weights.pt"
                history = []
                result = studio_ml.fit(
                    "classification",
                    version,
                    paths,
                    2,
                    dest,
                    lambda *args: history.append(args),
                    threading.Event(),
                    batch_size=4,
                    micro_batch=limit,
                )
                self.assertEqual(result["steps"], 2)
                return torch.load(dest, weights_only=True)["state_dict"], history

            expected, log = train(1)
            whole, full = train(4)
            split, uneven = train(3)
            self.assertAlmostEqual(full[-1][1], uneven[-1][1], places=6)
            for name, t in whole.items():
                torch.testing.assert_close(t, split[name], atol=2e-6, rtol=1e-4)

            original = studio_ml.example
            calls = 0

            def fail_once(*args):
                nonlocal calls
                calls += 1
                if calls == 3:
                    raise torch.OutOfMemoryError
                return original(*args)

            with patch.object(studio_ml, "example", fail_once):
                retried, history = train(2)
            self.assertEqual(history, log)
            for name, t in expected.items():
                self.assertTrue(torch.equal(t, retried[name]))
            with (
                patch.object(studio_ml, "example", side_effect=torch.OutOfMemoryError),
                self.assertRaises(torch.OutOfMemoryError),
            ):
                train(1)
