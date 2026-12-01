"""Private, phone-first web page served by the hosted renderer when VFG_WEB_PASSWORD is set."""
from __future__ import annotations

import hashlib
import hmac
import html
import json
import re
import threading
import time
from collections import deque
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from starlette.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Route

from .hosted_jobs import ArtifactNotReady, BusyError, JobNotFound

WEB = Path(__file__).with_name("web")
COOKIE = "__Host-vfg-session"
SESSION_SECONDS = 30 * 86400
MIN_PASSWORD = 10
WINDOW = 15 * 60
CLIENT_FAILURES = 5
TOTAL_FAILURES = 30
FORMATS = ("portrait", "landscape", "square")
TOKEN = re.compile(r"[A-Za-z0-9_-]{32,128}", re.ASCII)
LOOPBACK = re.compile(r"http://(?:localhost|127\.0\.0\.1)(?::\d{1,5})?", re.ASCII)
STATIC = {
    "app.js": "text/javascript; charset=utf-8",
    "app.css": "text/css; charset=utf-8",
    "icon-180.png": "image/png",
    "icon-192.png": "image/png",
    "icon-512.png": "image/png",
}
NO_STORE = {
    "Cache-Control": "private, no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Robots-Tag": "noindex, nofollow",
}
# "same-origin" keeps the Origin header on form posts; "no-referrer" would turn it into "null".
PAGE_HEADERS = {**NO_STORE, "Referrer-Policy": "same-origin", "Content-Security-Policy": (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob:; media-src 'self' blob:; "
    "connect-src 'self'; manifest-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
)}
STATE_TEXT = {
    "queued": "En cola. Empieza en cuanto termine el vídeo anterior.",
    "running": "Generando: buscando planos, música y subtítulos.",
    "done": "Tu vídeo está listo.",
    "error": "No se pudo terminar el vídeo, ni siquiera con una versión simplificada. Vuelve a intentarlo en un minuto.",
}


