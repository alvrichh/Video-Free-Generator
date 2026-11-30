"""Find reusable video and retain its provenance. Uses only Python's standard library."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from html.parser import HTMLParser
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen


USER_AGENT = "Video-Free-Generator/1.0 (https://github.com/alvrichh/Video-Free-Generator)"
MAX_BYTES = 96 * 1024 * 1024
NETWORK_TIMEOUT = 20
VIDEO_SUFFIXES = {".webm", ".mp4", ".mov", ".ogv", ".mkv", ".m4v"}
CREDIT_KEYS = ("id", "title", "creator", "source_url", "license", "license_url")


class StockError(RuntimeError):
    """The provider, credentials, or files need attention."""


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.chunks = []

    def handle_data(self, data):
        self.chunks.append(data)

    def handle_starttag(self, tag, attrs):
        if tag in {"p", "div", "br", "li"}:
            self.chunks.append(" ")

    def handle_endtag(self, tag):
        if tag in {"p", "div", "li"}:
            self.chunks.append(" ")


def _plain(html):
    parser = _Text()
    parser.feed(str(html or ""))
    return " ".join("".join(parser.chunks).split())


def _json_request(url, params, api_key=None):
    request = Request(url + "?" + urlencode(params), headers={"User-Agent": USER_AGENT})
    if api_key:
        request.add_unredirected_header("Authorization", api_key)
    try:
        with urlopen(request, timeout=NETWORK_TIMEOUT) as response:
            return json.load(response)
    except HTTPError as exc:
        raise StockError(f"{urlsplit(url).netloc} returned HTTP {exc.code} ({exc.reason})") from exc
    except (OSError, URLError, HTTPException, ValueError) as exc:
        raise StockError(f"Could not read the {urlsplit(url).netloc} API: {exc}") from exc


def _license(meta):
    name = meta.get("LicenseShortName", "")
    address = urlsplit(meta.get("LicenseUrl", ""))
    if name.lower() == "public domain" and meta.get("Copyrighted", "").lower() == "false":
        return "Public domain", "https://creativecommons.org/publicdomain/mark/1.0/"
    if address.hostname not in {"creativecommons.org", "www.creativecommons.org"}:
        return None
    path = address.path.lower().rstrip("/")
    if path == "/publicdomain/zero/1.0" and "cc0" in name.lower():
        return "CC0 1.0", "https://creativecommons.org/publicdomain/zero/1.0/"
    match = re.fullmatch(r"/licenses/by/(1\.0|2\.0|2\.5|3\.0|4\.0)(/[a-z]{2}(?:-[a-z]+)?)?", path)
    if match and re.fullmatch(r"CC BY " + re.escape(match[1]) + r"(?: [A-Z-]+)?", name, re.I):
        return name, f"https://creativecommons.org{path}/"
    return None


def _media_url(url, provider):
    parts = urlsplit(url)
    hosts = {"commons": {"upload.wikimedia.org"}, "pexels": {"videos.pexels.com", "player.vimeo.com"}}
    return parts.scheme == "https" and parts.hostname in hosts[provider]


def _commons_file(info):
    original = info.get("url", "")
    choices = []
    for version in info.get("derivatives", []):
        address = version.get("src", "")
        mime = version.get("type", "").split(";")[0]
        if not mime.startswith("video/") or not _media_url(address, "commons"):
            continue
        if Path(urlsplit(address).path).suffix.lower() not in VIDEO_SUFFIXES:
            continue
        height = version.get("height", 0)
        bitrate = version.get("bandwidth", 0)
        estimated_bytes = (bitrate or 0) * (info.get("duration") or 0) / 8
        if estimated_bytes > MAX_BYTES or (address.split("?")[0] == original.split("?")[0] and info.get("size", 0) > MAX_BYTES):
            continue
        if height >= 240:
            choices.append((abs(720 - height), address))
    if _media_url(original, "commons") and 0 < info.get("size", 0) <= MAX_BYTES:
        choices.append((abs(720 - info.get("height", 0)), original))
    return min(choices)[1] if choices else None


def _commons(query):
    result = _json_request("https://commons.wikimedia.org/w/api.php", {
        "action": "query", "format": "json", "formatversion": 2, "generator": "search",
        "gsrnamespace": 6, "gsrlimit": 24, "gsrsearch": "filetype:video " + query,
        "prop": "videoinfo", "viprop": "url|mime|size|extmetadata|derivatives",
        "uselang": "en", "maxlag": 5,
    })
    if "error" in result:
        raise StockError("Commons search: " + result["error"].get("info", "unknown error"))
    candidates = []
    terms = set(re.findall(r"\w+", query.lower()))
    for page in result.get("query", {}).get("pages", []):
        info = next(iter(page.get("videoinfo", [])), {})
        mime = info.get("mime", "")
        if not (mime.startswith("video/") or (mime == "application/ogg" and info.get("height", 0) > 0)):
            continue
        raw = info.get("extmetadata", {})
        meta = {k: _plain(raw.get(k, {}).get("value", "")) for k in (
            "LicenseUrl", "LicenseShortName", "Copyrighted", "Artist", "Attribution", "Restrictions")}
        license_info = _license(meta)
        if not license_info or meta["Restrictions"]:
            continue
        creator = meta["Attribution"] or meta["Artist"]
        if not creator and license_info[0].startswith("CC BY"):
            continue
        address = _commons_file(info)
        if not address:
            continue
        title = page["title"].removeprefix("File:")
        match = len(terms & set(re.findall(r"\w+", title.lower())))
        item = {"id": f"commons:{page['pageid']}", "title": title, "creator": creator or "Unspecified",
                "source_url": info["descriptionurl"], "license": license_info[0], "license_url": license_info[1],
                "download": address}
        candidates.append((-match, page.get("index", 999), item))
    return [x[2] for x in sorted(candidates, key=lambda x: (x[0], x[1]))]


def _pexels(query):
    key = os.environ.get("PEXELS_API_KEY")
    if not key:
        raise StockError("The pexels provider requires a free PEXELS_API_KEY. Commons works without a key.")
    result = _json_request("https://api.pexels.com/videos/search", {"query": query, "per_page": 24}, key)
    if "videos" not in result:
        raise StockError("Unexpected response from the Pexels video API")
    choices = []
    for video in result["videos"]:
        files = [f for f in video.get("video_files", []) if f.get("file_type") == "video/mp4"
                 and _media_url(f.get("link", ""), "pexels") and f.get("height")]
        if not files:
            continue
        selection = min(files, key=lambda f: abs(f["height"] - 720))
        page = video["url"]
        slug = urlsplit(page).path.strip("/").split("/")[-1]
        title = re.sub(r"-?\d+$", "", slug).replace("-", " ").strip() or f"Video {video['id']}"
        choices.append({"id": f"pexels:{video['id']}", "title": title, "creator": video["user"]["name"],
                        "source_url": page, "license": "Pexels License", "license_url": "https://www.pexels.com/license/",
                        "download": selection["link"]})
    return choices


def _store_catalog(path, entries):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            json.dump(entries, handle, ensure_ascii=False)
        except BaseException:
            handle.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _catalog(provider, query, cache):
    digest = hashlib.sha256(f"{provider}\n{query}".encode()).hexdigest()
    path = cache / f"search-{digest}.json"
    if path.is_file():
        try:
            entries = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(entries, list) and all(isinstance(e, dict) and
                    all(isinstance(e.get(k), str) for k in (*CREDIT_KEYS, "download")) for e in entries):
                return entries
        except (ValueError, OSError):
            pass
    entries = (_commons if provider == "commons" else _pexels)(query)
    if entries:
        _store_catalog(path, entries)
    return entries


def _download(item, provider, cache):
    url = item["download"]
    if not _media_url(url, provider):
        raise StockError(f"Unexpected {provider} download host")
    suffix = Path(urlsplit(url).path).suffix.lower()
    if suffix not in VIDEO_SUFFIXES:
        suffix = ".mp4" if provider == "pexels" else ".webm"
    digest = hashlib.sha256(item["id"].encode()).hexdigest()
    target = cache / (digest + suffix)
    if target.is_file() and target.stat().st_size:
        return target.resolve()
    tmp = None
    try:
        with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=NETWORK_TIMEOUT) as response:
            expected = int(response.headers.get("Content-Length", 0))
            if expected > MAX_BYTES:
                raise StockError("Video exceeds the per-file download limit")
            mime = response.headers.get_content_type()
            if not (mime.startswith("video/") or mime in {"application/octet-stream", "application/ogg"}):
                raise StockError(f"Expected a video download, received {mime}")
            with tempfile.NamedTemporaryFile("wb", dir=cache, delete=False) as handle:
                tmp = Path(handle.name)
                total = 0
                while chunk := response.read(256 * 1024):
                    total += len(chunk)
                    if total > MAX_BYTES:
                        raise StockError("Video exceeds the per-file download limit")
                    handle.write(chunk)
        if not total or (expected and total != expected):
            raise StockError("Incomplete video download")
        tmp.replace(target)
        return target.resolve()
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def _local_credits(path):
    info = {"title": path.stem, "creator": "User supplied", "source_url": "", "license": "User supplied",
            "license_url": ""}
    sidecar = path.with_name(path.name + ".json")
    if sidecar.exists():
        try:
            data = json.loads(sidecar.read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict):
                raise ValueError("expected an object")
            for key in info:
                if key in data:
                    if not isinstance(data[key], str):
                        raise ValueError(f"{key} must be a string")
                    info[key] = data[key]
        except (OSError, ValueError) as exc:
            raise StockError(f"Invalid local clip credits in {sidecar.name}: {exc}") from exc
    return info


def _local(query, directory, used):
    if directory is None or not Path(directory).is_dir():
        raise StockError("The local provider requires a directory containing your video files.")
    terms = set(re.findall(r"[^\W_]+", query.casefold()))
    if not terms:
        return None
    matches = []
    for path in Path(directory).iterdir():
        if not path.is_file() or path.suffix.lower() not in VIDEO_SUFFIXES:
            continue
        info = _local_credits(path)
        words = re.findall(r"[^\W_]+", (path.stem + " " + info["title"]).casefold())
        score = len(terms.intersection(words))
        if score:
            matches.append((score, path, info))
    for _, path, info in sorted(matches, key=lambda match: (-match[0], match[1].name.casefold())):
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
        identity = "local:" + digest.hexdigest()
        if identity not in used:
            return {"path": str(path.resolve()), "id": identity, **info}
    return None


def find_clip(query: str, cache: Path, used: set[str], *, provider: str = "commons",
              local_dir: Path | None = None) -> dict | None:
    """Return one unused clip and publication credits. Callers record the ID after accepting the clip."""
    if provider == "local":
        return _local(query, local_dir, used)
    if provider not in {"commons", "pexels"}:
        raise StockError(f"Unknown stock footage provider: {provider}")
    query = " ".join(query.split())
    if not query:
        return None
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    failures = []
    for item in _catalog(provider, query, cache):
        if item["id"] in used:
            continue
        try:
            path = _download(item, provider, cache)
        except HTTPError as exc:
            if exc.code in (401, 403, 429):
                raise StockError(f"{provider} download HTTP {exc.code}. Try again later or choose local footage.") from exc
            failures.append(str(exc))
        except (OSError, HTTPException, ValueError, StockError) as exc:
            failures.append(str(exc))
        else:
            return {"path": str(path), **{key: item[key] for key in CREDIT_KEYS}}
        if len(failures) >= 3:
            break
    if failures:
        raise StockError(f"No {provider} video could be downloaded: {failures[-1]}")
    return None
