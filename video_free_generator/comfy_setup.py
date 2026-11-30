"""Download the three pinned Wan 2.2 TI2V-5B files into a ComfyUI folder and report the GPU."""
from __future__ import annotations

import hashlib
import shutil
import subprocess
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BASE = "https://huggingface.co/Comfy-Org/Wan-2.2/resolve/main/split_files"
# (folder inside ComfyUI/models, file name, bytes, SHA-256) from the Comfy-Org/Wan-2.2 repository.
FILES = (
    ("vae", "wan2.2_vae.safetensors", 1409400960,
     "e40321bd36b9709991dae2530eb4ac303dd168276980d3e9bc4b6e2b75fed156"),
    ("text_encoders", "umt5_xxl_fp8_e4m3fn_scaled.safetensors", 6735906897,
     "c3355d30191f1f066b26d93fba017ae9809dce6c627dda5f6a66eaa651204f68"),
    ("diffusion_models", "wan2.2_ti2v_5B_fp16.safetensors", 9999658848,
     "456f901338bd9eadbded3828b819109a9b68e8a525ca5cf8d0049a69fcfeca1e"),
)
BLOCK = 8 * 1024 * 1024
MIN_VRAM_MB = 8 * 1024


def _digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(BLOCK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def gpus():
    """Return [(name, MiB)] for NVIDIA GPUs that nvidia-smi reports, or [] when there is none."""
    tool = shutil.which("nvidia-smi")
    if not tool:
        return []
    try:
        out = subprocess.run([tool, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=20, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    found = []
    for line in out.splitlines():
        name, _, memory = line.rpartition(",")
        if name.strip() and memory.strip().isdigit():
            found.append((name.strip(), int(memory)))
    return found


def _fetch(folder, name, size, part, emit):
    """Append to a partial file, resuming where an interrupted download stopped."""
    have = part.stat().st_size if part.exists() else 0
    if have > size:
        part.unlink()
        have = 0
    if have == size:
        return
    headers = {"User-Agent": "Video-Free-Generator/1.0"}
    if have:
        headers["Range"] = f"bytes={have}-"
    try:
        response = urlopen(Request(f"{BASE}/{folder}/{name}", headers=headers), timeout=60)
    except HTTPError as exc:
        if exc.code == 416 and have:
            part.unlink()
        raise
    with response:
        if have and getattr(response, "status", 200) != 206:
            have = 0  # The server ignored the range; start again.
        with part.open("ab" if have else "wb") as file:
            count, step = have, size // 20 or 1
            mark = count // step
            for chunk in iter(lambda: response.read(BLOCK), b""):
                count += len(chunk)
                if count > size:
                    raise ValueError(f"{name} is larger than the pinned file")
                file.write(chunk)
                if count // step > mark:
                    mark = count // step
                    emit(f"  {name}: {count * 100 // size}%")


def setup_comfy(comfy_dir: Path, emit=print) -> list[Path]:
    """Install the three verified model files; finished files are kept and re-checked, partial ones resumed."""
    root = Path(comfy_dir).expanduser().resolve()
    if not (root/"main.py").is_file() or not (root/"models").is_dir():
        raise ValueError(f"{root} does not look like a ComfyUI folder (main.py and models/ are missing).")
    installed = []
    for folder, name, size, expected in FILES:
        target = root/"models"/folder/name
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_file() and target.stat().st_size == size:
            emit(f"Checking {name}")
            if _digest(target) == expected:
                installed.append(target)
                continue
            raise RuntimeError(f"{target} exists but does not match the pinned SHA-256. Move it away and run again.")
        part = target.with_name(name + ".part")
        emit(f"Downloading {name} ({size / 1e9:.1f} GB) to models/{folder}/")
        try:
            _fetch(folder, name, size, part, emit)
            if part.stat().st_size != size or _digest(part) != expected:
                part.unlink(missing_ok=True)
                raise ValueError(f"{name} did not match the pinned size or SHA-256")
        except (OSError, HTTPException, ValueError) as exc:
            raise RuntimeError(f"Could not install {name}: {exc}. Run the command again to resume.") from exc
        part.replace(target)
        installed.append(target)
    return installed


def report(comfy_dir: Path | None = None) -> list[str]:
    """Plain lines describing the GPU and, when a folder is given, which model files are in place."""
    lines = []
    found = gpus()
    if not found:
        lines.append("GPU: no NVIDIA GPU found. Wan 2.2 needs one; on a CPU a five-second shot can take days.")
    for name, memory in found:
        verdict = "enough for the 5B workflow" if memory >= MIN_VRAM_MB else "below 8 GB; lower width, height and length"
        lines.append(f"GPU: {name}, {memory / 1024:.0f} GB VRAM ({verdict})")
    if comfy_dir is not None:
        root = Path(comfy_dir).expanduser().resolve()
        for folder, name, size, _ in FILES:
            path = root/"models"/folder/name
            state = "ready" if path.is_file() and path.stat().st_size == size else "missing"
            lines.append(f"{state:>7}  models/{folder}/{name}")
    return lines
