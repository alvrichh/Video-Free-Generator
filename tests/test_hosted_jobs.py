import json
import os
import secrets
import subprocess
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from video_free_generator.hosted_jobs import (
    ArtifactNotReady, BusyError, FILES, JobNotFound, RenderJobs, SESSION_MARKER,
)


def fake_render(request, output, cache):
    cache.mkdir()
    (cache/'footage.webm').write_bytes(b'private source clip')
    output.mkdir()
    for name in FILES:
        (output/name).write_bytes(b'demo artifact')


def finished(queue, token, timeout=5):
    deadline = time.monotonic()+timeout
    while time.monotonic() < deadline:
        status = queue.status(token)
        if status['state'] in ('done', 'error'):
            return status
        time.sleep(.02)
    raise AssertionError('The test worker did not finish.')


class HostedQueueTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def manager(self, **kwargs):
        queue = RenderJobs(self.root, **kwargs)
        self.addCleanup(queue.close)
        return queue

    def test_limit_two_and_idempotent_retries_before_and_after_completion(self):
        started, release = threading.Event(), threading.Event()

        def renderer(request, output, cache):
            started.set()
            if not release.wait(5):
                raise AssertionError('test timeout')
            fake_render(request, output, cache)

        queue = self.manager(runner=renderer)
        self.addCleanup(release.set)
        retry = str(uuid.uuid4())
        first = queue.create('A fox', request_id=retry)['job_id']
        self.assertTrue(started.wait(3))
        self.assertEqual(len(first), 43)
        second = queue.create('Another cut')['job_id']
        self.assertNotEqual(first, second)
        self.assertEqual(queue.status(first)['state'], 'running')
        self.assertEqual(queue.status(second)['state'], 'queued')
        with self.assertRaises(ArtifactNotReady):
            queue.artifact(second, 'web.mp4')
        with self.assertRaises(BusyError):
            queue.create('Third client')
        self.assertEqual(queue.create('A fox', request_id=retry)['job_id'], first)
        with self.assertRaises(ValueError):
            queue.create('Different cut', request_id=retry)
        release.set()
        self.assertEqual(finished(queue, second)['state'], 'done')
        self.assertEqual(queue.create('A fox', request_id=retry)['job_id'], first)
        file = queue.artifact(first, 'web.mp4')
        self.assertEqual(file.read_bytes(), b'demo artifact')
        self.assertFalse((file.parent.parent/'cache').exists())
        self.assertEqual(set(queue.status(first)['artifacts']), set(FILES))
        with self.assertRaises(JobNotFound):
            queue.artifact(first, '../.worker.lock')
        with self.assertRaises(JobNotFound):
            queue.status(secrets.token_urlsafe(32))

    def test_rejects_untrusted_inputs_without_consuming_queue(self):
        queue = self.manager(runner=fake_render)
        for kwargs in ({'prompt':' '}, {'duration':90}, {'duration':2}, {'duration':True},
                       {'source':'local'}, {'source':'comfy'}, {'format':'../../data'},
                       {'request_id':'same'}, {'request_id':str(uuid.uuid1())},
                       {'music':'True'}, {'prompt':'x'*1201}):
            with self.subTest(kwargs=list(kwargs)), self.assertRaises(ValueError):
                queue.create(**dict({'prompt':'New film'}, **kwargs))
        self.assertEqual(finished(queue,queue.create('Good input')['job_id'])['state'],'done')

    def test_failed_job_is_redacted_and_storage_cleaned(self):
        def renderer(request, output, cache):
            output.mkdir()
            (output/'web.mp4').write_bytes(b'partial')
            raise RuntimeError('secret token in /private/folder/output')

        queue = self.manager(runner=renderer)
        key = queue.create('User film')['job_id']
        result = finished(queue,key)
        self.assertEqual(result['state'],'error')
        self.assertNotIn('secret',json.dumps(result))
        self.assertFalse(any(self.root.rglob('web.mp4')))
        with self.assertRaises(ArtifactNotReady):
            queue.artifact(key,'web.mp4')

    def test_idle_ttl_expires_artifacts_and_retry_key(self):
        queue = self.manager(runner=fake_render,ttl_seconds=.2)
        retry = str(uuid.uuid4())
        key = queue.create('Cut',request_id=retry)['job_id']
        self.assertEqual(finished(queue,key)['state'],'done')
        file = queue.artifact(key,'web.mp4')
        deadline = time.monotonic()+2
        while file.exists() and time.monotonic()<deadline:
            time.sleep(.02)
        self.assertFalse(file.exists())
        with self.assertRaises(JobNotFound):
            queue.status(key)
        next_key = queue.create('Cut',request_id=retry)['job_id']
        self.assertNotEqual(key,next_key)

    def test_exclusive_store_and_restart_cleanup_protect_unrelated_files(self):
        base = self.root/'vfg-hosted-jobs-v1'
        old, unrelated = base/'session-interrupted', base/'session-unrelated'
        for folder in (old, unrelated):
            folder.mkdir(parents=True)
            (folder/'notes').write_text('keep outside owned session',encoding='utf-8')
        (old/SESSION_MARKER).touch()
        queue = self.manager(runner=fake_render)
        self.assertFalse(old.exists())
        self.assertTrue((unrelated/'notes').exists())
        with self.assertRaises(RuntimeError):
            RenderJobs(self.root,runner=fake_render)
        ended = queue.create('Cut')['job_id']
        finished(queue,ended)
        queue.close()
        self.assertTrue((unrelated/'notes').exists())
        other = self.manager(runner=fake_render)
        with self.assertRaises(JobNotFound):
            other.status(ended)

    def test_completed_results_are_bounded(self):
        with patch('video_free_generator.hosted_jobs.MAX_RECORDS', 2):
            queue = self.manager(runner=fake_render)
            ids = []
            for name in ('one','two','three'):
                key = queue.create(name)['job_id']
                self.assertEqual(finished(queue,key)['state'],'done')
                ids.append(key)
            with self.assertRaises(JobNotFound):
                queue.status(ids[0])
            self.assertEqual(len(list(self.root.rglob('web.mp4'))),2)

    def test_real_render_obeys_explicit_budget_and_produces_credits(self):
        queue = self.manager()
        token = queue.create('A 100-second video: red fox; end with «Stay curious.»',
                             duration=3, source='graphics', music=False)['job_id']
        self.assertEqual(finished(queue,token,timeout=60)['state'],'done')
        self.assertGreater(queue.artifact(token,'web.mp4').stat().st_size,500)
        timeline = json.loads((queue.artifact(token,'crew.json').parent/'timeline.json').read_text(encoding='utf-8'))
        self.assertEqual((timeline['height'],timeline['width'],timeline['fps']), (360,640,20))
        self.assertLessEqual(timeline['duration'],3.1)
        self.assertEqual(timeline['voice'],'none')
        self.assertEqual(timeline['music'],False)

    def test_video_decode_limit_applies_to_hosted_footage(self):
        import imageio_ffmpeg
        from video_free_generator.render import _picture

        source = self.root/'test.mp4'
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),'-loglevel','error','-f','lavfi',
                        '-i','testsrc2=s=320x200:r=12:d=0.5',
                        '-c:v','libx264','-threads','1',str(source)],check=True)
        scene = {'title':'Test footage','asset':{'path':str(source)}}
        with patch.dict(os.environ, {'VFG_MAX_INPUT_PIXELS':'24000'}):
            with self.assertRaisesRegex(RuntimeError,'hosted frame'):
                _picture(scene,0,self.root,(160,128),12,5,None,None)
        with patch.dict(os.environ, {'VFG_MAX_INPUT_PIXELS':'2090000'}):
            filmed, _, _ = _picture(scene,0,self.root,(160,128),12,5,None,None)
        self.assertEqual(filmed,5)
