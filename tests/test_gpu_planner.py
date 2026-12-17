import json
import unittest
from unittest.mock import patch

from video_free_generator import gpu_planner
from video_free_generator.crew import decide_crew
from video_free_generator.planner import make_plan


class RecommendTests(unittest.TestCase):
    def test_no_gpu_recommends_small_cpu_model(self):
        pick = gpu_planner.recommend(0, ram_gb=16)
        self.assertEqual(pick['model'], 'Qwen3-4B-GGUF')
        self.assertIn('No usable GPU', pick['verdict'])

    def test_12gb_gpu_offloads_moe_experts_to_ram(self):
        pick = gpu_planner.recommend(12 * 1024, ram_gb=32)
        self.assertEqual(pick['model'], gpu_planner.MOE_REPO)
        self.assertGreater(pick['offload_gb'], 0)
        self.assertLessEqual(pick['size_gb'] + 2, 12 + 26)

    def test_big_gpu_takes_bigger_quant(self):
        small = gpu_planner.recommend(12 * 1024, ram_gb=32)
        big = gpu_planner.recommend(24 * 1024, ram_gb=64)
        self.assertGreater(big['size_gb'], small['size_gb'])

    def test_tiny_ram_warns_instead_of_promising(self):
        pick = gpu_planner.recommend(8 * 1024, ram_gb=8)
        self.assertIn('exceeds', pick['verdict'])


class _Reply:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode()

    def read(self, _limit=-1):
        return self.payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _chat_payload(content):
    return {'choices': [{'message': {'content': content}}]}


class ChatJsonTests(unittest.TestCase):
    def test_schema_and_fenced_json(self):
        seen = {}

        def fake_open(req, timeout=None):
            seen['url'] = req.full_url
            seen['body'] = json.loads(req.data)
            return _Reply(_chat_payload('```json\n{"ok": true}\n```'))

        with patch.object(gpu_planner.request, 'build_opener') as opener:
            opener.return_value.open.side_effect = fake_open
            reply = gpu_planner.chat_json('sys', 'user', url='http://gpu-box:8080',
                                          schema={'type': 'object'})
        self.assertEqual(reply, {'ok': True})
        self.assertEqual(seen['url'], 'http://gpu-box:8080/v1/chat/completions')
        self.assertEqual(seen['body']['response_format']['type'], 'json_schema')

    def test_bad_origin_rejected(self):
        with self.assertRaises(ValueError):
            gpu_planner.origin_of('gpu-box:8080/path')


class BackendWiringTests(unittest.TestCase):
    def test_planner_uses_llamacpp_backend(self):
        scenes = {'scenes': [{'title': 'Fox', 'narration': 'A red fox runs.',
                              'query': 'red fox', 'lang': 'en'}]}
        with patch('video_free_generator.gpu_planner.chat_json', return_value=scenes) as chat:
            plan = make_plan('A 9-second video about a fox', backend='llamacpp',
                             llamacpp_url='http://127.0.0.1:8080')
        self.assertTrue(chat.called)
        self.assertEqual(plan['scenes'][0]['title'], 'Fox')

    def test_crew_reports_llamacpp_mode(self):
        plan = {'version': 1, 'scenes': [
            {'title': 'One', 'narration': 'First.', 'query': 'town', 'lang': 'en', 'duration': 3},
            {'title': 'Two', 'narration': 'Second.', 'query': 'river', 'lang': 'en', 'duration': 3}]}

        def fake_chat(system, user, **kwargs):
            fields = kwargs['schema']['properties']['decisions']['items']['properties']
            decision = {}
            for name, spec in fields.items():
                decision[name] = spec['enum'][0] if 'enum' in spec else 1
            return {'rationale': 'Because.', 'decisions': [dict(decision, scene=1),
                                                           dict(decision, scene=2)]}

        with patch('video_free_generator.gpu_planner.chat_json', side_effect=fake_chat):
            _revised, report = decide_crew('Two scenes', plan, backend='llamacpp')
        self.assertEqual(report['mode'], 'llamacpp')
        self.assertEqual(report['effective_mode'], 'llamacpp')


if __name__ == '__main__':
    unittest.main()
