"""Install the pinned Kokoro v1 ONNX model and voices, verifying both files."""
from __future__ import annotations

import hashlib
import tempfile
from http.client import HTTPException
from pathlib import Path
from urllib.request import Request, urlopen


RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
FILES = (
    ("kokoro-v1.0.onnx", 325532387, "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5"),
    ("voices-v1.0.bin", 28214398, "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"),
)
BLOCK = 1024 * 1024


def _digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(BLOCK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def setup_voice(directory: Path) -> Path:
    """Return a directory containing two verified model files; repeat calls also work offline."""
    directory = Path(directory).expanduser().resolve()
    directory.mkdir(parents=True, exist_ok=True)
    for name, size, expected in FILES:
        target = directory / name
        if target.is_file() and target.stat().st_size == size and _digest(target) == expected:
            continue
        request = Request(f"{RELEASE}/{name}", headers={"User-Agent": "Video-Free-Generator/1.0"})
        temp = None
        try:
            with urlopen(request, timeout=45) as response:
                digest = hashlib.sha256()
                count = 0
                with tempfile.NamedTemporaryFile(dir=directory, prefix=name+".", suffix=".part", delete=False) as file:
                    temp = Path(file.name)
                    for chunk in iter(lambda: response.read(BLOCK), b""):
                        count += len(chunk)
                        if count > size:
                            raise ValueError(f"{name} exceeds the expected download size")
                        file.write(chunk)
                        digest.update(chunk)
            if count != size or digest.hexdigest() != expected:
                raise ValueError(f"{name} did not match the pinned Kokoro release (size or SHA-256)")
            temp.replace(target)
        except (OSError, HTTPException, ValueError) as exc:
            raise RuntimeError(f"Could not install Kokoro file {name}: {exc}") from exc
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
    return directory
