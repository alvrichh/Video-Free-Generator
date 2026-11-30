import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from video_free_generator import voice_setup


def pinned(name, data):
    return name, len(data), hashlib.sha256(data).hexdigest()


class VoiceSetupTests(unittest.TestCase):
    def test_correct_files_reused_and_missing_file_installed(self):
        names = [pinned("model.onnx", b"model"), pinned("voices.bin", b"voices")]
        with tempfile.TemporaryDirectory() as tmp, patch.object(voice_setup, "FILES", names):
            root = Path(tmp)
            (root/"model.onnx").write_bytes(b"model")
            with patch.object(voice_setup, "urlopen", return_value=io.BytesIO(b"voices")) as download:
                self.assertEqual(voice_setup.setup_voice(root), root.resolve())
                self.assertEqual(download.call_count, 1)
            with patch.object(voice_setup, "urlopen", side_effect=AssertionError("unexpected network call")):
                voice_setup.setup_voice(root)
            self.assertEqual((root/"voices.bin").read_bytes(), b"voices")

    def test_failed_download_preserves_existing_file_and_cleans_part(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(voice_setup, "FILES", [pinned("model.onnx", b"new!")]):
            root = Path(tmp)
            target = root/"model.onnx"
            target.write_bytes(b"prev")
            for data in (b"bad!", b"short or long"):
                with patch.object(voice_setup, "urlopen", return_value=io.BytesIO(data)):
                    with self.assertRaises(RuntimeError):
                        voice_setup.setup_voice(root)
                self.assertEqual(target.read_bytes(), b"prev")
                self.assertEqual(list(root.glob("*.part")), [])
