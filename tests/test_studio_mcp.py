"""Exercise the actual stdio server against an isolated local Studio."""

import socket
import sys
import tempfile
import threading
import time
import unittest

import httpx
import uvicorn
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from backend.studio import create_app
from backend.studio_demo import seed
from backend.studio_ocr import languages


class TestMCP(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        self.port = sock.getsockname()[1]
        server = uvicorn.Server(
            uvicorn.Config(create_app(tmp.name), log_level="error", ws="none")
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
        for _ in range(600):
            if server.started:
                break
            time.sleep(0.05)
        self.assertTrue(server.started)
        with httpx.Client(
            base_url=f"http://127.0.0.1:{self.port}", trust_env=False
        ) as api:
            self.key = seed(api)["id"]

    async def test_read_and_opt_in_write(self):
        for allow in (False, True):
            args = ["-m", "backend.studio_mcp", "--port", str(self.port)]
            if allow:
                args.append("--allow-write")
            async with (
                stdio_client(
                    StdioServerParameters(command=sys.executable, args=args)
                ) as streams,
                ClientSession(*streams) as client,
            ):
                await client.initialize()
                tools = {t.name for t in (await client.list_tools()).tools}
                self.assertEqual("save_review" in tools, allow)
                for tool in ("list_versions", "list_models"):
                    response = await client.call_tool(tool, {"dataset_id": self.key})
                    self.assertFalse(response.isError)

                async def read(tool, **kwargs):
                    response = await client.call_tool(tool, kwargs)
                    self.assertFalse(response.isError, response.content)
                    return response.structuredContent

                self.assertEqual(
                    (await read("list_datasets"))["datasets"][0]["id"], self.key
                )
                data = await read("get_dataset", dataset_id=self.key)
                image_id = data["images"][0]["id"]
                item = await read("get_image", image_id=image_id)
                self.assertEqual(item["revision"], 0)
                picture = await client.call_tool(
                    "preview_image", {"image_id": image_id}
                )
                self.assertEqual(picture.content[0].type, "image")
                if not allow and "eng" in languages():
                    ocr = await read("run_ocr", image_id=image_id)
                    self.assertIn("Portland", ocr["text"])
                if allow:
                    body = {
                        "image_id": image_id,
                        "revision": 0,
                        "labels": [data["classes"][0]["id"]],
                        "boxes": [],
                        "transcript": "Test",
                        "reviewed": True,
                    }
                    saved = await read("save_review", **body)
                    self.assertTrue(saved["reviewed"])
                    self.assertTrue(
                        (await client.call_tool("save_review", body)).isError
                    )
