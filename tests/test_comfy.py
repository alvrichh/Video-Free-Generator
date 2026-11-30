import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from video_free_generator.comfy import generate_clip


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, value):
        data = value if isinstance(value, bytes) else json.dumps(value).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if self.path != "/prompt":
            self.send_error(404)
            return
        self.server.submitted.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send({"prompt_id": "job-01"})

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/history/job-01":
            self.send(self.server.history)
        elif url.path == "/view":
            self.server.download = parse_qs(url.query)
            self.send(self.server.payload)
        else:
            self.send_error(404)


class ComfyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name)
        self.graph = self.cache / "graph.json"
        self.graph.write_text(json.dumps({"1": {"class_type": "Demo", "inputs": {
            "text": "Wide shot. {{prompt}}", "seed": "{{seed}}"
        }}}), encoding="utf-8")
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
        self.server = f"http://127.0.0.1:{self.http.server_port}"
        self.http.submitted = []
        self.http.payload = b"fixture movie"
        self.http.history = {"job-01": {"outputs": {"11": {"images": [
            {"type": "temp", "filename": "preview.png"},
            {"type": "output", "filename": "frame 02.mp4", "subfolder": "video"}
        ]}}, "status": {"completed": True, "status_str": "success"}}}
        thread = threading.Thread(target=self.http.serve_forever, kwargs={"poll_interval": .025}, daemon=True)
        thread.start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)

    def run_clip(self, query='A bird "in flight"', **kwargs):
        return generate_clip(query, self.cache, workflow=self.graph, server=self.server, **kwargs)

    def test_submit_download_and_reuse(self):
        asset = self.run_clip(seed=17)
        self.assertEqual(self.http.submitted[0]["prompt"]["1"]["inputs"],
                         {"text": 'Wide shot. A bird "in flight"', "seed": 17})
        self.assertEqual(self.http.download, {"filename": ["frame 02.mp4"],
                                              "subfolder": ["video"], "type": ["output"]})
        self.assertEqual(Path(asset["path"]).read_bytes(), self.http.payload)
        self.assertEqual(self.run_clip(seed=17), asset)
        self.assertEqual(len(self.http.submitted), 1)
        self.assertNotEqual(self.run_clip(seed=18)["id"], asset["id"])

    def test_error_no_output_and_empty_video_leave_no_partial_file(self):
        self.http.history = {"job-01": {"status": {"status_str": "error",
            "messages": [["execution_error", {"exception_message": "GPU unavailable"}]]}}}
        with self.assertRaisesRegex(RuntimeError, "GPU unavailable"):
            self.run_clip()
        self.http.history = {"job-01": {"status": {"completed": True}, "outputs": {}}}
        with self.assertRaisesRegex(RuntimeError, "without an MP4"):
            self.run_clip()
        self.http.history["job-01"]["outputs"] = {"3": {"images": [
            {"type": "output", "subfolder": "", "filename": "file.mp4"}]}}
        self.http.payload = b""
        with self.assertRaisesRegex(RuntimeError, "Incomplete MP4"):
            self.run_clip()
        self.assertEqual(list((self.cache / "comfy").iterdir()), [])

    def test_deadline_and_graph_validation(self):
        self.http.history = {}
        with self.assertRaises(TimeoutError):
            self.run_clip(timeout=.15)
        self.graph.write_text('{"nodes":[]}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "API format"):
            self.run_clip()
        self.graph.write_text('{"1":{"class_type":"Demo","inputs":{}}}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "positive prompt"):
            self.run_clip()
        with self.assertRaisesRegex(ValueError, "loopback"):
            generate_clip("a cloud", self.cache, workflow=self.graph, server="https://example.com")


if __name__ == "__main__":
    unittest.main()
