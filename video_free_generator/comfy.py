"""Generate MP4 scene assets on a local ComfyUI server with an API-format graph."""

import hashlib
import http.client
import json
import math
import os
import tempfile
import time
import uuid
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _origin(server):
    url = urlsplit(server)
    if (url.scheme not in ("http", "https") or url.hostname not in ("localhost", "127.0.0.1", "::1")
            or url.username is not None or url.password is not None or url.path not in ("", "/")
            or url.query or url.fragment):
        raise ValueError("Use a loopback ComfyUI URL such as http://127.0.0.1:8188.")
    return f"{url.scheme}://{url.netloc}"


def _prepare(workflow, query, seed):
    graph = json.loads(Path(workflow).read_text(encoding="utf-8-sig"))
    if not isinstance(graph, dict) or not graph or not all(
        isinstance(node, dict) and isinstance(node.get("class_type"), str)
        and isinstance(node.get("inputs"), dict) for node in graph.values()
    ):
        raise ValueError("Export the graph in ComfyUI's API format (node IDs, class_type and inputs).")

    replaced = 0
    for node in graph.values():
        for key, value in node["inputs"].items():
            if isinstance(value, str) and "{{prompt}}" in value:
                node["inputs"][key] = value.replace("{{prompt}}", query)
                replaced += 1
            elif value == "{{seed}}":
                node["inputs"][key] = seed
    if not replaced:
        raise ValueError("Set the positive prompt input in the workflow to {{prompt}}.")
    return graph


def _video_result(outputs):
    for node in outputs.values():
        for key in ("images", "videos", "gifs"):
            for item in node.get(key, []):
                if isinstance(item, dict):
                    name = item.get("filename", "")
                    if (isinstance(name, str) and name.lower().endswith(".mp4")
                            and item.get("type") == "output"):
                        return {k: item.get(k, "") for k in ("filename", "subfolder", "type")}
    raise RuntimeError("The workflow completed without an MP4. Connect CreateVideo to SaveVideo and select MP4.")


def generate_clip(query: str, cache: Path, *, workflow: Path,
                  server: str = "http://127.0.0.1:8188", timeout: float = 900,
                  seed: int = 0) -> dict:
    """Queue once, wait for that job, and cache the resulting video. Timeout is in seconds."""
    origin = _origin(server)
    if not isinstance(query, str) or not query.strip():
        raise ValueError("ComfyUI needs a scene description.")
    if not math.isfinite(timeout) or timeout <= 0 or not isinstance(seed, int) or seed < 0:
        raise ValueError("Use a positive finite timeout and a nonnegative integer seed.")
    graph = _prepare(workflow, query, seed)
    key = hashlib.sha256(json.dumps([origin, graph], sort_keys=True).encode()).hexdigest()
    folder = Path(cache) / "comfy"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (key + ".mp4")
    asset = {"path": str(path.resolve()), "id": "comfy:" + key, "title": query,
             "creator": "Generated locally using ComfyUI", "source_url": "",
             "license": "Generated media; see the selected workflow and model terms", "license_url": ""}
    if path.is_file() and path.stat().st_size:
        return asset

    # Keep loopback traffic local even when a machine has HTTP proxy environment settings.
    client = build_opener(ProxyHandler({}), _NoRedirect())
    deadline = time.monotonic() + timeout
    job = None

    def remaining():
        seconds = deadline - time.monotonic()
        if seconds <= 0:
            raise TimeoutError("Timed out waiting for ComfyUI." +
                               (f" Inspect job {job} in the local queue." if job else ""))
        return seconds

    def get(route, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        request = Request(origin + route, data=data, headers={"Content-Type": "application/json"} if data else {})
        return client.open(request, timeout=min(remaining(), 30.0))

    def get_json(route, payload=None):
        with get(route, payload) as response:
            return json.load(response)

    temp = None
    try:
        result = get_json("/prompt", {"prompt": graph, "client_id": uuid.uuid4().hex})
        job = result.get("prompt_id")
        if not isinstance(job, str) or not job:
            raise RuntimeError(f"ComfyUI did not accept the workflow: {str(result.get('error', result))[:800]}")
        while True:
            record = get_json("/history/" + quote(job, safe="")).get(job)
            if record:
                status = record.get("status", {})
                if status.get("status_str") == "error":
                    messages = status.get("messages", [])
                    reason = next((msg[1].get("exception_message", msg[0]) for msg in reversed(messages)
                                   if msg[0] in ("execution_error", "execution_interrupted")), "execution failed")
                    raise RuntimeError(f"ComfyUI job {job}: {reason}")
                if status.get("completed") or record.get("outputs"):
                    video = _video_result(record.get("outputs", {}))
                    break
            time.sleep(min(1.0, remaining()))
        with get("/view?" + urlencode(video)) as raw:
            with tempfile.NamedTemporaryFile(dir=folder, suffix=".part", delete=False) as handle:
                temp = Path(handle.name)
                total = 0
                while True:
                    remaining()
                    block = raw.read1(256 * 1024)
                    if not block:
                        break
                    handle.write(block)
                    total += len(block)
            length = raw.headers.get("Content-Length")
            if not total or (length is not None and total != int(length)):
                raise RuntimeError("Incomplete MP4 from the local ComfyUI server.")
        os.replace(temp, path)
        return asset
    except HTTPError as exc:
        detail = exc.read(1600).decode(errors="replace")
        raise RuntimeError(f"Local ComfyUI HTTP {exc.code}: {detail}") from exc
    except (URLError, http.client.HTTPException, ConnectionError) as exc:
        raise RuntimeError(f"Could not communicate with ComfyUI at {origin}: {exc}") from exc
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
