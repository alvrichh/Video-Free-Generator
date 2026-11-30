import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import imageio_ffmpeg

from video_free_generator import render as renderer
from video_free_generator.cli import format_for
from video_free_generator.planner import make_plan


class PhoneBriefTests(unittest.TestCase):
    """A single prompt sent from a phone should be enough to choose the frame and title."""

    def test_destination_words_choose_the_frame(self):
        self.assertEqual(format_for('Un vídeo vertical de 12 segundos sobre café'), 'portrait')
        self.assertEqual(format_for('Reel para Instagram de mi tienda'), 'portrait')
        self.assertEqual(format_for('A TikTok about my bakery'), 'portrait')
        self.assertEqual(format_for('A square post for our menu'), 'square')
        self.assertEqual(format_for('Customer stories from our vertically integrated farm'), 'landscape')
        self.assertEqual(format_for(None), 'landscape')

    def test_frame_and_length_words_stay_out_of_the_first_title(self):
        rows = make_plan('Un vídeo vertical de 12 segundos sobre un café de barrio: la máquina de espresso, '
                         'la leche espumando y una taza servida. Termina con «Ven a probarlo».')['scenes']
        self.assertEqual(rows[0]['title'], 'Un café de barrio')
        self.assertEqual(rows[-1]['narration'], 'Ven a probarlo')
        reel = make_plan('Un reel de 10 segundos sobre una panadería: el horno, el pan recién hecho.')['scenes']
        self.assertEqual(reel[0]['title'], 'Una panadería')


class DarkIntroTests(unittest.TestCase):
    """Stock clips often open on black; the cut and the poster should start on a picture."""

    def test_entry_point_and_poster_skip_a_black_intro(self):
        ff = imageio_ffmpeg.get_ffmpeg_exe()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            clip = root/'intro.mp4'
            subprocess.run([ff, '-nostdin', '-loglevel', 'error', '-f', 'lavfi', '-i', 'color=black:s=160x90:r=12:d=4',
                            '-f', 'lavfi', '-i', 'color=0xb08040:s=160x90:r=12:d=6',
                            '-filter_complex', '[0][1]concat=n=2:v=1[v]', '-map', '[v]',
                            '-c:v', 'libx264', '-threads', '1', str(clip)], check=True)
            start = renderer._lit_start(clip, 1.0, 10.0, 2.0)
            self.assertGreaterEqual(start, 3.0)
            self.assertEqual(renderer._lit_start(clip, 5.0, 10.0, 2.0), 5.0)
            out = root/'cut'
            renderer.render([{'title': 'Coffee', 'duration': 2, 'asset': {'id': 'intro', 'path': str(clip)}},
                             {'title': 'End', 'duration': 1}], out, size=(256, 144), fps=12)
            raw = subprocess.check_output([ff, '-v', 'error', '-i', str(out/'poster.jpg'), '-vf', 'scale=16:9',
                                           '-f', 'rawvideo', '-pix_fmt', 'gray', '-'])
            self.assertGreater(sum(raw)/len(raw), 40)


class SystemFFmpegTests(unittest.TestCase):
    """An offline sandbox may have FFmpeg on PATH but no imageio-ffmpeg wheel."""

    def setUp(self):
        renderer._ffmpeg_exe.cache_clear()
        self.addCleanup(renderer._ffmpeg_exe.cache_clear)

    def test_renders_and_probes_clips_with_the_ffmpeg_on_path(self):
        ff = imageio_ffmpeg.get_ffmpeg_exe()
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(renderer, 'imageio_ffmpeg', None), \
                patch.dict(os.environ, {'IMAGEIO_FFMPEG_EXE': ff}):
            root = Path(directory)
            clip = root/'clip.mp4'
            subprocess.run([ff, '-nostdin', '-loglevel', 'error', '-f', 'lavfi', '-i',
                            'color=gray:s=320x180:r=12:d=1', '-c:v', 'libx264', '-threads', '1', str(clip)],
                           check=True)
            probe = renderer._probe(clip)
            self.assertEqual(probe['size'], (320, 180))
            self.assertAlmostEqual(probe['duration'], 1, delta=.1)
            out = root/'cut'
            renderer.render([{'title': 'Clip', 'duration': 1, 'asset': {'id': 'clip', 'path': str(clip)}},
                             {'title': 'End', 'duration': 1}], out, size=(256, 144), fps=12)
            for name in ('video.mp4', 'web.mp4', 'poster.jpg', 'captions.vtt'):
                self.assertGreater((out/name).stat().st_size, 0)
            self.assertEqual(len(json.loads((out/'timeline.json').read_text(encoding='utf-8'))['scenes']), 2)

    def test_missing_ffmpeg_says_how_to_fix_it(self):
        with patch.object(renderer, 'imageio_ffmpeg', None), \
                patch.dict(os.environ, {'IMAGEIO_FFMPEG_EXE': ''}), \
                patch.object(renderer.shutil, 'which', return_value=None):
            with self.assertRaisesRegex(RuntimeError, 'FFmpeg not found'):
                renderer._ffmpeg_exe()


if __name__ == '__main__':
    unittest.main()
