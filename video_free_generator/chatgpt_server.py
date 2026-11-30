"""Hosted, stateless MCP transport and capability links for finished renders."""
from __future__ import annotations

import base64
import hashlib
import hmac
import html
import os
import re
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

import uvicorn
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field
from starlette.applications import Starlette
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from starlette.routing import Mount, Route

from .hosted_jobs import ArtifactNotReady, BusyError, JobNotFound, RenderJobs


FILES = {
    "web.mp4": "video/mp4",
    "video.mp4": "video/mp4",
    "captions.vtt": "text/vtt",
    "sources.json": "application/json",
    "crew.json": "application/json",
    "poster.jpg": "image/jpeg",
}
PRIVATE_HEADERS = {
    "Cache-Control": "private, no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Robots-Tag": "noindex, nofollow",
}
TOKEN = re.compile(r"[A-Za-z0-9_-]{32,128}", re.ASCII)


def public_origin(url: str) -> str:
    """Only deployment configuration can supply the HTTPS origin used in file links."""
    if not isinstance(url, str) or not re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]+)?/?", url):
        raise ValueError("Configure VFG_PUBLIC_URL with the HTTPS origin of the service.")
    parsed = urlsplit(url)
    if not parsed.hostname or parsed.port == 0:
        raise ValueError("Configure a valid HTTPS hostname and port.")
    return "https://" + parsed.netloc.lower()


def deployment_origin(environ):
    url = environ.get("VFG_PUBLIC_URL") or environ.get("RENDER_EXTERNAL_URL")
    if not url:
        host = environ.get("HF_SPACE_HOST") or environ.get("SPACE_HOST") or ""
        url = "https://" + host.split(",")[0].strip()
    return public_origin(url)


def _personal_key(access_key):
    value = access_key.strip().rstrip("=").translate(str.maketrans("+/", "-_"))
    if not TOKEN.fullmatch(value):
        raise ValueError("Set VFG_MCP_KEY to a random secret of at least 32 URL-safe or Base64 characters.")
    return value


# The hosting dashboard supplies the key. It is processed entirely in the browser.
_CONNECT_JS = """
const key = document.getElementById('access');
const out = document.getElementById('url');
const message = document.getElementById('status');
document.getElementById('copy').addEventListener('click', async () => {
  const clean = key.value.trim().replace(/=+$/g, '').replaceAll('+', '-').replaceAll('/', '_');
  if (!/^[A-Za-z0-9_-]{32,128}$/.test(clean)) {
    message.textContent = 'Comprueba la clave en el panel de tu alojamiento.';
    return;
  }
  const link = document.documentElement.dataset.origin + '/mcp/' + clean;
  key.value = '';
  try {
    await navigator.clipboard.writeText(link);
    out.hidden = true;
    out.value = '';
    message.textContent = 'Dirección copiada. Pégala en la configuración de la app de ChatGPT.';
  } catch {
    out.hidden = false;
    out.value = link;
    out.select();
    message.textContent = 'Copia la dirección seleccionada y pégala en la configuración de ChatGPT.';
  }
});
"""
_CONNECT_CSP = base64.b64encode(hashlib.sha256(_CONNECT_JS.encode()).digest()).decode()
_STYLE = """
*{box-sizing:border-box}body{background:#f5f1e7;color:#272b29;font:1rem/1.55 system-ui,sans-serif}
main{width:min(38rem,92%);margin:8vh auto}h1{font-size:clamp(2rem,7vw,3rem);line-height:1.04}
input{display:block;width:100%;margin:.5rem 0 1rem;padding:.75rem;font:inherit}
button{color:white;background:#345642;border:0;border-radius:.45rem;padding:.8rem 1rem;font:inherit;cursor:pointer}
[hidden]{display:none}code{overflow-wrap:anywhere}label{font-weight:600}
"""


def _home(origin, personal):
    if personal:
        controls = """
<p>Copia el valor de <code>VFG_MCP_KEY</code> desde el panel de tu alojamiento.
Esta página usa la clave en tu navegador para preparar la dirección de conexión.</p>
<label for="access">Clave del servicio</label>
<input id="access" type="password" autocomplete="off" spellcheck="false">
<button id="copy" type="button">Copiar dirección para ChatGPT</button>
<p id="status" role="status"></p><input id="url" aria-label="Dirección para ChatGPT" readonly hidden>"""
        script = "<script>" + _CONNECT_JS + "</script>"
    else:
        controls = f"<p>Dirección pública de la app: <code>{html.escape(origin)}/mcp</code></p>"
        script = ""
    return HTMLResponse(
        f'<!doctype html><html lang="es" data-origin="{html.escape(origin, quote=True)}">'
        '<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>Conectar Video Free Generator</title><style>{_STYLE}</style></head>'
        '<body><main><h1>Video Free Generator</h1><p>Conecta este generador como app de ChatGPT '
        'para crear un vídeo y recibir su enlace de descarga.</p>' + controls
        + '</main>' + script + '</body></html>',
        headers={**PRIVATE_HEADERS, "Content-Security-Policy": (
            "default-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'; "
            f"style-src 'unsafe-inline'; script-src 'sha256-{_CONNECT_CSP}'"
        )},
    )


class _MCPPath:
    """Gate the public transport before passing a stable, secret-free path to the SDK."""
    def __init__(self, inner, endpoint):
        self.inner = inner
        self.endpoint = endpoint.encode()

    async def __call__(self, scope, receive, send):
        if not hmac.compare_digest(scope["path"].encode(), self.endpoint):
            await PlainTextResponse("Not found", status_code=404, headers=PRIVATE_HEADERS)(scope, receive, send)
            return
        scope = dict(scope, path="/mcp", raw_path=b"/mcp", root_path="")
        await self.inner(scope, receive, send)


