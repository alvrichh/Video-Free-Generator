import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from video_free_generator import comfy_setup


def pinned(folder, name, data):
    return folder, name, len(data), hashlib.sha256(data).hexdigest()


class Response(io.BytesIO):
    def __init__(self, data, status=200):
        super().__init__(data)
        self.status = status


def comfy_folder(root):
    (root/"main.py").write_text("")
    (root/"models").mkdir()
    return root


class ComfySetupTests(unittest.TestCase):
    def test_installs_verified_files_and_reuses_them_offline(self):
        files = [pinned("vae", "v.safetensors", b"vae-bytes"), pinned("text_encoders", "t.safetensors", b"text")]
        with tempfile.TemporaryDirectory() as tmp, patch.object(comfy_setup, "FILES", files):
            root = comfy_folder(Path(tmp))
            bodies = iter([Response(b"vae-bytes"), Response(b"text")])
            with patch.object(comfy_setup, "urlopen", side_effect=lambda *a, **k: next(bodies)):
                installed = comfy_setup.setup_comfy(root, emit=lambda m: None)
            self.assertEqual([p.read_bytes() for p in installed], [b"vae-bytes", b"text"])
            self.assertEqual(installed[0], root.resolve()/"models/vae/v.safetensors")
            with patch.object(comfy_setup, "urlopen", side_effect=AssertionError("unexpected network call")):
                comfy_setup.setup_comfy(root, emit=lambda m: None)
            self.assertEqual(list(root.rglob("*.part")), [])

    def test_resumes_an_interrupted_download_with_a_range_request(self):
        data = b"0123456789abcdef"
        with tempfile.TemporaryDirectory() as tmp, patch.object(comfy_setup, "FILES", [pinned("vae", "v.bin", data)]):
            root = comfy_folder(Path(tmp))
            (root/"models/vae").mkdir()
            (root/"models/vae/v.bin.part").write_bytes(data[:6])
            seen = []

            def opener(request, timeout):
                seen.append(request.get_header("Range"))
                return Response(data[6:], status=206)

            with patch.object(comfy_setup, "urlopen", side_effect=opener):
                comfy_setup.setup_comfy(root, emit=lambda m: None)
            self.assertEqual(seen, ["bytes=6-"])
            self.assertEqual((root/"models/vae/v.bin").read_bytes(), data)

    def test_server_ignoring_the_range_restarts_cleanly(self):
        data = b"complete-file"
        with tempfile.TemporaryDirectory() as tmp, patch.object(comfy_setup, "FILES", [pinned("vae", "v.bin", data)]):
            root = comfy_folder(Path(tmp))
            (root/"models/vae").mkdir()
            (root/"models/vae/v.bin.part").write_bytes(b"comp")
            with patch.object(comfy_setup, "urlopen", return_value=Response(data, status=200)):
                comfy_setup.setup_comfy(root, emit=lambda m: None)
            self.assertEqual((root/"models/vae/v.bin").read_bytes(), data)

    def test_corrupt_download_is_removed_and_reported(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(comfy_setup, "FILES", [pinned("vae", "v.bin", b"good")]):
            root = comfy_folder(Path(tmp))
            with patch.object(comfy_setup, "urlopen", return_value=Response(b"evil")):
                with self.assertRaisesRegex(RuntimeError, "resume"):
                    comfy_setup.setup_comfy(root, emit=lambda m: None)
            self.assertFalse((root/"models/vae/v.bin").exists())
            self.assertEqual(list(root.rglob("*.part")), [])

    def test_existing_file_with_wrong_content_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(comfy_setup, "FILES", [pinned("vae", "v.bin", b"good")]):
            root = comfy_folder(Path(tmp))
            (root/"models/vae").mkdir()
            (root/"models/vae/v.bin").write_bytes(b"mine")
            with patch.object(comfy_setup, "urlopen", side_effect=AssertionError("unexpected network call")):
                with self.assertRaisesRegex(RuntimeError, "does not match"):
                    comfy_setup.setup_comfy(root, emit=lambda m: None)
            self.assertEqual((root/"models/vae/v.bin").read_bytes(), b"mine")

    def test_rejects_a_folder_that_is_not_comfyui(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "ComfyUI"):
                comfy_setup.setup_comfy(Path(tmp), emit=lambda m: None)

    def test_report_names_the_gpu_or_its_absence(self):
        with patch.object(comfy_setup.shutil, "which", return_value=None):
            self.assertIn("no NVIDIA GPU", comfy_setup.report()[0])
        smi = type("Done", (), {"stdout": "NVIDIA GeForce RTX 4070, 12282\n"})()
        with patch.object(comfy_setup.shutil, "which", return_value="nvidia-smi"), \
                patch.object(comfy_setup.subprocess, "run", return_value=smi):
            self.assertEqual(comfy_setup.gpus(), [("NVIDIA GeForce RTX 4070", 12282)])
            self.assertIn("enough", comfy_setup.report()[0])


if __name__ == "__main__":
    unittest.main()
