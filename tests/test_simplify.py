import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from video_free_generator.hosted_jobs import FILES, RenderJobs, _worker
from video_free_generator.planner import make_plan
from video_free_generator.simplify import keyword_plan, keywords

TRANSLATION = ("Crea un vídeo horizontal de 15 segundos en inglés sobre camiones cruzando el mar de Irlanda. "
               "Usa música y entrega el MP4 y los créditos")
CROWDED = ("Hola!! 😀 quiero un video para mi tienda de ropa, que salga gente feliz comprando, la ropa colgada, "
           "el escaparate, una chica probándose un vestido, el probador, la caja, la bolsa, la calle, el logo, "
           "la puerta, el cartel, las rebajas, el final con descuento")


class KeywordPlanTests(unittest.TestCase):
    def test_briefs_the_planner_rejects_still_get_a_valid_plan(self):
        for brief in (TRANSLATION, CROWDED):
            with self.subTest(brief=brief[:30]), self.assertRaises(ValueError):
                make_plan(brief)
        plan, words = keyword_plan(TRANSLATION, 15)
        self.assertEqual(words[:2], ["camiones", "cruzando"])
        self.assertEqual(plan["scenes"][0]["query"], "trucks")
        self.assertEqual(plan["scenes"][2]["query"], "sea trucks")
        self.assertAlmostEqual(sum(s["duration"] for s in plan["scenes"]), 15)
        plan, words = keyword_plan(CROWDED, 10)
        self.assertLessEqual(len(plan["scenes"]), 5)
        self.assertEqual(words[0], "tienda")

    def test_requests_formats_and_style_words_are_dropped(self):
        words = keywords("Hazme un vídeo vertical para Instagram de mi perro jugando en la playa, que sea bonito")
        self.assertEqual(words, ["perro", "jugando", "playa"])
        self.assertNotIn("narración", keywords("Narración: «Entrena fuerte.»; pesas; gimnasio"))

    def test_closing_line_is_kept_and_an_empty_brief_still_renders(self):
        plan, _ = keyword_plan("Una panadería al amanecer. Termina con «Te esperamos».", 12)
        self.assertEqual(plan["scenes"][-1]["kind"], "endcard")
        self.assertEqual(plan["scenes"][-1]["narration"], "Te esperamos")
        plan, words = keyword_plan("¡¡¡ 123 !!!", 5)
        self.assertEqual(words, [])
        self.assertEqual(plan["scenes"][0]["title"], "Tu vídeo")


class WorkerRescueTests(unittest.TestCase):
    def test_worker_falls_back_to_keywords_and_records_them(self):
        calls = []

        def fake_create(prompt, *, storyboard=None, source, output, **kwargs):
            calls.append(("keywords" if storyboard else "brief", source))
            if not storyboard:
                raise ValueError("planner rejected the brief")
            output.mkdir()
            (output/"sources.json").write_text("[]", encoding="utf-8")
            scenes = json.loads(Path(storyboard).read_text(encoding="utf-8"))["scenes"]
            self.assertEqual(scenes[0]["query"], "trucks")

        with tempfile.TemporaryDirectory() as temp, \
                patch("video_free_generator.app.create_video", side_effect=fake_create):
            _worker({"prompt": TRANSLATION, "duration": 10, "format": "portrait", "source": "auto", "music": True},
                    Path(temp))
            simplified = (Path(temp)/"output/simplified.txt").read_text(encoding="utf-8")
        # The rejected brief is not retried with graphics: the planner would reject it again.
        self.assertEqual(calls, [("brief", "auto"), ("keywords", "auto")])
        self.assertTrue(simplified.startswith("camiones, cruzando"))

    def test_light_mode_goes_straight_to_keywords_and_graphics(self):
        calls = []

        def fake_create(prompt, *, storyboard=None, source, output, **kwargs):
            calls.append(("keywords" if storyboard else "brief", source))
            output.mkdir()
            (output/"sources.json").write_text("[]", encoding="utf-8")

        with tempfile.TemporaryDirectory() as temp, \
                patch("video_free_generator.app.create_video", side_effect=fake_create):
            _worker({"prompt": "Un perro en la playa", "duration": 5, "format": "square", "source": "auto",
                     "music": False, "light": True}, Path(temp))
        self.assertEqual(calls, [("keywords", "graphics")])


class QueueRetryTests(unittest.TestCase):
    def test_a_failed_render_is_retried_once_in_light_mode(self):
        seen = []

        def runner(request, output, cache):
            seen.append(bool(request.get("light")))
            if not request.get("light"):
                raise RuntimeError("time budget exceeded")
            output.mkdir()
            for name in FILES:
                (output/name).write_bytes(b"x")
            (output/"simplified.txt").write_text("perro, playa", encoding="utf-8")

        with tempfile.TemporaryDirectory() as temp,                 self.assertLogs("video_free_generator.hosted_jobs", "WARNING") as logs:
            queue = RenderJobs(Path(temp), runner=runner)
            try:
                token = queue.create("Un perro secreto en la playa")["job_id"]
                for _ in range(250):
                    status = queue.status(token)
                    if status["state"] in ("done", "error"):
                        break
                    time.sleep(.02)
            finally:
                queue.close()
        self.assertEqual(seen, [False, True])
        self.assertEqual(status["state"], "done")
        self.assertEqual(status["simplified"], "perro, playa")
        self.assertIn("time budget exceeded", logs.output[0])
        self.assertNotIn("secreto", " ".join(logs.output))

if __name__ == "__main__":
    unittest.main()
