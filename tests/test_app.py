import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib import error, request

from video_free_generator.app import create_video
from video_free_generator.local_planner import choose_model
from video_free_generator.stock import StockError
from video_free_generator.studio import make_server


class IntegrationTests(unittest.TestCase):
    def test_auto_fallback_is_visible_and_existing_output_is_preserved(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'cut'
            with patch('video_free_generator.stock.find_clip', side_effect=StockError('test provider unavailable')):
                create_video('Red fox; end with «Stay curious.»', output=path, model='basic', voice='none',
                             duration=3, size=(320,180), fps=12)
            evidence = json.loads((path/'sources.json').read_text(encoding='utf-8'))
            crew = json.loads((path/'crew.json').read_text(encoding='utf-8'))
            actual = json.loads((path/'timeline.json').read_text(encoding='utf-8'))
            self.assertEqual(set(crew['roles']),{'writer','director','lighting','editor','musician','coordinator'})
            for decision, scene in zip(crew['decisions'],actual['scenes'],strict=True):
                for field in ('framing','look','score','cut'):
                    self.assertEqual(scene[field], decision[field], field)
            self.assertIn('unavailable',evidence[0]['note'])
            self.assertEqual(evidence[0]['type'],'graphics')
            self.assertEqual((path/'web.mp4').read_bytes()[4:8],b'ftyp')
            before = (path/'web.mp4').stat().st_size
            with self.assertRaises(FileExistsError):
                create_video('Other prompt', output=path)
            self.assertEqual((path/'web.mp4').stat().st_size,before)

    def test_strict_provider_failure_leaves_no_partial_cut(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'cut'
            with patch('video_free_generator.stock.find_clip', return_value=None):
                with self.assertRaisesRegex(ValueError,'No unused commons'):
                    create_video('Red fox', source='commons', model='basic', output=path)
            self.assertFalse(path.exists())

    def test_storyboard_keeps_user_creative_choices_and_silence(self):
        from video_free_generator.app import direct_video
        scene = dict(title='Exact copy.', narration='Exact copy.', query='', duration=3,
                     framing='right', look='cool', score='upbeat', cut='fade')
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'locked.json'
            path.write_text(json.dumps({'version':1,'scenes':[scene]}),encoding='utf-8')
            plan, report = direct_video(storyboard=path, model='basic', music=False)
            final = plan['scenes'][0]
            for k in ('title','narration','framing','look','cut','duration'):
                self.assertEqual(scene[k], final[k])
            self.assertEqual(final['score'],'none')
            self.assertEqual(report['roles']['writer']['mode'],'approved-storyboard')

    def test_local_studio_serves_installed_poster_and_checks_new_jobs(self):
        with tempfile.TemporaryDirectory() as temp, make_server(0,temp) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f'http://127.0.0.1:{server.server_port}'
            client = request.build_opener(request.ProxyHandler({}))
            try:
                with client.open(base+'/') as page:
                    self.assertIn('Generar vídeo',page.read().decode())
                with client.open(base+'/sample.jpg') as poster:
                    self.assertEqual(poster.read(2),b'\xff\xd8')
                with self.assertRaises(error.HTTPError) as attempt:
                    client.open(request.Request(base+'/jobs', data=b'{}'))
                self.assertEqual(attempt.exception.code,403)
                with self.assertRaises(error.HTTPError):
                    client.open(base+'/jobs/fake/README.md')
            finally:
                server.shutdown()
                thread.join()

    def test_explicit_basic_mode_never_probes_another_service(self):
        with patch('urllib.request.build_opener', side_effect=AssertionError):
            self.assertIsNone(choose_model('basic'))
            self.assertEqual(choose_model('local-model:4b'),'local-model:4b')
            with self.assertRaises(ValueError):
                choose_model('example:cloud')
