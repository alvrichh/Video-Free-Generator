"""Exercise the hosted transport through the official HTTP client on a real loopback socket."""
import asyncio
import importlib.util
import secrets
import socket
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from urllib.parse import urlsplit

HAS_SERVER = all(importlib.util.find_spec(name) for name in ("mcp", "httpx", "uvicorn", "starlette"))
if HAS_SERVER:
    import httpx
    import uvicorn
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    from video_free_generator.chatgpt_server import FILES, deployment_origin, make_app, public_origin
    from video_free_generator.hosted_jobs import RenderJobs


@unittest.skipUnless(HAS_SERVER, "Install the chatgpt extra to check the HTTP transport.")
class TransportConfigurationTests(unittest.TestCase):
    def test_explicit_origin_precedes_platform_names(self):
        self.assertEqual(deployment_origin({"HF_SPACE_HOST": "one.example,two.example"}), "https://one.example")
        self.assertEqual(deployment_origin({"RENDER_EXTERNAL_URL": "https://service.onrender.com/"}),
                         "https://service.onrender.com")
        self.assertEqual(deployment_origin({"VFG_PUBLIC_URL":"https://custom.example",
                                            "RENDER_EXTERNAL_URL":"https://service.onrender.com"}),
                         "https://custom.example")
        for value in ("http://example.test", "https://person@example.test", "https://example.test/oops",
                      "https://example.test?q=1", "https://example.test:0"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                public_origin(value)

    def test_requires_an_explicit_submission_configuration(self):
        with self.assertRaisesRegex(ValueError, "VFG_MCP_KEY"):
            make_app(None,"https://films.example",None)
        with self.assertRaises(ValueError):
            make_app(None,"https://films.example","short")
        self.assertIsNotNone(make_app(None,"https://films.example",public=True))


@unittest.skipUnless(HAS_SERVER, "Install the chatgpt extra to check the HTTP transport.")
class MCPRoundTripTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.gate = threading.Event()
        self.secret = secrets.token_urlsafe(27) + "+/=="
        self.key = self.secret.rstrip("=").translate(str.maketrans("+/","-_"))
        self.origin = "https://our-films.example"
        self.sample = (Path(__file__).resolve().parents[1]/"examples/field-notes.mp4").read_bytes()
        def render(request, output, cache):
            self.gate.wait(4)
            output.mkdir()
            for name in FILES:
                (output/name).write_bytes(self.sample if name.endswith(".mp4") else b"example")
        self.jobs = RenderJobs(Path(self.temp.name), runner=render)
        app = make_app(self.jobs, self.origin, self.secret)
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.base = f"http://127.0.0.1:{self.sock.getsockname()[1]}"
        self.server = uvicorn.Server(uvicorn.Config(app,access_log=False,log_level="error"))
        self.running = asyncio.create_task(self.server.serve(sockets=[self.sock]))
        for _ in range(500):
            if self.server.started:
                break
            await asyncio.sleep(.01)
        self.assertTrue(self.server.started)
        self.client = httpx.AsyncClient(base_url=self.base, trust_env=False)

    async def asyncTearDown(self):
        self.gate.set()
        await self.client.aclose()
        self.server.should_exit = True
        await asyncio.wait_for(self.running, 10)
        self.sock.close()
        self.temp.cleanup()

    async def test_real_client_initialise_list_create_poll_download(self):
        endpoint = self.base + "/mcp/" + self.key
        async with streamable_http_client(endpoint, http_client=self.client) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                listed = {tool.name:tool for tool in (await session.list_tools()).tools}
                self.assertEqual(set(listed), {"video_create","video_status"})
                self.assertTrue(listed["video_status"].annotations.readOnlyHint)
                request = {"prompt":"Twelve quiet seconds on the coast.", "duration":4,
                           "source":"graphics", "request_id":str(uuid.uuid4())}
                submission = await session.call_tool("video_create", request)
                self.assertFalse(submission.isError, submission.content)
                job = submission.structuredContent
                self.assertIn(job["state"], ("queued","running"))
                self.assertNotIn("artifacts",job)
                duplicate = (await session.call_tool("video_create",request)).structuredContent
                self.assertEqual(job["job_id"], duplicate["job_id"])
                params = {"job_id":job["job_id"]}
                pending = (await session.call_tool("video_status",params)).structuredContent
                self.assertNotIn("artifacts",pending)
                self.assertEqual((await self.client.get(f"/files/{job['job_id']}/web.mp4")).status_code,404)
                self.gate.set()
                for _ in range(50):
                    polled = (await session.call_tool("video_status",params)).structuredContent
                    if polled["state"] == "done":
                        break
                    await asyncio.sleep(.03)
                self.assertEqual(polled["state"],"done",polled)
                self.assertEqual(set(polled["artifacts"]),set(FILES))
                for name, url in polled["artifacts"].items():
                    self.assertEqual(url,f"{self.origin}/files/{job['job_id']}/{name}")
                    self.assertNotIn(self.key,url)
                download = urlsplit(polled["artifacts"]["web.mp4"]).path
                saved = await self.client.get(download)
                self.assertEqual(saved.content,self.sample)
                self.assertEqual(saved.headers["content-type"],"video/mp4")
                self.assertIn("attachment", saved.headers["content-disposition"])
                section = await self.client.get(download, headers={"Range":"bytes=4-7"})
                self.assertEqual((section.status_code,section.content),(206,b"ftyp"))
                self.assertEqual((await self.client.get(f"/files/{job['job_id']}/private.json")).status_code,404)
                unknown = (await session.call_tool("video_status", {"job_id":secrets.token_urlsafe(32)})).structuredContent
                self.assertEqual(unknown["state"],"not_found")

    async def test_private_endpoint_isnt_published_and_wrong_key_is_rejected(self):
        for url in ("/","/connect"):
            page = await self.client.get(url)
            self.assertIn('type="password"',page.text)
            self.assertNotIn(self.secret,page.text)
            self.assertNotIn(self.key,page.text)
            self.assertIn("default-src 'none'",page.headers["content-security-policy"])
            self.assertIn("no-store",page.headers["cache-control"])
        self.assertEqual((await self.client.get("/healthz")).json(),{"status":"ok"})
        for path in ("/mcp", "/mcp/wrong"):
            self.assertEqual((await self.client.post(path,json={})).status_code,404)
