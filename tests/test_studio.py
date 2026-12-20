import io
import json
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.studio import create_app
from backend.studio_demo import card, seed
from backend.studio_ocr import languages

HEADERS = {"X-Studio": "1"}


class TestStudio(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = root.name
        client = TestClient(create_app(self.root), headers=HEADERS)
        self.client = client.__enter__()
        self.addCleanup(client.__exit__, None, None, None)
        self.set_id = seed(self.client)["id"]
        self.data = self.client.get(f"/api/datasets/{self.set_id}").json()
        self.image = self.data["images"][0]["id"]
        self.path = f"/api/images/{self.image}"
        self.cid = self.data["classes"][0]["id"]
        self.edit = {
            "revision": 0,
            "labels": [self.cid],
            "boxes": [
                {
                    "class_id": self.cid,
                    "x": 4,
                    "y": 8,
                    "width": 95,
                    "height": 75,
                    "text": "Portland",
                }
            ],
            "transcript": "Portland",
            "reviewed": True,
        }

    def test_save_reopen_export(self):
        saved = self.client.put(self.path, json=self.edit).raise_for_status().json()
        self.assertEqual(saved["revision"], 1)
        with TestClient(create_app(self.root)) as reopened:
            self.assertEqual(reopened.get(self.path).json(), saved)
            archive = reopened.get(f"/api/datasets/{self.set_id}/export")
        with zipfile.ZipFile(io.BytesIO(archive.content)) as z:
            self.assertEqual(len(z.namelist()), 5)
            manifest = [
                json.loads(line) for line in z.read("annotations.jsonl").splitlines()
            ]
            self.assertEqual(manifest[0]["boxes"], self.edit["boxes"])
            self.assertEqual(manifest[0]["labels"], [self.cid])
            self.assertEqual(
                z.read(manifest[0]["file"]),
                self.client.get(self.path + "/file").content,
            )
            self.assertNotIn(self.root, str(manifest))

    def test_classifier_folders(self):
        path = f"/api/datasets/{self.set_id}"
        self.assertEqual(
            self.client.get(path + "/export?folders=true").status_code, 422
        )
        for i in range(2):
            self.client.post(
                path + "/images",
                files={
                    "file": ("sample.png", card("Test", "ID", "A", "#4056da", "01"))
                },
            ).raise_for_status()
        items = self.client.get(path).json()
        for i, image in enumerate(items["images"][:4]):
            label = items["classes"][i % 2]["id"]
            self.client.put(
                f"/api/images/{image['id']}",
                json={"revision": 0, "reviewed": True, "labels": [label]},
            ).raise_for_status()
        self.assertEqual(self.client.get(path + "/classifier").json(), {"count": 4})
        result = self.client.get(path + "/export?folders=true").raise_for_status()
        with zipfile.ZipFile(io.BytesIO(result.content)) as z:
            self.assertEqual(len(z.namelist()), 4)
            self.assertEqual(
                {name.split("/")[0] for name in z.namelist()},
                {"Destination", "Tracking ID"},
            )
        bad = self.client.post(path + "/classes", json={"name": "../outside"}).json()[
            -1
        ]
        self.client.put(
            self.path, json={"revision": 1, "reviewed": True, "labels": [bad["id"]]}
        ).raise_for_status()
        self.assertIn("reason", self.client.get(path + "/classifier").json())

    def test_stale_edit_and_foreign_class(self):
        item = self.client.post(
            "/api/datasets", json={"name": "Other", "classes": ["City"]}
        ).json()
        foreign = self.client.get("/api/datasets/" + str(item["id"])).json()["classes"][
            0
        ]["id"]
        for bad in [
            {"labels": [foreign]},
            {"boxes": [dict(self.edit["boxes"][0], class_id=foreign)]},
            {"boxes": [dict(self.edit["boxes"][0], x=1099)]},
        ]:
            self.assertEqual(
                self.client.put(self.path, json=self.edit | bad).status_code, 422
            )
        self.client.put(self.path, json=self.edit).raise_for_status()
        self.assertEqual(
            self.client.put(self.path, json={"revision": 0}).status_code, 409
        )
        self.assertEqual(self.client.get(self.path).json()["transcript"], "Portland")

    def test_browser_boundary_and_invalid_inputs(self):
        with TestClient(create_app(self.root)) as other:
            self.assertEqual(other.put(self.path, json=self.edit).status_code, 403)
            self.assertEqual(
                other.get(
                    self.path, headers={"Origin": "https://example.com"}
                ).status_code,
                403,
            )
            self.assertEqual(
                other.get(self.path, headers={"Host": "example.com"}).status_code, 400
            )
        path = f"/api/datasets/{self.set_id}/images"
        self.assertEqual(
            self.client.post(
                path, files={"file": ("invalid.png", b"garbage")}
            ).status_code,
            422,
        )
        self.assertEqual(
            self.client.post(
                "/api/datasets", json={"name": "Bad", "classes": ["X", "x"]}
            ).status_code,
            409,
        )
        data = card("A", "B", "C", "#235abb", "01")
        response = self.client.post(path, files={"file": ("../../label.png", data)})
        self.assertEqual(response.json()["name"], "label.png")

    @unittest.skipUnless("eng" in languages(), "Install Tesseract English trained data")
    def test_ocr_leaves_draft_unsaved(self):
        draft = self.client.post(self.path + "/ocr").raise_for_status().json()
        self.assertIn("Portland", draft["text"])
        self.assertTrue(all(0 <= line["confidence"] <= 100 for line in draft["lines"]))
        self.assertEqual(self.client.get(self.path).json()["revision"], 0)
        self.assertEqual(
            self.client.post(self.path + "/ocr?language=invalid").status_code, 422
        )

    def test_missing_ocr_does_not_prevent_labeling(self):
        with patch("backend.studio_ocr.languages", return_value=[]):
            self.assertEqual(self.client.post(self.path + "/ocr").status_code, 503)
        self.client.put(self.path, json=self.edit).raise_for_status()
