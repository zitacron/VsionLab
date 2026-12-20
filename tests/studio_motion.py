"""Local Chromium motion probe. Run on the same machine and browser for comparisons."""

import io

from PIL import Image, ImageDraw
from playwright.sync_api import expect
from studio_browser import StudioBrowser


class Motion(StudioBrowser):
    def test_motion(self):
        page = self.page
        width, height = 6000, 4000
        image = Image.new("RGB", (width, height), "#233447")
        draw = ImageDraw.Draw(image)
        for i in range(0, width, 12):
            draw.line((i, 0, width - i, height), fill=(i % 250, 160, 90), width=4)
        out = io.BytesIO()
        image.save(out, format="PNG", compress_level=1)
        key = (
            self.api.post(
                "/api/datasets/1/images",
                files={"file": ("large.png", out.getvalue())},
                timeout=60,
            )
            .raise_for_status()
            .json()["id"]
        )
        session = page.context.new_cdp_session(page)
        session.send("Performance.enable")

        def metrics():
            return {
                m["name"]: m["value"]
                for m in session.send("Performance.getMetrics")["metrics"]
            }

        for count in (0, 200):
            boxes = [
                {
                    "class_id": 1,
                    "x": i % 20 * 280,
                    "y": i // 20 * 340,
                    "width": 140,
                    "height": 150,
                }
                for i in range(count)
            ]
            self.api.put(
                f"/api/images/{key}",
                json={
                    "boxes": boxes,
                    "revision": self.api.get(f"/api/images/{key}").json()["revision"],
                },
            ).raise_for_status()
            page.goto(self.url + f"/index.html?dataset=1&image={key}")
            expect(self.loc("#filename")).to_have_text("large.png", timeout=15000)
            for action in ("hover", "draw", "pan", "zoom"):
                self.loc("#fit").click()
                self.loc("#pan" if action == "pan" else "#box").click()
                x, y = self.point(0.33, 0.93)
                page.mouse.move(x, y)
                if action in ("draw", "pan"):
                    page.mouse.down()
                page.evaluate(
                    "() => new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r())))"
                )
                start = metrics()
                times = page.evaluate(
                    """async ({action,x,y})=>{
                  const root=document.querySelector('#overlay');
                  const times=[];
                  for(let i=0;i<=60;i++){
                    times.push(await new Promise(requestAnimationFrame));
                    if(i===60)break;
                    for(let j=0;j<4;j++){
                      const t=i*4+j;
                      const options={bubbles:true,cancelable:true,pointerId:1,clientX:x+t,clientY:y-Math.round(t*1.3)};
                      root.dispatchEvent(action==='zoom' ? new WheelEvent('wheel',{...options,deltaY:(i%2?1:-1)}) : new PointerEvent('pointermove',options));
                    }
                  }
                  await new Promise(requestAnimationFrame);
                  return times.slice(1).map((t,i)=>t-times[i]).sort((a,b)=>a-b)
                }""",
                    {"action": action, "x": x, "y": y},
                )
                end = metrics()
                delta = {
                    k: end[k] - start[k]
                    for k in ("LayoutCount", "RecalcStyleCount", "TaskDuration")
                }
                print(
                    count,
                    action,
                    "layouts",
                    int(delta["LayoutCount"]),
                    "style",
                    int(delta["RecalcStyleCount"]),
                    "task_ms",
                    round(delta["TaskDuration"] * 1000, 1),
                    "frame_p95_ms",
                    round(times[56], 1),
                    flush=True,
                )
                if action in ("draw", "pan"):
                    page.mouse.up()
                    page.keyboard.press("Escape")
                # 240 events over 60 frames. Leave room for a few browser housekeeping layouts.
                self.assertLess(
                    delta["LayoutCount"], 10 if action in ("hover", "pan") else 90
                )
                self.assertFalse(self.errors)