class LoginThrottle:
    """Slow down password guessing per client and in total, without storing anything on disk."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._clients: dict[str, deque] = {}
        self._total: deque = deque()

    def _trim(self, entries, now):
        while entries and now - entries[0] >= WINDOW:
            entries.popleft()

    def allowed(self, client):
        with self._lock:
            now = self._clock()
            self._trim(self._total, now)
            entries = self._clients.get(client)
            if entries is not None:
                self._trim(entries, now)
                if not entries:
                    self._clients.pop(client)
            return len(self._total) < TOTAL_FAILURES and len(entries or ()) < CLIENT_FAILURES

    def failed(self, client):
        with self._lock:
            now = self._clock()
            self._total.append(now)
            self._clients.setdefault(client, deque()).append(now)
            if len(self._clients) > 2048:
                self._clients.pop(next(iter(self._clients)))

    def succeeded(self, client):
        with self._lock:
            self._clients.pop(client, None)


def _session_key(password):
    # Changing the password signs every phone out; restarts of a sleeping free host do not.
    return hmac.new(password.encode(), b"video-free-generator web session v1", hashlib.sha256).digest()


def issue_session(key, now=None):
    expires = int(now if now is not None else time.time()) + SESSION_SECONDS
    signature = hmac.new(key, str(expires).encode(), hashlib.sha256).hexdigest()
    return f"{expires}.{signature}"


def valid_session(key, value, now=None):
    if not isinstance(value, str) or not re.fullmatch(r"\d{1,12}\.[0-9a-f]{64}", value):
        return False
    expires, signature = value.split(".")
    expected = hmac.new(key, expires.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature, expected) and int(expires) > (now if now is not None else time.time())


def _client(request):
    # Behind a hosting proxy the last hop can be an internal address shared by every visitor, so the
    # first entry identifies the phone. A forged entry only escapes the per-client limit; the total
    # limit still caps guessing for everyone.
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded.strip():
        return forwarded.split(",")[0].strip()[:64]
    return request.client.host if request.client else "unknown"


def _page(name, **values):
    text = (WEB/name).read_text(encoding="utf-8")
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    return text


def _https_link(value):
    return value if isinstance(value, str) and value.startswith("https://") and len(value) <= 500 else ""


def _credits(path):
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    result = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        source = row.get("source") if isinstance(row.get("source"), dict) else None
        item = {"scene": row.get("scene") if isinstance(row.get("scene"), int) else None,
                "type": "footage" if source else "graphics"}
        if source:
            for key in ("title", "creator", "license"):
                item[key] = str(source.get(key) or "")[:200]
            item["source_url"] = _https_link(source.get("source_url"))
            item["license_url"] = _https_link(source.get("license_url"))
            item["provider"] = str(source.get("id") or "").split(":")[0][:20]
        result.append(item)
    return result


def web_routes(jobs, origin, password):
    """Routes for the private page. The MCP transport and capability links stay unchanged."""
    if not isinstance(password, str) or len(password) < MIN_PASSWORD:
        raise ValueError(f"Set VFG_WEB_PASSWORD to at least {MIN_PASSWORD} characters to enable the web page.")
    key = _session_key(password)
    throttle = LoginThrottle()
    host = urlsplit(origin).netloc

    def signed_in(request):
        return valid_session(key, request.cookies.get(COOKIE))

    def same_origin(request):
        sent = request.headers.get("origin", "")
        if hmac.compare_digest(sent.encode(), origin.encode()):
            return True
        # Browsers set Sec-Fetch-Site themselves; another site cannot claim "same-origin".
        if sent in ("", "null") and request.headers.get("sec-fetch-site") == "same-origin":
            return True
        # Local testing on this machine, where the browser and server share a loopback host.
        return bool(LOOPBACK.fullmatch(sent)) and request.headers.get("host", "") == urlsplit(sent).netloc

    def login_page(message="", status=200):
        error = f'<p class="error" role="alert">{html.escape(message)}</p>' if message else ""
        return HTMLResponse(_page("login.html", error=error), status_code=status, headers=PAGE_HEADERS)

    def denied(message, status):
        return JSONResponse({"error": message}, status_code=status, headers=NO_STORE)

    async def body_bytes(request, limit):
        data = b""
        async for chunk in request.stream():
            data += chunk
            if len(data) > limit:
                return None
        return data

    async def index(request):
        if not signed_in(request):
            return HTMLResponse(_page("landing.html"), headers=PAGE_HEADERS)
        return HTMLResponse(_page("app.html"), headers=PAGE_HEADERS)

    async def login_form(request):
        if signed_in(request):
            return RedirectResponse("/", status_code=303, headers=NO_STORE)
        return login_page()

    async def login(request):
        if not same_origin(request):
            return login_page("Abre la página desde su propia dirección e inténtalo otra vez.", 403)
        client = _client(request)
        if not throttle.allowed(client):
            return login_page("Demasiados intentos. Espera 15 minutos y vuelve a probar.", 429)
        data = await body_bytes(request, 4096)
        try:
            fields = parse_qs((data or b"").decode("utf-8", "replace"), max_num_fields=4)
        except ValueError:
            fields = {}
        given = (fields.get("password") or [""])[0]
        if data is None or not hmac.compare_digest(given.encode(), password.encode()):
            throttle.failed(client)
            return login_page("Contraseña incorrecta.", 401)
        throttle.succeeded(client)
        response = RedirectResponse("/", status_code=303, headers=NO_STORE)
        response.set_cookie(COOKIE, issue_session(key), max_age=SESSION_SECONDS, path="/",
                            secure=True, httponly=True, samesite="lax")
        return response

    async def logout(request):
        if not same_origin(request):
            return Response(status_code=403, headers=NO_STORE)
        response = RedirectResponse("/", status_code=303, headers=NO_STORE)
        response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="lax")
        return response

    def present(record):
        state = record["state"]
        result = {"job_id": record["job_id"], "state": state, "message": STATE_TEXT.get(state, record.get("message", ""))}
        if state == "done":
            try:
                result["files"] = {name: f"/files/{record['job_id']}/{name}"
                                   for name in ("web.mp4", "video.mp4", "poster.jpg", "captions.vtt")}
                result["credits"] = _credits(jobs.artifact(record["job_id"], "sources.json"))
                if record.get("simplified"):
                    result["simplified"] = str(record["simplified"])[:300]
            except (JobNotFound, ArtifactNotReady, OSError):
                return {"job_id": record["job_id"], "state": "error", "message": "El vídeo ya no está disponible."}
        return result

    async def create(request):
        if not signed_in(request):
            return denied("Vuelve a entrar con tu contraseña.", 401)
        if not same_origin(request):
            return denied("Petición rechazada.", 403)
        data = await body_bytes(request, 8192)
        try:
            payload = json.loads(data or b"")
            if not isinstance(payload, dict):
                raise ValueError
            duration = payload.get("duration", 15)
            frame = payload.get("format", "portrait")
            if frame not in FORMATS:
                raise ValueError
            record = jobs.create(prompt=payload.get("prompt"), duration=duration, format=frame, source="auto",
                                 music=payload.get("music", True), request_id=payload.get("request_id"))
        except BusyError:
            return denied("Hay dos vídeos en marcha. Espera a que termine uno y vuelve a probar.", 429)
        except (ValueError, TypeError):
            return denied("Revisa el texto (1 a 1200 caracteres), la duración (3 a 30 s) y el formato.", 400)
        return JSONResponse(present(record), status_code=202, headers=NO_STORE)

    async def status(request):
        if not signed_in(request):
            return denied("Vuelve a entrar con tu contraseña.", 401)
        job_id = request.path_params["job_id"]
        try:
            if not TOKEN.fullmatch(job_id):
                raise JobNotFound(job_id)
            return JSONResponse(present(jobs.status(job_id)), headers=NO_STORE)
        except (JobNotFound, ValueError):
            return denied("Este vídeo ya no existe. Los vídeos se borran una hora después de terminar.", 404)

    async def manifest(request):
        body = {
            "id": "/", "name": "Video Free Generator", "short_name": "Vídeos", "lang": "es",
            "start_url": "/", "scope": "/", "display": "standalone",
            "background_color": "#faf7f2", "theme_color": "#1f1a17",
            "description": "Escribe una idea y recibe un vídeo corto con música y subtítulos.",
            "icons": [{"src": "/icon-192.png", "sizes": "192x192", "type": "image/png"},
                      {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png"}],
        }
        return Response(json.dumps(body, ensure_ascii=False), media_type="application/manifest+json",
                        headers={"Cache-Control": "public, max-age=3600", "X-Content-Type-Options": "nosniff"})

    def static(name):
        async def serve(request):
            return FileResponse(
                WEB/name, media_type=STATIC[name],
                headers={"Cache-Control": "public, max-age=3600", "X-Content-Type-Options": "nosniff"})
        return serve

    async def sample(request):
        return FileResponse(Path(__file__).with_name("sample.jpg"), media_type="image/jpeg",
                            headers={"Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff"})

    async def logo(request):
        return FileResponse(Path(__file__).with_name("logo.svg"), media_type="image/svg+xml",
                            headers={"Cache-Control": "public, max-age=3600", "X-Content-Type-Options": "nosniff"})

    return [
        Route("/", index),
        Route("/login", login_form, methods=["GET"]),
        Route("/login", login, methods=["POST"]),
        Route("/logout", logout, methods=["POST"]),
        Route("/api/videos", create, methods=["POST"]),
        Route("/api/videos/{job_id}", status),
        Route("/manifest.webmanifest", manifest),
        Route("/logo.svg", logo),
        Route("/sample.jpg", sample),
        *(Route("/" + name, static(name)) for name in STATIC),
    ]
