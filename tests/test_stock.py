import io
import json
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from unittest.mock import patch

from video_free_generator import stock


class VideoResponse(io.BytesIO):
    def __init__(self, value, size=None):
        super().__init__(value)
        self.headers = Message()
        self.headers["Content-Type"] = "video/webm"
        self.headers["Content-Length"] = str(len(value) if size is None else size)


class StockTests(unittest.TestCase):
    def test_commons_accepts_matching_attribution_license(self):
        info = {"LicenseUrl": "http://creativecommons.org/licenses/by/3.0/", "LicenseShortName": "CC BY 3.0"}
        self.assertEqual(stock._license(info), ("CC BY 3.0", "https://creativecommons.org/licenses/by/3.0/"))
        for name, url in [
                ("CC BY-SA 3.0", "https://creativecommons.org/licenses/by-sa/3.0/"),
                ("CC BY-NC 4.0", "https://creativecommons.org/licenses/by/4.0/"),
                ("CC BY 3.0", "https://example.com/licenses/by/3.0/")]:
            with self.subTest(name=name):
                self.assertIsNone(stock._license({"LicenseShortName": name, "LicenseUrl": url}))

    def test_commons_skips_missing_and_restricted_and_retains_credit(self):
        def result(pageid, artist, restrictions, attribution=""):
            return {"index": pageid, "pageid": pageid, "title": f"File:River {pageid}.webm", "videoinfo": [{
                "mime": "video/webm", "size": 20, "height": 720, "url": "https://upload.wikimedia.org/v.webm",
                "descriptionurl": "https://commons.wikimedia.org/wiki/File:River.webm",
                "extmetadata": {k: {"value": value} for k, value in {
                    "LicenseUrl": "https://creativecommons.org/licenses/by/4.0/", "LicenseShortName": "CC BY 4.0",
                    "Artist": artist, "Restrictions": restrictions, "Attribution": attribution}.items()}}]}
        records = [result(1, "", ""), result(2, "Author", "trademark"), result(3, "<b>River Crew</b>", ""),
                   result(4, "Author", "", "© <b>River Crew</b>.<br>Courtesy of City Archives")]
        with patch.object(stock, "_json_request", return_value={"query": {"pages": records}}):
            self.assertEqual([(i["id"], i["creator"]) for i in stock._commons("river")],
                             [("commons:3", "River Crew"), ("commons:4", "© River Crew. Courtesy of City Archives")])

    def test_local_uses_sidecar_and_deduplicates_content(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/"a-truck.mp4").write_bytes(b"same")
            (root/"duplicate-truck.mp4").write_bytes(b"same")
            (root/"untitled.mp4").write_bytes(b"other truck")
            (root/"sea.mp4").write_bytes(b"sea")
            (root/"a-truck.mp4.json").write_text(json.dumps({"creator": "Example Studio"}))
            (root/"untitled.mp4.json").write_text(json.dumps({"title": "Truck crossing bridge"}))
            strongest = stock.find_clip("TRUCK_bridge", root, set(), provider="local", local_dir=root)
            self.assertEqual(strongest["title"], "Truck crossing bridge")
            first = stock.find_clip("truck", root, set(), provider="local", local_dir=root)
            self.assertEqual(first["creator"], "Example Studio")
            second = stock.find_clip("truck", root, {first["id"]}, provider="local", local_dir=root)
            self.assertEqual(second["id"], strongest["id"])
            self.assertIsNone(stock.find_clip("truck", root, {first["id"], second["id"]}, provider="local", local_dir=root))
            self.assertIsNone(stock.find_clip("coffee", root, set(), provider="local", local_dir=root))

    def test_download_is_atomic_and_reuses_cached_clip(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            entry = {"id": "commons:1", "download": "https://upload.wikimedia.org/v.webm"}
            with patch.object(stock, "urlopen", return_value=VideoResponse(b"incomplete", 100)):
                with self.assertRaises(stock.StockError):
                    stock._download(entry, "commons", root)
            self.assertEqual(list(root.iterdir()), [])
            with patch.object(stock, "urlopen", return_value=VideoResponse(b"complete")):
                target = stock._download(entry, "commons", root)
            with patch.object(stock, "urlopen", side_effect=AssertionError("cache used")):
                self.assertEqual(stock._download(entry, "commons", root), target)

    def test_pexels_uses_api_response_with_creator_and_video_url(self):
        response = {"videos": [{"id": 41, "url": "https://www.pexels.com/video/windy-coast-41/",
                                "user": {"name": "Camera operator"}, "video_files": [
                                    {"height": 720, "file_type": "video/mp4",
                                     "link": "https://videos.pexels.com/video-files/41/clip.mp4"}]}]}
        with patch.dict(stock.os.environ, {"PEXELS_API_KEY": "test-key"}), patch.object(
                stock, "_json_request", return_value=response):
            entry = stock._pexels("coast")[0]
        self.assertEqual((entry["title"], entry["creator"], entry["id"]),
                         ("windy coast", "Camera operator", "pexels:41"))


if __name__ == "__main__":
    unittest.main()
