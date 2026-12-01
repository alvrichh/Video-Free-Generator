"""The private phone page: password, session, render round trip and secrecy."""
import asyncio
import importlib.util
import json
import os
import secrets
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

HAS_SERVER = all(importlib.util.find_spec(name) for name in ("mcp", "httpx", "starlette"))
if HAS_SERVER:
    import httpx

    from video_free_generator.chatgpt_server import FILES, make_app
    from video_free_generator.hosted_jobs import RenderJobs
    from video_free_generator.web_app import (CLIENT_FAILURES, COOKIE, LoginThrottle, WINDOW, issue_session,
                                              valid_session)

ORIGIN = "https://films.example"
PASSWORD = "pan-de-barrio-2026"
PEXELS = "pexels-secret-value-that-must-not-leak"


@unittest.skipUnless(HAS_SERVER, "Install the chatgpt extra to check the web page.")
class SessionTests(unittest.TestCase):
    def test_signed_session_expires_and_rejects_tampering(self):
        key = b"k" * 32
        value = issue_session(key, now=1000)
        self.assertTrue(valid_session(key, value, now=1001))
        self.assertFalse(valid_session(key, value, now=1000 + 31 * 86400))
        self.assertFalse(valid_session(b"x" * 32, value, now=1001))
        expires, signature = value.split(".")
        self.assertFalse(valid_session(key, f"{int(expires)+999}.{signature}", now=1001))
        self.assertFalse(valid_session(key, "nonsense", now=1001))

    def test_throttle_limits_one_client_then_forgets_after_the_window(self):
        now = [0.0]
        throttle = LoginThrottle(clock=lambda: now[0])
        for _ in range(CLIENT_FAILURES):
            self.assertTrue(throttle.allowed("a"))
            throttle.failed("a")
        self.assertFalse(throttle.allowed("a"))
        self.assertTrue(throttle.allowed("b"))
        now[0] = WINDOW + 1
        self.assertTrue(throttle.allowed("a"))

    def test_web_needs_a_long_enough_password(self):
        with tempfile.TemporaryDirectory() as temp:
            jobs = RenderJobs(Path(temp), runner=lambda *a: None)
            try:
                with self.assertRaisesRegex(ValueError, "VFG_WEB_PASSWORD"):
                    make_app(jobs, ORIGIN, secrets.token_urlsafe(32), web_password="short")
            finally:
                jobs.close()