def make_app(jobs, public_url, access_key=None, *, public=False, web_password=None):
    """Build the ASGI service. Public submission requires explicit opt-in; the web page needs its own password."""
    origin = public_origin(public_url)
    if not access_key and not public:
        raise ValueError("Set VFG_MCP_KEY, or explicitly enable VFG_PUBLIC_MCP=1 for public access.")
    endpoint = "/mcp/" + _personal_key(access_key) if access_key else "/mcp"
    mcp = FastMCP(
        "Video Free Generator",
        instructions=(
            "Create a short video from a brief, retain its job_id, and check its status. "
            "When done, give the user the web.mp4 download link and the sources.json credit link. "
            "If the result has 'simplified', say the brief was reduced to those keywords. "
            "Each download link grants access to its holder while the render is retained."
        ),
        stateless_http=True, json_response=True, max_request_body_size=64*1024, log_level="WARNING",
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[urlsplit(origin).netloc, "localhost", "localhost:*", "127.0.0.1", "127.0.0.1:*"],
            allowed_origins=[origin, "https://chatgpt.com", "https://chat.openai.com"],
        ),
    )

    def present(record):
        result = {k: record[k] for k in ("job_id", "state", "message", "simplified") if k in record}
        if result["state"] == "done":
            links = {}
            for name in FILES:
                try:
                    path = jobs.artifact(result["job_id"], name)
                    if path.is_file() and path.stat().st_size:
                        links[name] = f'{origin}/files/{result["job_id"]}/{name}'
                except (ArtifactNotReady, JobNotFound, OSError):
                    continue
            if "web.mp4" not in links:
                return dict(job_id=result["job_id"], state="error", message="The rendered video is no longer available.")
            result["artifacts"] = links
        return result

    @mcp.tool(
        title="Create a short video",
        annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True),
    )
    def video_create(
        prompt: Annotated[str, Field(min_length=1, max_length=1200)],
        duration: Annotated[int, Field(ge=3, le=30)] = 15,
        format: Literal["landscape", "portrait", "square"] = "landscape",
        source: Literal["auto", "graphics"] = "auto",
        music: bool = True,
        request_id: Annotated[str, Field(max_length=36)] | None = None,
    ) -> dict[str, Any]:
        """Queue one short film. Auto may send scene search terms to Pexels (when configured) and Wikimedia Commons; graphics stays offline.
        Return the job ID immediately. To retry the same submission, reuse its randomly generated UUIDv4 request_id.
        Use video_status for progress and the finished downloadable MP4. Never submit twice just to poll."""
        try:
            return present(jobs.create(prompt=prompt, duration=duration, format=format, source=source,
                                       music=music, request_id=request_id))
        except BusyError:
            return {"state":"busy", "message":"The render queue is full. Try again after the current renders finish."}
        except ValueError as exc:
            raise ValueError(str(exc)) from None

    @mcp.tool(
        title="Check a video and obtain download links",
        annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False),
    )
    def video_status(job_id: Annotated[str, Field(min_length=32, max_length=128)]) -> dict[str, Any]:
        """Read a job ID issued by video_create. Call again for queued/running jobs; only done has file links."""
        try:
            return present(jobs.status(job_id))
        except (JobNotFound, ValueError):
            return {"state":"not_found", "message":"This job ID is unknown or has expired."}

    async def homepage(request):
        return _home(origin, bool(access_key))

    async def health(request):
        return JSONResponse({"status":"ok"}, headers=PRIVATE_HEADERS)

    async def artifact(request):
        job_id, name = request.path_params["job_id"], request.path_params["name"]
        if TOKEN.fullmatch(job_id) and name in FILES:
            try:
                path = jobs.artifact(job_id, name)
                stat = path.stat()
                if path.is_file() and stat.st_size:
                    return FileResponse(path, filename=name, media_type=FILES[name], stat_result=stat,
                                        content_disposition_type="attachment", headers=PRIVATE_HEADERS)
            except (JobNotFound, ArtifactNotReady, ValueError, OSError):
                pass
        return PlainTextResponse("Not found", status_code=404, headers=PRIVATE_HEADERS)

    transport = mcp.streamable_http_app()

    @asynccontextmanager
    async def lifespan(app):
        try:
            async with mcp.session_manager.run():
                yield
        finally:
            jobs.close()

    routes = [Route("/connect", homepage), Route("/healthz", health), Route("/files/{job_id}/{name}", artifact)]
    if web_password:
        from .web_app import web_routes
        # The private page owns "/" and a fixed list of paths, all ahead of the MCP mount.
        routes += web_routes(jobs, origin, web_password)
    else:
        routes.insert(0, Route("/", homepage))
    app = Starlette(
        routes=[*routes, Mount("/", app=_MCPPath(transport, endpoint))],
        lifespan=lifespan,
    )
    app.router.redirect_slashes = False
    return app


def main():
    public = os.environ.get("VFG_PUBLIC_MCP") == "1"
    key = os.environ.get("VFG_MCP_KEY") or None
    origin = deployment_origin(os.environ)
    if not key and not public:
        raise SystemExit("Set VFG_MCP_KEY or explicitly opt in to an open endpoint with VFG_PUBLIC_MCP=1.")
    web_password = os.environ.get("VFG_WEB_PASSWORD") or None
    root = Path(os.environ.get("VFG_JOB_ROOT") or Path(tempfile.gettempdir())/"vfg-hosted-jobs")
    app = make_app(RenderJobs(root), origin, key, public=public, web_password=web_password)
    # Access paths for both the MCP server and stored videos are bearer capabilities.
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "7860")), access_log=False)


if __name__ == "__main__":
    main()
