"""Optional end-to-end test. Run from the repository root with Playwright installed."""

import os
import socket
import tempfile
import threading
import time
import unittest
from urllib.parse import urlparse

import httpx
import uvicorn
from playwright.sync_api import expect, sync_playwright

from backend.studio import create_app
from backend.studio_demo import seed
from backend.studio_ocr import languages


class StudioBrowser(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(
            uvicorn.Config(create_app(temp.name), log_level="error", ws="none")
        )
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        thread.start()

        def close():
            server.should_exit = True
            thread.join(timeout=5)
            sock.close()

        self.addCleanup(close)
        deadline = time.monotonic() + 30
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(server.started, "Temporary Studio server did not start")
        self.api = httpx.Client(
            base_url=self.url, trust_env=False, headers={"X-Studio": "1"}
        )
        self.addCleanup(self.api.close)
        seed(self.api)
        p = sync_playwright().start()
        self.addCleanup(p.stop)
        browser = p.chromium.launch(
            executable_path=os.getenv("CHROMIUM"), headless=True, args=["--disable-gpu"]
        )
        self.addCleanup(browser.close)
        self.page = browser.new_page(viewport={"width": 1440, "height": 910})
        self.errors = []
        self.page.on("pageerror", lambda err: self.errors.append(str(err)))
        self.page.on(
            "request",
            lambda r: (
                self.errors.append("Unexpected host")
                if urlparse(r.url).hostname not in (None, "127.0.0.1")
                else None
            ),
        )
        if os.getenv("AXE"):
            self.page.add_init_script(path=os.environ["AXE"])
        self.page.set_default_timeout(4000)
        self.page.goto(self.url + "/index.html")
        self.loc = self.page.locator
        expect(self.loc("#photo")).to_be_visible()

    def swipe(self, a, b):
        mouse = self.page.mouse
        mouse.move(*a)
        mouse.down()
        mouse.move(*b, steps=8)
        mouse.up()

    def point(self, x, y):
        area = self.loc("#paper").bounding_box()
        return area["x"] + area["width"] * x, area["y"] + area["height"] * y


class ManualTest(StudioBrowser):
    def test_workspace(self):
        page, loc = self.page, self.loc
        page.goto(self.url)
        expect(loc("h1")).to_have_text("Projects")
        loc("#projects a").first.click()
        expect(loc("h1")).to_have_text("Dispatch labels")
        for width in (390, 920, 1400):
            page.set_viewport_size({"width": width, "height": 900})
            self.assertTrue(
                page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            )
            if os.getenv("QA_DIR"):
                page.screenshot(
                    path=os.path.join(os.environ["QA_DIR"], f"project-{width}.png")
                )
        if os.getenv("AXE"):
            self.assertEqual(
                page.evaluate(
                    "async()=> (await axe.run()).violations.map(v=>[v.id,v.nodes.map(n=>n.target)])"
                ),
                [],
            )
        loc(".thumb").first.click()
        expect(loc("#filename")).to_have_text("brooklyn.png")
        loc("#back").click()
        expect(loc("h1")).to_have_text("Dataset")
        loc("#query").fill("den")
        expect(loc(".thumb")).to_have_count(1)
        loc('nav a[href="#/projects"]').click()
        loc("#new").click()
        loc('[name="name"]').fill("Local test")
        loc('[name="classes"]').fill("First, Second")
        loc("#dialogForm .primary").click()
        expect(loc("h1")).to_have_text("Upload images")
        files = [
            {
                "name": f"item-{i}.png",
                "mimeType": "image/png",
                "buffer": self.api.get(f"/api/images/{i}/file").content,
            }
            for i in (1, 2)
        ]
        loc("#files").set_input_files(files)
        expect(loc("#importState")).to_contain_text("2 imported")
        loc("#importState .primary").click()
        expect(loc("#filename")).to_have_text("item-1.png")
        loc("#tags").click()
        page.keyboard.press("1")
        page.keyboard.press("Enter")
        expect(loc("#filename")).to_have_text("item-2.png")
        page.keyboard.press("2")
        page.keyboard.press("Enter")
        expect(loc("#total")).to_have_text("2 / 2")
        page.reload()
        expect(loc("#filename")).to_have_text("item-2.png")
        loc("#back").click()
        loc("nav a").filter(has_text="Versions").click()
        loc("#generate").click()
        loc("#dialogForm .primary").click()
        with page.expect_download() as download:
            page.get_by_text("Full archive").click()
        self.assertIsNone(download.value.failure())
        page.get_by_text("Train model", exact=True).click()
        expect(loc("#runs")).to_be_visible()
        if self.api.get("/api/workspace").json()["ml"]:
            loc("#epochs").fill("1")
            loc("#train").click()
            expect(loc("#runs")).to_contain_text("completed", timeout=90000)
            loc("#runs .primary").click()
            loc("#sample").set_input_files(files[0])
            loc("#predict").click()
            expect(loc("#output canvas")).to_be_visible(timeout=30000)
            expect(loc("#output")).to_contain_text("First")
        loc("nav a").filter(has_text="Project settings").click()
        loc('#settings [name="name"]').fill("Renamed")
        loc("#settings .primary").click()
        expect(loc("#crumb")).to_contain_text("Renamed")
        loc("nav a").filter(has_text="Agents").click()
        expect(loc("#config")).to_contain_text("studio_mcp")
        self.assertFalse(self.errors)

    def test_manual_workflow(self):
        page, loc = self.page, self.loc
        press = page.keyboard.press
        self.swipe(self.point(0.035, 0.37), self.point(0.435, 0.505))
        expect(loc("#picker")).to_be_visible()
        press("1")
        expect(loc(".rect")).to_have_count(1)
        self.swipe(self.point(0.49, 0.6), self.point(0.21, 0.54))
        expect(loc(".rect")).to_have_count(2)
        press("Control+z")
        expect(loc(".rect")).to_have_count(1)
        press("Control+Shift+z")
        expect(loc(".rect")).to_have_count(2)
        press("d")
        self.swipe(self.point(0.34, 0.56), self.point(0.46, 0.58))
        box = loc(".selected")
        expect(box).to_have_count(1)
        self.assertAlmostEqual(
            box.bounding_box()["x"], self.point(0.33, 0.56)[0], delta=2
        )
        knob = loc('[data-dir="se"]').bounding_box()
        self.swipe((knob["x"] + 4, knob["y"] + 4), self.point(0.69, 0.69))
        self.assertAlmostEqual(
            box.bounding_box()["width"],
            self.point(0.69, 0)[0] - self.point(0.33, 0)[0],
            delta=3,
        )
        press("Delete")
        expect(loc(".rect")).to_have_count(1)
        press("2")
        self.swipe(self.point(0.04, 0.82), self.point(0.388, 0.932))
        press("3")
        self.swipe(self.point(0.696, 0.307), self.point(0.958, 0.657))
        press("4")
        self.swipe(self.point(0.55, 0.76), self.point(0.99, 0.927))
        press("d")
        page.mouse.click(*self.point(0.8, 0.39))
        expect(loc("#regions .region")).to_have_count(4)
        expect(loc(".selected span")).to_have_text("Zone")
        press("h")
        expect(loc(".selected")).to_be_hidden()
        press("h")
        press("+")
        press("0")
        expect(loc("#state")).to_have_text("Saved")
        if os.getenv("QA_SCREEN"):
            page.screenshot(path=os.environ["QA_SCREEN"])
        if os.getenv("AXE"):
            violations = page.evaluate(
                "async()=> (await axe.run()).violations.map(v=>[v.id,v.nodes.map(n=>n.target)])"
            )
            self.assertEqual(violations, [])
        press("Enter")
        expect(loc("#filename")).to_have_text("denver.png")
        row = self.api.get("/api/images/1").json()
        self.assertTrue(row["reviewed"])
        self.assertEqual([b["class_id"] for b in row["boxes"]], [1, 2, 3, 4])
        press("r")
        expect(loc(".rect")).to_have_count(4)
        press("Control+z")
        expect(loc(".rect")).to_have_count(0)
        press("b")
        press("Escape")
        self.swipe(self.point(0.1, 0.2), self.point(0.3, 0.4))
        expect(loc("#picker")).to_be_visible()
        press("Escape")
        expect(loc(".rect")).to_have_count(0)
        loc("#tags").click()
        press("1")
        press("ArrowRight")
        expect(loc("#filename")).to_have_text("brooklyn.png")
        self.assertEqual(self.api.get("/api/images/2").json()["labels"], [1])
        if "eng" in languages():
            press("o")
            expect(loc("#proposal")).to_contain_text("Brooklyn")
            loc("#proposal input").last.uncheck()
            loc("#useText").click()
            loc("#useBoxes").click()
            expect(loc("#state")).to_have_text("Saved")
            result = self.api.get("/api/images/3").json()
            self.assertIn("Brooklyn", result["transcript"])
            self.assertGreater(len(result["boxes"]), 0)
        page.reload()
        expect(loc("#filename")).to_have_text("brooklyn.png")
        loc("#images .item").first.click()
        expect(loc(".rect")).to_have_count(4)
        self.assertFalse(self.errors)

    def test_filtered_navigation(self):
        loc = self.loc
        loc("#filter").select_option("Pending")
        loc("#next").click()
        expect(loc("#filename")).to_have_text("denver.png")
        loc("#review").check()
        expect(loc("#state")).to_have_text("Saved")
        self.page.keyboard.press("ArrowRight")
        expect(loc("#filename")).to_have_text("brooklyn.png")
        expect(loc("#position")).to_have_text("2 / 2")
        self.page.keyboard.press("Enter")
        expect(loc("#filename")).to_have_text("portland.png")
        self.page.keyboard.press("Enter")
        expect(loc("#emptyTitle")).to_have_text("No matching images")
        expect(loc("#total")).to_have_text("3 / 3")
        self.assertFalse(self.errors)

    def test_save_overlap_and_conflict(self):
        page, loc = self.page, self.loc
        loc("#tags").click()
        requests = []

        def delay(route):
            if route.request.method == "PUT":
                requests.append(route.request.post_data_json["revision"])
                time.sleep(0.3)
            route.continue_()

        page.route("**/api/images/1", delay)
        # edit while the first PUT is in flight and navigate immediately
        page.evaluate("""() => {
            const choices = () => document.querySelectorAll('#labels button')
            choices()[0].click()
            setTimeout(()=>{ choices()[1].click(); document.querySelector('#next').click() }, 500)
        }""")
        expect(loc("#filename")).to_have_text("denver.png")
        self.assertEqual(requests, [0, 1])
        self.assertEqual(self.api.get("/api/images/1").json()["labels"], [1, 2])
        self.api.put(
            "/api/images/2", json={"revision": 0, "transcript": "Agent edit"}
        ).raise_for_status()
        loc("#labels button").first.click()
        loc("#next").click()
        expect(loc("#state")).to_contain_text("Save failed")
        expect(loc("#filename")).to_have_text("denver.png")
        expect(loc("#labels button").first).to_have_attribute("aria-pressed", "true")
        self.assertEqual(
            self.api.get("/api/images/2").json()["transcript"], "Agent edit"
        )
        self.assertFalse(self.errors)

    def test_new_dataset_and_class(self):
        page, loc = self.page, self.loc
        loc("#create").click()
        loc("#name").fill("Local receipts")
        loc("#submit").click()
        expect(loc("#form")).to_be_hidden()
        expect(loc("#emptyTitle")).to_be_visible()
        expect(loc("#emptyTitle")).to_have_text("Drop images here")
        png = self.api.get("/api/images/1/file").content
        loc("#files").set_input_files(
            {"name": "scan.png", "mimeType": "image/png", "buffer": png}
        )
        expect(loc("#filename")).to_have_text("scan.png")
        expect(loc("#paper")).to_be_visible()
        self.swipe(self.point(0.15, 0.37), self.point(0.48, 0.49))
        loc("#pickSearch").fill("City")
        page.keyboard.press("Enter")
        expect(loc(".rect span")).to_have_text("City")
        expect(loc("#state")).to_have_text("Saved")
        loc("#filter").select_option("Reviewed")
        expect(loc("#start")).to_have_text("Show all")
        loc("#start").click()
        expect(loc("#photo")).to_be_visible()
        loc("#export").click()
        with page.expect_download() as download:
            loc("#fullExport").click()
        self.assertIsNone(download.value.failure())
        self.assertFalse(self.errors)


if __name__ == "__main__":
    unittest.main()