@unittest.skipUnless(HAS_SERVER, "Install the chatgpt extra to check the web page.")
class WebRoundTripTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.gate = threading.Event()
        sample = (Path(__file__).resolve().parents[1]/"examples/field-notes.mp4").read_bytes()
        credits = [{"scene": 1, "query": "bakery oven", "type": "footage", "note": None,
                    "source": {"id": "pexels:123", "title": "Bread in an oven", "creator": "Ana",
                               "source_url": "https://www.pexels.com/video/bread-123/", "license": "Pexels License",
                               "license_url": "https://www.pexels.com/license/"}},
                   {"scene": 2, "query": "", "type": "graphics", "source": None, "note": None}]
        self.requests = []

        def render(request, output, cache):
            self.requests.append(request)
            self.gate.wait(4)
            output.mkdir()
            for name in FILES:
                data = sample if name.endswith(".mp4") else b"example"
                if name == "sources.json":
                    data = json.dumps(credits).encode()
                (output/name).write_bytes(data)
            (output/"simplified.txt").write_text("panadería, horno", encoding="utf-8")

        self.jobs = RenderJobs(Path(self.temp.name), runner=render)
        self.key = secrets.token_urlsafe(32)
        self.env = patch.dict(os.environ, {"PEXELS_API_KEY": PEXELS})
        self.env.start()
        app = make_app(self.jobs, ORIGIN, self.key, web_password=PASSWORD)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN,
                                        headers={"Origin": ORIGIN})

    async def asyncTearDown(self):
        self.gate.set()
        await self.client.aclose()
        self.jobs.close()
        self.env.stop()
        self.temp.cleanup()

    def assert_secret_free(self, response):
        for secret in (PASSWORD, PEXELS, self.key):
            self.assertNotIn(secret, response.text)
            self.assertNotIn(secret, json.dumps(dict(response.headers)))

    async def sign_in(self):
        response = await self.client.post("/login", data={"username": "x", "password": PASSWORD})
        self.assertEqual(response.status_code, 303)
        return response

    async def test_login_page_wrong_password_and_cookie_flags(self):
        landing = await self.client.get("/")
        self.assertEqual(landing.status_code, 200)
        self.assertIn('href="/login"', landing.text)
        self.assertNotIn('id="create"', landing.text)
        page = await self.client.get("/login")
        self.assertEqual(page.status_code, 200)
        self.assertIn('autocomplete="current-password"', page.text)
        self.assertIn("script-src 'self'", page.headers["content-security-policy"])
        self.assertEqual(page.headers["referrer-policy"], "same-origin")
        wrong = await self.client.post("/login", data={"password": "nope"})
        self.assertEqual(wrong.status_code, 401)
        self.assertNotIn(COOKIE, self.client.cookies)
        self.assertIn("Contraseña incorrecta", wrong.text)
        ok = await self.sign_in()
        cookie = ok.headers["set-cookie"].lower()
        for flag in ("httponly", "secure", "samesite=lax", "path=/"):
            self.assertIn(flag, cookie)
        self.assert_secret_free(ok)
        app_page = await self.client.get("/")
        self.assertIn('id="create"', app_page.text)
        again = await self.client.get("/login")
        self.assertEqual((again.status_code, again.headers["location"]), (303, "/"))
        out = await self.client.post("/logout")
        self.assertEqual(out.status_code, 303)
        self.assertIn('href="/login"', (await self.client.get("/")).text)

    async def test_repeated_wrong_passwords_are_slowed_down(self):
        for _ in range(CLIENT_FAILURES):
            await self.client.post("/login", data={"password": "nope"})
        blocked = await self.client.post("/login", data={"password": PASSWORD})
        self.assertEqual(blocked.status_code, 429)
        self.assertNotIn(COOKIE, self.client.cookies)
        crowded = await self.client.post("/login", content=b"a=1&b=2&c=3&d=4&e=5&password=x",
                                         headers={"Content-Type": "application/x-www-form-urlencoded",
                                                  "X-Forwarded-For": "198.51.100.7"})
        self.assertEqual(crowded.status_code, 401)
        # Another phone behind the same hosting proxy is not locked out by the first one.
        other_phone = await self.client.post("/login", data={"password": PASSWORD},
                                             headers={"X-Forwarded-For": "203.0.113.9, 10.0.0.1"})
        self.assertEqual(other_phone.status_code, 303)

    async def test_api_needs_session_and_same_origin(self):
        body = {"prompt": "Una panadería", "duration": 10, "format": "portrait", "music": True}
        self.assertEqual((await self.client.post("/api/videos", json=body)).status_code, 401)
        await self.sign_in()
        foreign = await self.client.post("/api/videos", json=body, headers={"Origin": "https://evil.example"})
        self.assertEqual(foreign.status_code, 403)
        login_elsewhere = await self.client.post("/login", data={"password": PASSWORD},
                                                 headers={"Origin": "https://evil.example"})
        self.assertEqual(login_elsewhere.status_code, 403)
        null_cross = await self.client.post("/login", data={"password": PASSWORD},
                                            headers={"Origin": "null", "Sec-Fetch-Site": "cross-site"})
        self.assertEqual(null_cross.status_code, 403)
        null_same = await self.client.post("/login", data={"password": PASSWORD},
                                           headers={"Origin": "null", "Sec-Fetch-Site": "same-origin"})
        self.assertEqual(null_same.status_code, 303)
        bad = await self.client.post("/api/videos", json={**body, "duration": 99})
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(self.requests, [])

    async def test_create_poll_and_receive_files_with_credits(self):
        await self.sign_in()
        created = await self.client.post("/api/videos", json={
            "prompt": "Una panadería de barrio al amanecer", "duration": 10, "format": "portrait", "music": False})
        self.assertEqual(created.status_code, 202)
        job = created.json()
        self.assertIn(job["state"], ("queued", "running"))
        self.gate.set()
        for _ in range(80):
            status = await self.client.get(f"/api/videos/{job['job_id']}")
            if status.json()["state"] == "done":
                break
            await asyncio.sleep(.05)
        done = status.json()
        self.assertEqual(done["state"], "done")
        self.assertEqual(done["message"], "Tu vídeo está listo.")
        self.assertEqual(self.requests[0]["source"], "auto")
        self.assertEqual((self.requests[0]["format"], self.requests[0]["music"]), ("portrait", False))
        self.assertEqual(done["credits"][0]["provider"], "pexels")
        self.assertEqual(done["simplified"], "panadería, horno")
        self.assertEqual(done["credits"][1]["type"], "graphics")
        video = await self.client.get(done["files"]["web.mp4"])
        self.assertEqual(video.status_code, 200)
        self.assertEqual(video.content[4:8], b"ftyp")
        self.assert_secret_free(status)
        missing = await self.client.get("/api/videos/" + "a" * 43)
        self.assertEqual(missing.status_code, 404)

    async def test_manifest_icons_and_mcp_path_still_work(self):
        manifest = await self.client.get("/manifest.webmanifest")
        self.assertEqual(manifest.headers["content-type"], "application/manifest+json")
        self.assertEqual(manifest.json()["id"], "/")
        for path in ("/app.js", "/app.css", "/icon-192.png", "/icon-512.png", "/logo.svg", "/sample.jpg"):
            self.assertEqual((await self.client.get(path)).status_code, 200, path)
        connect = await self.client.get("/connect")
        self.assertIn("VFG_MCP_KEY", connect.text)
        self.assertEqual((await self.client.get("/mcp")).status_code, 404)
