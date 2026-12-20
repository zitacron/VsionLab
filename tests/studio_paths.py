"""Additional browser coverage on an isolated loopback server with synthetic data."""

import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect
from studio_browser import StudioBrowser

from backend.studio_devices import ML_AVAILABLE

VIEWS = {
    "projects": "Projects",
    "agents": "Agents & API",
    "overview": "Dispatch labels",
    "upload": "Upload images",
    "dataset": "Dataset",
    "classes": "Classes",
    "versions": "Dataset versions",
    "models": "Train & models",
    "test": "Test & deploy",
    "settings": "Project settings",
}


def route(view):
    return "#/" + view if view in ("projects", "agents") else "#/project/1/" + view


class PathTests(StudioBrowser):
    def open_view(self, view):
        self.page.goto(self.url + "/" + route(view))
        self.check_view(view)

    def check_view(self, view):
        expect(self.loc("nav a[aria-current]")).to_have_attribute("href", route(view))
        expect(self.loc("#content h1")).to_have_text(VIEWS[view])

    def prepare(self):
        for i in (1, 2):
            self.api.put(
                f"/api/images/{i}",
                json={
                    "revision": 0,
                    "reviewed": True,
                    "labels": [i],
                    "boxes": [
                        {"class_id": i, "x": 20, "y": 10, "width": 30, "height": 40}
                    ],
                    "transcript": "City" if i == 1 else "",
                },
            ).raise_for_status()
        self.api.post(
            "/api/datasets/1/versions", json={"name": "Local version"}
        ).raise_for_status()

    def test_layout(self):
        self.prepare()
        issues = []
        for view in [*VIEWS, "editor"]:
            if view == "editor":
                self.page.goto(self.url + "/index.html?dataset=1&image=1")
                expect(self.loc("#photo")).to_be_visible()
            else:
                self.open_view(view)
            if view == "projects":
                expect(self.loc("#hardware")).to_contain_text("CPU")
            for width in (375, 768, 1440):
                self.page.set_viewport_size({"width": width, "height": 900})
                if os.getenv("QA_DIR"):
                    self.page.screenshot(
                        path=Path(os.environ["QA_DIR"]) / f"{view}-{width}.png",
                        full_page=True,
                    )
                if not self.page.evaluate(
                    "document.documentElement.scrollWidth<=innerWidth"
                ):
                    issues.append((view, width, "overflow"))
                if os.getenv("AXE"):
                    violations = self.page.evaluate(
                        "async()=> (await axe.run()).violations.map(v=>[v.id,v.nodes.map(n=>n.target.join(' '))])"
                    )
                    if violations:
                        issues.append((view, width, violations))
        self.assertFalse(self.errors)
        self.assertFalse(issues, issues)

    def test_link_pairs(self):
        """Activate every ordered pair of rendered hash links, including duplicates and loops."""
        self.prepare()
        self.open_view("projects")
        self.page.on(
            "response",
            lambda r: self.errors.append(r.status) if r.status >= 400 else None,
        )
        routes = {route(v): heading for v, heading in VIEWS.items()}
        # A version shortcut preselects that version in the same training view.
        routes["#/project/1/models/1"] = VIEWS["models"]
        # Use DOM clicks for combinations. Real pointer hits are checked separately.
        counts = self.page.evaluate(
            """async headings => {
          const links=()=>[...document.querySelectorAll('a[href^="#/"]')];
          async function go(hash, link) {
            if (!Object.hasOwn(headings,hash)) throw Error('Unexpected route '+hash);
            const prev=document.querySelector('#content h1');
            const changed=hash!==location.hash;
            if(link) link.click(); else location.hash=hash;
            if(changed) await new Promise((resolve,reject)=>{
              const observer=new MutationObserver(()=>{
                if(!prev.isConnected){clearTimeout(timeout);observer.disconnect();resolve()}
              });
              const timeout=setTimeout(()=>{observer.disconnect();reject(Error('Timeout '+hash))},5000);
              observer.observe(document.querySelector('#content'),{childList:true,subtree:true});
            });
            const heading=document.querySelector('#content h1')?.textContent;
            if(location.hash!==hash || heading!==headings[hash]) throw Error(hash+' rendered '+heading);
            if(hash.endsWith('/models/1') && document.querySelector('#version') && document.querySelector('#version').value!=='1') throw Error('Wrong version');
          }
          const counts={};
          for (const start of Object.keys(headings)) {
            await go(start);
            const first=links().map(a=>a.hash);
            let n=0;
            for(const [i,middle] of first.entries()){
              await go(start);
              await go(middle,links()[i]);
              const second=links().map(a=>a.hash);
              for (const [j,end] of second.entries()) {
                if(j){await go(start);await go(middle,links()[i])}
                await go(end,links()[j]);
                n++;
              }
            }
            counts[start]=[first.length,n];
          }
          return counts
        }""",
            routes,
        )
        print("Hash link counts (links, pairs)", counts, flush=True)
        self.assertEqual(set(counts), set(routes))
        self.assertFalse(self.errors)

    def test_pointer_links(self):
        self.prepare()
        self.page.on(
            "response",
            lambda r: self.errors.append(r.status) if r.status >= 400 else None,
        )
        links = 0
        for view in VIEWS:
            self.open_view(view)
            hrefs = self.loc("a").evaluate_all(
                "els=>els.map(a=>a.getAttribute('href'))"
            )
            self.assertEqual(
                self.loc("nav a").count(), 2 if view in ("agents", "projects") else 11
            )
            for index, href in enumerate(hrefs):
                link = self.loc("a").nth(index)
                expect(link).to_have_attribute("href", href)
                if href.startswith("#/"):
                    link.click()
                    self.check_view(
                        href.split("/")[3]
                        if href.startswith("#/project/")
                        else href[2:]
                    )
                elif href.startswith("/index.html"):
                    link.click()
                    expect(self.loc("#photo")).to_be_visible()
                    if href.split("image=")[-1]:
                        expect(self.loc("#photo")).to_have_attribute(
                            "src", "/api/images/" + href.split("image=")[-1] + "/file"
                        )
                    self.loc("#back").click()
                    self.check_view("dataset")
                elif href == "/openapi.json":
                    with self.page.expect_response(self.url + href) as response:
                        link.click()
                    self.assertIn("/api/workspace", response.value.json()["paths"])
                elif "/export" in href:
                    with self.page.expect_download() as download:
                        link.click()
                    self.assertIsNone(download.value.failure())
                else:
                    self.fail(href)
                links += 1
                self.open_view(view)
        print("Pointer links checked", links, flush=True)
        self.assertFalse(self.errors)

    def test_switch_failure(self):
        # Failed image fetch after dataset metadata must keep both selection and save target intact.
        self.api.post(
            "/api/datasets", json={"name": "Other", "classes": ["Other class"]}
        ).raise_for_status()
        png = self.api.get("/api/images/1/file").content
        self.api.post(
            "/api/datasets/2/images", files={"file": ("other.png", png)}
        ).raise_for_status()
        self.page.reload()
        expect(self.loc("#filename")).to_have_text("portland.png")
        self.page.route(
            "**/api/images/4",
            lambda r: r.fulfill(status=503, json={"detail": "Try again"}),
            times=1,
        )
        self.loc("#sets").select_option("2")
        expect(self.loc("#message")).to_have_text("Try again")
        expect(self.loc("#sets")).to_have_value("1")
        self.loc("#tags").click()
        self.loc("#labels button").first.click()
        expect(self.loc("#state")).to_have_text("Saved")
        self.loc("#sets").select_option("2")
        expect(self.loc("#filename")).to_have_text("other.png")
        self.assertEqual(self.api.get("/api/images/1").json()["labels"], [1])
        self.assertEqual(self.api.get("/api/images/4").json()["labels"], [])
        self.assertFalse(self.errors)

    def test_history_and_dialog(self):
        self.open_view("dataset")
        self.loc('nav a[href$="/classes"]').click()
        self.check_view("classes")
        self.loc("#add").click()
        self.loc("#dialogForm input").fill("Unsaved")
        self.page.go_back()
        self.check_view("dataset")
        expect(self.loc("#modal")).to_be_hidden()
        self.page.go_forward()
        self.check_view("classes")
        expect(self.loc("#content")).not_to_contain_text("Unsaved")
        self.assertFalse(self.errors)

    def test_filters_and_forms(self):
        self.prepare()
        loc = self.loc
        self.open_view("dataset")
        for status, count in [
            ("Pending", 1),
            ("Reviewed", 2),
            ("With text", 1),
            ("Without labels", 1),
            ("All images", 3),
        ]:
            loc("#status").select_option(status)
            expect(loc(".thumb")).to_have_count(count)
        loc("#classFilter").select_option("2")
        expect(loc(".thumb")).to_have_text("denver.png1100 × 760 · 1 boxReviewed")
        loc("#query").fill("unknown")
        expect(loc(".thumb")).to_have_count(0)
        loc("#query").fill("")
        self.open_view("classes")
        loc("#add").click()
        loc("#cancel").click()
        loc("#add").click()
        loc("#dialogForm input").fill("Destination")
        loc("#dialogForm .primary").click()
        expect(loc("#error")).to_contain_text("already exists")
        loc("#dialogForm input").fill("Location")
        loc("#dialogForm .primary").click()
        expect(loc("#content")).to_contain_text("Location")
        self.open_view("versions")
        loc("#generate").click()
        loc('[name="test"]').fill("80")
        loc("#dialogForm .primary").click()
        expect(loc("#error")).to_contain_text("training")
        loc('[name="test"]').fill("0")
        loc('[name="mirror"]').check()
        loc("#dialogForm .primary").click()
        expect(loc("#content")).to_contain_text("mirrored")
        self.open_view("settings")
        loc('#settings [name="name"]').fill("  ")
        loc("#settings button").click()
        expect(loc("#toast")).to_be_visible()
        self.assertEqual(
            self.api.get("/api/datasets/1").json()["name"], "Dispatch labels"
        )
        self.assertFalse(self.errors)

    def test_editor_buttons(self):
        loc = self.loc
        for start in ["objects", "tags", "ocr"]:
            for end in ["objects", "tags", "ocr"]:
                loc("#" + start).click()
                loc("#" + end).click()
                expect(loc("#" + end)).to_have_attribute("aria-pressed", "true")
        for start in ["pointer", "box", "pan"]:
            for end in ["pointer", "box", "pan"]:
                loc("#" + start).click()
                loc("#" + end).click()
                expect(loc("#stage")).to_have_attribute("data-tool", end)
        for trigger, dismiss in [
            ("keys", "closeKeys"),
            ("agents", "close"),
            ("export", "closeFormats"),
            ("create", "cancel"),
            ("newClass", "cancel"),
        ]:
            loc("#" + trigger).click()
            expect(loc("dialog[open]")).to_have_count(1)
            loc("#" + dismiss).click()
            expect(loc("dialog[open]")).to_have_count(0)
        loc("#collapse").click()
        loc("#expand").click()
        loc("#box").click()
        self.swipe(self.point(0.35, 0.2), self.point(0.5, 0.5))
        loc("#cancelPick").click()
        expect(loc(".rect")).to_have_count(0)
        loc("#search").fill("zone")
        loc("#labels button").click()
        self.swipe(self.point(0.25, 0.23), self.point(0.5, 0.53))
        expect(loc(".rect span")).to_have_text("Zone")
        loc("#undo").click()
        expect(loc(".rect")).to_have_count(0)
        loc("#redo").click()
        loc("#visibility").click()
        expect(loc(".rect")).to_be_hidden()
        loc("#visibility").click()
        loc("#pointer").click()
        loc(".rect span").click()
        loc("#choices button").first.click()
        expect(loc(".rect span")).to_have_text("Destination")
        loc("#regions input").fill("sample")
        loc("#next").click()
        expect(loc("#filename")).to_have_text("denver.png")
        loc("#repeat").click()
        expect(loc(".rect")).to_have_count(1)
        loc("#prev").click()
        expect(loc("#filename")).to_have_text("portland.png")
        self.assertEqual(self.api.get("/api/images/2").json()["boxes"][0]["text"], "")
        self.assertEqual(
            self.api.get("/api/images/1").json()["boxes"][0]["text"], "sample"
        )
        for name in ("plus", "minus", "actual", "fit"):
            loc("#" + name).click()
        loc("#pan").click()
        before = self.point(0.5, 0.5)
        self.swipe(before, (before[0] + 32, before[1] + 21))
        self.assertAlmostEqual(self.point(0.5, 0.5)[0], before[0] + 32, delta=2)
        loc("#fit").click()
        loc("#pointer").click()
        loc(".rect").click()
        loc("#remove").click()
        expect(loc(".rect")).to_have_count(0)
        loc("#done").click()
        expect(loc("#filename")).to_have_text("denver.png")
        self.assertTrue(self.api.get("/api/images/1").json()["reviewed"])
        self.assertFalse(self.errors)

    @unittest.skipUnless(ML_AVAILABLE, "Requires CPU packages")
    def test_training_controls(self):
        from backend import studio_ml

        self.prepare()
        loc = self.loc
        self.open_view("models")
        loc("#epochs").fill("3")
        loc("#task").select_option("classification")
        loc("#batchSize").fill("2")
        loc("#microBatch").select_option("1")
        original = studio_ml.example
        for action, expected in [("pause", "paused"), ("stop", "stopped early")]:
            inside, release = threading.Event(), threading.Event()

            def delayed(*args, inside=inside, release=release):
                inside.set()
                release.wait(timeout=15)
                return original(*args)

            with patch.object(studio_ml, "example", delayed):
                try:
                    loc(
                        "#train" if action == "pause" else '[data-action="resume"]'
                    ).click()
                    self.assertTrue(inside.wait(10))
                    loc(f'[data-action="{action}"]').click()
                    expect(loc("#toast")).to_be_visible()
                finally:
                    release.set()
                expect(loc("#runs .badge")).to_have_text(expected, timeout=15000)
                self.open_view("projects")
                expect(loc(".jobLink")).to_contain_text(
                    "paused" if action == "pause" else "stopped"
                )
                loc(".jobLink").click()
                self.check_view("models")
        expect(loc("#runs")).to_contain_text("Batch 2")
        with self.page.expect_download() as dl:
            loc("#runs a").filter(has_text="Download weights").click()
        self.assertIsNone(dl.value.failure())
        loc("#runs .primary").click()
        self.check_view("test")
        expect(loc("#model")).to_have_value("1")
        loc('nav a[href$="/models"]').click()
        self.check_view("models")
        loc('[data-action="resume"]').click()
        expect(loc("#runs .badge")).to_have_text("completed", timeout=15000)
        self.open_view("projects")
        expect(loc(".jobLink")).to_contain_text("completed")
        expect(loc("#hardware")).to_contain_text("CPU")
        if os.getenv("QA_DIR"):
            self.page.screenshot(
                path=Path(os.environ["QA_DIR"]) / "dashboard.png", full_page=True
            )
        loc(".jobLink").click()
        self.check_view("models")
        self.page.once("dialog", lambda d: d.dismiss())
        loc('[data-action="delete"]').click()
        expect(loc("[data-run]")).to_have_count(1)
        self.page.once("dialog", lambda d: d.accept())
        loc('[data-action="delete"]').click()
        expect(loc("[data-run]")).to_have_count(0)
        self.assertEqual(len(self.api.get("/api/datasets/1/versions").json()), 1)
        self.assertFalse(self.errors)

    @unittest.skipUnless(ML_AVAILABLE, "Requires CPU packages")
    def test_worker_process(self):
        self.prepare()
        with tempfile.TemporaryDirectory() as root:
            pairing = Path(root) / "worker.vsion-pair"
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "backend.studio_worker",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    "0",
                    "--pair-file",
                    str(pairing),
                ],
                stdout=subprocess.DEVNULL,
            )
            try:
                deadline = time.monotonic() + 40
                while (
                    not pairing.exists()
                    and time.monotonic() < deadline
                    and process.poll() is None
                ):
                    time.sleep(0.1)
                self.assertTrue(pairing.exists())
                self.open_view("models")
                loc = self.loc
                loc("summary").click()
                loc("#pair").set_input_files(pairing)
                expect(loc("#boundary")).to_contain_text(
                    "selected worker", timeout=10000
                )
                loc("#epochs").fill("1")
                loc("#batchSize").fill("2")
                self.page.once("dialog", lambda d: d.dismiss())
                loc("#train").click()
                expect(loc("[data-run]")).to_have_count(0)
                self.page.once("dialog", lambda d: d.accept())
                loc("#train").click()
                expect(loc("#runs .badge")).to_have_text("completed", timeout=60000)
                self.assertTrue(
                    self.api.get("/api/datasets/1/models")
                    .json()[0]["metrics"]["target"]
                    .startswith("lan:")
                )
                loc("#forget").click()
                expect(loc("#forget")).to_be_hidden()
                self.assertFalse(self.errors)
            finally:
                process.terminate()
                process.wait(timeout=10)
