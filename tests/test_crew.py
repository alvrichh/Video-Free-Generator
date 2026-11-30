import copy
import io
import json
import threading
import unittest
from unittest.mock import patch

from video_free_generator import crew


def storyboard():
    return {"version": 1, "scenes": [
        {"title": "At dawn", "narration": "The parcel is ready.", "duration": 3.25, "lang": "en",
         "query": "sunrise courier", "card": {"label": "Parcels", "value": "12"}},
        {"title": "Book today", "narration": "Book your own ride today.", "duration": 2.75,
         "query": "", "kind": "endcard", "lang": "en"},
    ]}


class ProductionCrewTests(unittest.TestCase):
    def test_six_roles_apply_distinct_rules_and_preserve_script(self):
        source = storyboard()
        original = copy.deepcopy(source)
        plan, report = crew.decide_crew("An upbeat, fast delivery. Subject on the right.", source)
        self.assertEqual(source, original)
        self.assertEqual(set(report["roles"]), {"director","writer","lighting","editor","musician","coordinator"})
        self.assertEqual(report["effective_mode"], "rules")
        for before, after in zip(source["scenes"], plan["scenes"]):
            self.assertEqual({k:v for k,v in after.items() if k not in crew.OPTIONS}, before)
        shot, closing = plan["scenes"]
        self.assertEqual((shot["framing"],shot["look"],shot["cut"],shot["score"]),
                         ("right","warm","straight","upbeat"))
        self.assertEqual((closing["framing"],closing["cut"]), ("center","fade"))
        self.assertEqual(report["roles"]["writer"]["script"][1]["narration"], closing["narration"])
        self.assertEqual(json.loads(json.dumps(report)), report)

    def test_locked_decisions_and_explicit_silence_override_the_council(self):
        source = storyboard()
        source["scenes"][0].update(look="cool", framing="left", score="cinematic", cut="fade")
        for prompt, music in (("Fast", False), ("Carrera sin música", True), ("Fast, no background music", True)):
            with self.subTest(prompt=prompt):
                result, report = crew.decide_crew(prompt, source, music=music, locked=True)
                self.assertEqual([s["score"] for s in result["scenes"]], ["none","none"])
                self.assertEqual([result["scenes"][0][k] for k in ("framing","look","cut")], ["left","cool","fade"])
                self.assertEqual(report["roles"]["writer"]["mode"], "approved-storyboard")
                self.assertTrue(any(r["field"] == "score" and r["chosen"] == "none"
                                    and r["source"] == "constraint" for r in report["resolutions"]))
        source["scenes"][0]["look"] = "magenta"
        with self.assertRaisesRegex(ValueError, "invalid look"):
            crew.decide_crew("",source,locked=True)

    def test_four_parallel_specialists_then_a_separate_coordinator(self):
        source = storyboard()
        barrier = threading.Barrier(4, timeout=5)
        done = set()
        lock = threading.Lock()
        def consult(role, model, context, fields, count):
            self.assertEqual((model,count), ("local:4b",2))
            if role == "coordinator":
                self.assertEqual(done, set(crew.FIELDS))
                return {"rationale": "Retain the cinematic grade across both shots.",
                        "decisions": [{"scene": s["scene"], **{k: vs[-1] for k,vs in s["options"].items()}}
                                      for s in context["scenes"]]}
            barrier.wait()
            proposal = crew._rules(role, "", source["scenes"])
            if role == "director":
                for s in proposal["decisions"]:
                    s["treatment"] = "atmospheric"
            with lock:
                done.add(role)
            return proposal
        with patch.object(crew, "_ask_local", side_effect=consult) as model:
            result, report = crew.decide_crew("Two scenes", source, model="local:4b")
        self.assertEqual(model.call_count, 5)
        self.assertEqual(report["effective_mode"], "ollama")
        self.assertEqual(result["scenes"][0]["cut"], "fade")
        self.assertTrue(any(r["field"] == "cut" and r["source"] == "coordinator" for r in report["resolutions"]))

    def test_bad_specialist_and_out_of_contract_coordinator_fall_back_explicitly(self):
        notices = []
        source = storyboard()
        def consult(role, model, context, fields, count):
            if role == "coordinator":
                return {"rationale":"Force this outcome.", "decisions":[
                    {"scene":i,"look":"purple","score":"upbeat","cut":"fade","framing":"center"} for i in (1,2)]}
            if role == "editor":
                return {"rationale":"Use a fade.", "decisions":[{"scene":1,"cut":"fade"}]*2}
            return crew._rules(role, "", source["scenes"])
        with patch.object(crew, "_ask_local", side_effect=consult):
            result, report = crew.decide_crew("Two scenes",source,model="local",progress=notices.append)
        self.assertEqual(report["effective_mode"], "mixed")
        self.assertEqual(report["roles"]["editor"]["mode"], "rules-fallback")
        self.assertIn("duplicate", report["roles"]["editor"]["reason"])
        self.assertEqual(report["roles"]["coordinator"]["mode"], "rules-fallback")
        self.assertEqual(result["scenes"][0]["look"], "warm")
        self.assertTrue(any("used rules" in msg for msg in notices))

    def test_ollama_transport_uses_local_schema_role_profile_and_bounded_output(self):
        class FakeOpener:
            def open(inner, req, timeout):
                self.assertEqual(req.full_url, "http://127.0.0.1:11434/api/generate")
                payload = json.loads(req.data)
                self.assertIn("lighting profile note", payload["system"])
                self.assertEqual(payload["format"]["properties"]["decisions"]["items"]["properties"]["look"]["enum"],
                                 list(crew.OPTIONS["look"]))
                self.assertLessEqual(payload["options"]["num_predict"],850)
                self.assertLessEqual(timeout,180)
                return io.BytesIO(json.dumps({"response": '{"fixture":1}'}).encode())
        with patch.object(crew.request,"build_opener",return_value=FakeOpener()), \
                patch.object(crew.Path,"read_text",return_value="lighting profile note"):
            self.assertEqual(crew._ask_local("lighting","local",{},crew._fields("lighting"),1),{"fixture":1})
        with self.assertRaisesRegex(ValueError, "downloaded local"):
            crew.decide_crew("Busy town",storyboard(),model="remote:cloud")


if __name__ == "__main__":
    unittest.main()
