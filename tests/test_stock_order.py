import itertools
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from video_free_generator.app import create_video, stock_providers
from video_free_generator.stock import StockError

BRIEF = "Red fox; end with «Stay curious.»"


def fake_render(scenes, dest, **kwargs):
    for name in ("video.mp4", "web.mp4", "captions.vtt", "poster.jpg"):
        (dest/name).write_bytes(b"x")
    (dest/"timeline.json").write_text(json.dumps({"scenes": [{"asset": {}} for _ in scenes]}), encoding="utf-8")


class StockOrderTests(unittest.TestCase):
    """Auto mode: Pexels when its key is set, then Commons, then motion graphics."""

    def cut(self, finder, key="key"):
        with tempfile.TemporaryDirectory() as temp, \
                patch.dict(os.environ, {"PEXELS_API_KEY": key}), \
                patch("video_free_generator.stock.find_clip", side_effect=finder), \
                patch("video_free_generator.render.render", side_effect=fake_render):
            out = Path(temp)/"cut"
            create_video(BRIEF, output=out, model="basic", voice="none", duration=3, size=(320, 180), fps=12)
            return json.loads((out/"sources.json").read_text(encoding="utf-8"))

    def test_provider_order_depends_on_the_key(self):
        with patch.dict(os.environ, {"PEXELS_API_KEY": "key"}):
            self.assertEqual(stock_providers("auto"), ["pexels", "commons"])
        with patch.dict(os.environ, {"PEXELS_API_KEY": "  "}):
            self.assertEqual(stock_providers("auto"), ["commons"])
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(stock_providers("auto"), ["commons"])
        self.assertEqual(stock_providers("pexels"), ["pexels"])

    def test_pexels_failure_falls_back_to_commons_then_graphics(self):
        asked = []

        def finder(query, cache, used, *, provider, local_dir=None):
            asked.append(provider)
            if provider == "pexels":
                raise StockError("api.pexels.com returned HTTP 429 (Too Many Requests)")
            return None

        sources = self.cut(finder, key="secret-key-value")
        self.assertTrue(asked)
        self.assertEqual(asked, ["pexels", "commons"] * (len(asked) // 2))
        self.assertTrue(all(shot["type"] == "graphics" for shot in sources))
        self.assertNotIn("secret-key-value", json.dumps(sources))

    def test_pexels_clip_is_used_without_asking_commons(self):
        asked, ids = [], itertools.count()

        def finder(query, cache, used, *, provider, local_dir=None):
            asked.append(provider)
            return {"id": f"pexels:{next(ids)}", "path": "", "title": "Fox", "creator": "A",
                    "source_url": "", "license": "Pexels License", "license_url": ""}

        sources = self.cut(finder)
        self.assertEqual(set(asked), {"pexels"})
        self.assertTrue(sources[0]["source"]["id"].startswith("pexels:"))

    def test_a_found_clip_clears_an_earlier_provider_note(self):
        ids = itertools.count()

        def finder(query, cache, used, *, provider, local_dir=None):
            if provider == "pexels":
                raise StockError("pexels unavailable")
            return {"id": f"commons:{next(ids)}", "path": "", "title": "Fox", "creator": "A",
                    "source_url": "", "license": "CC0 1.0", "license_url": ""}

        sources = self.cut(finder)
        self.assertEqual(sources[0]["type"], "footage")
        self.assertIsNone(sources[0]["note"])


if __name__ == "__main__":
    unittest.main()
