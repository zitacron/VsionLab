import io
import json
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from backend.studio import create_app
from backend.studio_devices import DETECTION_AVAILABLE, ML_AVAILABLE


class Workspace(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.api = self.enterContext(
            TestClient(create_app(root.name), headers={"X-Studio": "1"})
        )
        self.key = self.api.post(
            "/api/datasets", json={"name": "Colors", "classes": ["Red", "Blue"]}
        ).json()["id"]
        self.path = f"/api/datasets/{self.key}"
        self.examples = []
        for i in range(6):
            out = io.BytesIO()
            Image.new("RGB", (100, 80), ("red", "blue")[i % 2]).save(out, format="PNG")
            self.png = out.getvalue()
            k = self.api.post(
                self.path + "/images", files={"file": ("color.png", self.png)}
            ).json()["id"]
            self.examples.append(k)
            self.api.put(
                f"/api/images/{k}",
                json={
                    "revision": 0,
                    "reviewed": True,
                    "labels": [1 + i % 2],
                    "boxes": [
                        {
                            "class_id": 1 + i % 2,
                            "width": 40,
                            "height": 40,
                            "x": 10,
                            "y": 15,
                        }
                    ],
                },
            ).raise_for_status()
        self.version = (
            self.api.post(
                self.path + "/versions",
                json={"name": "First", "test": 20, "mirror": True},
            )
            .raise_for_status()
            .json()
        )
        self.url = f"/api/versions/{self.version['id']}"

    def await_run(self, key):
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            run = next(
                m for m in self.api.get(self.path + "/models").json() if m["id"] == key
            )
            if run["status"] != "training":
                return run
            time.sleep(0.05)
        self.fail("Run still active")

    def start(self, target="cpu", **options):
        return (
            self.api.post(
                self.url + "/train",
                json={
                    "target": target,
                    "task": "classification",
                    "epochs": 2,
                    **options,
                },
            )
            .raise_for_status()
            .json()["id"]
        )

    def interrupt(self, keep, **options):
        from backend import studio_ml

        inside = threading.Event()
        release = threading.Event()
        example = studio_ml.example

        def blocked(*args):
            inside.set()
            release.wait(timeout=20)
            return example(*args)

        with patch.object(studio_ml, "example", blocked):
            key = self.start(**options)
            try:
                self.assertTrue(inside.wait(15))
                self.assertEqual(self.api.delete(f"/api/models/{key}").status_code, 409)
                self.api.post(
                    f"/api/models/{key}/stop", params={"keep": keep}
                ).raise_for_status()
            finally:
                release.set()
            result = self.await_run(key)
        self.assertEqual(result["status"], "stopped" if keep else "paused", result)
        self.assertEqual(result["metrics"]["steps"], 1)
        return key

    @unittest.skipUnless(ML_AVAILABLE, "Requires CPU packages")
    def test_resume_and_delete(self):
        import torch

        self.assertEqual(
            self.api.post(
                self.url + "/train",
                json={"target": "cuda:999", "task": "classification"},
            ).status_code,
            422,
        )
        original = self.start()
        self.assertEqual(self.await_run(original)["status"], "completed")

        def weights(key):
            r = self.api.get(f"/api/models/{key}/weights").raise_for_status()
            return torch.load(
                io.BytesIO(r.content), weights_only=True, map_location="cpu"
            )["state_dict"]

        expected = weights(original)
        for keep in (False, True):
            key = self.interrupt(keep)
            path = f"/api/models/{key}"
            if keep:
                result = self.api.post(
                    path + "/predict", files={"file": ("test.png", self.png)}
                ).raise_for_status()
                self.assertIn("scores", result.json())
                self.assertTrue(weights(key))
            else:
                self.assertEqual(self.api.get(path + "/weights").status_code, 404)
            self.api.post(path + "/resume", json={"target": "cpu"}).raise_for_status()
            self.assertEqual(self.await_run(key)["status"], "completed")
            actual = weights(key)
            for name, tensor in expected.items():
                self.assertTrue(torch.equal(tensor, actual[name]), name)
            self.api.delete(path).raise_for_status()
            self.assertEqual(self.api.get(path + "/weights").status_code, 404)
            self.assertEqual(
                self.api.get(self.path + "/models").json()[0]["id"], original
            )
            self.assertEqual(len(self.api.get(self.path + "/versions").json()), 1)
        self.assertTrue(weights(original))

    @unittest.skipUnless(ML_AVAILABLE, "Requires CPU packages")
    def test_batch_resume(self):
        import torch

        for bad in ({"batch_size": 65}, {"batch_size": 2, "micro_batch": 3}):
            self.assertEqual(
                self.api.post(
                    self.url + "/train", json={"task": "classification", **bad}
                ).status_code,
                422,
            )
        opts = {"batch_size": 3, "micro_batch": 2}
        original = self.start(**opts)
        self.assertEqual(self.await_run(original)["metrics"]["steps"], 4)
        key = self.interrupt(True, **opts)
        self.api.post(
            f"/api/models/{key}/resume", json={"target": "cpu"}
        ).raise_for_status()
        resumed = self.await_run(key)
        self.assertEqual(resumed["status"], "completed")
        self.assertEqual(resumed["batch_size"], 3)
        self.assertEqual(resumed["metrics"]["steps"], 4)

        def weights(k):
            data = self.api.get(f"/api/models/{k}/weights").raise_for_status().content
            return torch.load(io.BytesIO(data), weights_only=True)["state_dict"]

        expected, actual = weights(original), weights(key)
        for name, t in expected.items():
            self.assertTrue(torch.equal(t, actual[name]), name)

    @unittest.skipUnless(ML_AVAILABLE, "Requires CPU packages")
    def test_lan(self):
        from backend.studio_worker import worker

        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "test.vsion-pair"
            server = worker("127.0.0.1", 0, "cpu", file)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:

                def pair(data):
                    return self.api.post(
                        "/api/targets/pair", files={"file": ("test.vsion-pair", data)}
                    )

                config = json.loads(file.read_bytes())
                config["secret"] = "wrong"
                self.assertEqual(pair(json.dumps(config)).status_code, 422)
                target = pair(file.read_bytes()).raise_for_status().json()["target"]
                self.assertNotIn("secret", self.api.get("/api/targets").text)
                key = self.start(target, batch_size=3, micro_batch=2)
                run = self.await_run(key)
                self.assertEqual(run["metrics"]["steps"], 4)
                self.assertEqual(run["metrics"]["physical_batch"], 2)
                self.assertEqual(run["status"], "completed", run)
                self.assertEqual(run["metrics"]["target"], target)
                self.assertGreater(
                    len(self.api.get(f"/api/models/{key}/weights").content), 1000
                )
                key = self.interrupt(True)
                self.api.post(
                    f"/api/models/{key}/resume", json={"target": target}
                ).raise_for_status()
                self.assertEqual(self.await_run(key)["status"], "completed")
                self.api.delete("/api/targets/" + target).raise_for_status()
                self.assertEqual(
                    self.api.post(
                        self.url + "/train",
                        json={"target": target, "task": "classification"},
                    ).status_code,
                    422,
                )
            finally:
                server.shutdown()
                thread.join(timeout=3)

    def test_snapshot(self):
        self.assertEqual(self.version["counts"], {"train": 2, "val": 2, "test": 2})
        self.assertEqual(
            self.api.get("/api/workspace").json()["projects"][0]["reviewed"], 6
        )
        self.api.put(
            self.path, json={"name": "Renamed", "description": "Synthetic"}
        ).raise_for_status()
        self.assertEqual(self.api.get(self.path + "/library").json()["name"], "Renamed")
        self.assertEqual(
            self.api.post(
                self.path + "/versions", json={"name": "Bad", "test": 80}
            ).status_code,
            422,
        )
        self.api.put("/api/images/1", json={"revision": 1}).raise_for_status()
        for fmt in ("native", "coco", "yolo"):
            with zipfile.ZipFile(
                io.BytesIO(
                    self.api.get(self.url + "/export?fmt=" + fmt)
                    .raise_for_status()
                    .content
                )
            ) as z:
                self.assertEqual(sum(f.endswith(".png") for f in z.namelist()), 8)
                self.assertFalse(
                    any(
                        "flip" in f and "train" not in f
                        for f in z.namelist()
                        if f.endswith(".png")
                    )
                )
                if fmt == "native":
                    self.assertEqual(
                        json.loads(z.read("records/1.json"))["labels"], [1]
                    )
                if fmt == "coco":
                    self.assertEqual(
                        len(
                            json.loads(z.read("annotations/instances_train.json"))[
                                "annotations"
                            ]
                        ),
                        4,
                    )
                if fmt == "yolo":
                    self.assertEqual(
                        float(
                            z.read(
                                "labels/train/"
                                + next(
                                    f.split("/")[-1]
                                    for f in z.namelist()
                                    if f.endswith("-flip.txt")
                                )
                            ).split()[1]
                        ),
                        0.7,
                    )
        self.assertEqual(self.api.get("/api/models/1/weights").status_code, 404)

    @unittest.skipUnless(ML_AVAILABLE, "Requires optional CPU packages")
    def test_training(self):
        with patch(
            "socket.socket.connect", side_effect=AssertionError("network disabled")
        ):
            for task in (
                ("classification", "detection")
                if DETECTION_AVAILABLE
                else ("classification",)
            ):
                job = (
                    self.api.post(self.url + "/train", json={"task": task, "epochs": 1})
                    .raise_for_status()
                    .json()
                )
                deadline = time.monotonic() + 120
                while time.monotonic() < deadline:
                    model = self.api.get(self.path + "/models").json()[0]
                    if model["status"] != "training":
                        break
                    time.sleep(0.2)
                self.assertEqual(model["status"], "completed", model)
                self.assertIn("loss", model["metrics"])
                endpoint = f"/api/models/{job['id']}"
                res = (
                    self.api.post(
                        endpoint + "/predict", files={"file": ("sample.png", self.png)}
                    )
                    .raise_for_status()
                    .json()
                )
                self.assertIn("boxes" if task == "detection" else "scores", res)
                self.assertGreater(
                    len(self.api.get(endpoint + "/weights").content), 1000
                )
