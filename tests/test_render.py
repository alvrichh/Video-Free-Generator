import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import imageio_ffmpeg
import numpy as np
from PIL import Image

from video_free_generator.render import RATE, _score, render


class RendererTests(unittest.TestCase):
    def test_directed_grades_framing_fade_and_music_reach_the_mp4(self):
        ff = imageio_ffmpeg.get_ffmpeg_exe()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root/"wide.mp4"
            subprocess.run([ff,"-nostdin","-loglevel","error","-f","lavfi","-i",
                            "color=gray:s=600x144:r=12:d=1,drawbox=x=0:y=0:w=190:h=144:color=red:t=fill,"
                            "drawbox=x=410:y=0:w=190:h=144:color=blue:t=fill",
                            "-c:v","libx264","-threads","1",str(source)],check=True)
            base = [{"title":"Contours","duration":1},
                    {"title":"Freight","duration":1,"asset":{"id":"wide","path":str(source)}},
                    {"title":"End","duration":1}]
            def export(label, grades, framing, cut, scores, music=True):
                scenes = [dict(s,look=grade,score=score) for s,grade,score in zip(base,grades,scores)]
                scenes[1].update(framing=framing,cut=cut)
                out = root/label
                render(scenes,out,size=(256,144),fps=12,music=music)
                raw = subprocess.check_output([ff,"-v","error","-i",str(out/"web.mp4"),"-map","0:v:0",
                                               "-f","rawvideo","-pix_fmt","rgb24","-"])
                audio = subprocess.check_output([ff,"-v","error","-i",str(out/"web.mp4"),"-map","0:a:0",
                                                 "-ac","1","-ar",str(RATE),"-f","s16le","-"])
                return (np.frombuffer(raw,np.uint8).reshape((-1,144,256,3)),
                        np.frombuffer(audio,dtype="<i2"),
                        json.loads((out/"timeline.json").read_text(encoding="utf-8")))
            warm, sound, info = export("warm", ["warm","warm","high-contrast"], "left", "fade",
                                       ["upbeat","none","cinematic"])
            cool, muted, _ = export("cool", ["cool","cool","neutral"], "right", "straight",
                                    ["calm","upbeat","upbeat"], music=False)
            self.assertEqual(len(warm),36)
            region = np.s_[4:44,8:80]
            warm_rgb = warm[6][region].mean(axis=(0,1))
            cool_rgb = cool[6][region].mean(axis=(0,1))
            self.assertGreater(warm_rgb[0]-cool_rgb[0],5)
            self.assertGreater(cool_rgb[2]-warm_rgb[2],5)
            red, blue = warm[17,20,80],cool[17,20,220]
            self.assertGreater(int(red[0])-int(red[2]),120)
            self.assertGreater(int(blue[2])-int(blue[0]),120)
            warm_gray, cool_gray = warm[17,20,232], cool[17,20,32]
            self.assertGreater(int(warm_gray[0])-int(cool_gray[0]),10)
            self.assertGreater(int(cool_gray[2])-int(warm_gray[2]),10)
            self.assertLess(warm[12][region].mean(),10)
            self.assertGreater(warm[17][region].mean(),50)
            self.assertGreater(cool[12][region].mean(),30)
            # The incoming picture fades up behind letters at the same coordinates.
            letters = lambda idx: np.min(warm[idx,85:125,:155],axis=-1)>225
            self.assertGreater(np.count_nonzero(letters(12) & letters(17)),65)
            self.assertGreater(np.abs(warm[30].astype(int)-cool[30].astype(int)).mean(),3)
            self.assertGreater(sound[RATE//3:RATE//2].std(),100)
            self.assertLess(sound[RATE+RATE//3:RATE+RATE//2].std(),5)
            self.assertGreater(sound[2*RATE+RATE//3:2*RATE+RATE//2].std(),100)
            self.assertLess(muted.std(),5)
            self.assertEqual(info["scenes"][1]["score"],"none")
            self.assertIn("warm look", info["credits"][0]["changes"])

    def test_arrangements_use_distinct_audio_on_a_continuous_sample_clock(self):
        styles = ["calm","upbeat","cinematic","original"]
        tracks = [_score(0,RATE,39,style) for style in styles]
        for i,style in enumerate(styles):
            np.testing.assert_array_equal(tracks[i][20000:], _score(20000,RATE-20000,39,style))
            for other in tracks[:i]:
                self.assertGreater(np.sqrt(np.mean((tracks[i]-other)**2)),.012)

    def test_graphics_stock_audio_captions_and_attribution(self):
        ff = imageio_ffmpeg.get_ffmpeg_exe()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root/"test source.mp4"
            subprocess.run([ff,"-nostdin","-loglevel","error","-f","lavfi","-i",
                            "testsrc2=s=240x160:r=12:d=1","-c:v","libx264","-threads","1",
                            "-pix_fmt","yuv420p",str(source)],check=True)
            scene = {"title":"Real footage","narration":"A test chart changes.","duration":1.5,
                     "asset":{"id":"unique","path":str(source),"title":"Test footage","creator":"Example Author",
                              "source_url":"https://example.test/clip","license":"CC BY 4.0",
                              "license_url":"https://creativecommons.org/licenses/by/4.0/"}}
            render([{"title":"Start here","narration":"Motion & colour.","lang":"en","duration":1},
                    scene],root/"out",size=(320,180),fps=12)
            out = root/"out"
            with Image.open(out/"poster.jpg") as poster:
                self.assertEqual(poster.size,(320,180))
            for name in ("video.mp4","web.mp4"):
                video = str(out/name)
                self.assertEqual(imageio_ffmpeg.count_frames_and_secs(video)[0],30)
                vtt = subprocess.check_output([ff,"-v","error","-i",video,"-map","0:s:0","-f","webvtt","-"])
                self.assertIn(b"A test chart changes.", vtt)
                audio = subprocess.check_output([ff,"-v","error","-i",video,"-map","0:a:0","-f","s16le","-"])
                self.assertGreater(np.frombuffer(audio,dtype="<i2").std(),60)
                meta = subprocess.check_output([ff,"-v","error","-i",video,"-f","ffmetadata","-"]).decode()
                self.assertIn("Example Author", meta)
                self.assertIn("https://creativecommons.org/licenses/by/4.0/",meta)
            timeline = json.loads((out/"timeline.json").read_text(encoding="utf-8"))
            self.assertEqual(timeline["duration"],2.5)
            self.assertEqual(timeline["scenes"][1]["start"],1)
            self.assertIn("Motion &amp; colour.",(out/"captions.vtt").read_text(encoding="utf-8"))

    def test_repeated_clip_is_rejected(self):
        asset = {"id":"source-1","path":"local.mp4"}
        scene = {"title":"The port","duration":1,"asset":asset}
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError,"twice"):
                render([scene,scene],Path(directory),size=(320,180))

    def test_short_clip_plays_once_then_changes_to_animated_graphic(self):
        ff = imageio_ffmpeg.get_ffmpeg_exe()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root/"half-second.mp4"
            subprocess.run([ff, "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i",
                            "color=red:s=240x160:r=12:d=0.5", "-c:v", "libx264", "-threads", "1",
                            str(source)], check=True)
            scene = {"title":"Moving again", "duration":4, "asset":{"id":"red", "path":str(source)}}
            render([scene], root/"out", size=(320,180), fps=12, music=False)
            out = root/"out"
            info = json.loads((out/"timeline.json").read_text(encoding="utf-8"))
            entry = info["scenes"][0]
            self.assertEqual((entry["footage_frames"],entry["graphic_tail_frames"],entry["frames"]), (9,39,48))
            self.assertIn("original animated graphic", info["credits"][0]["changes"])
            self.assertIn("1.50", entry["asset"]["changes"])
            raw = subprocess.check_output([ff,"-v","error","-i",str(out/"video.mp4"),"-map","0:v:0",
                                           "-f","rawvideo","-pix_fmt","rgb24","-"])
            frames = np.frombuffer(raw, dtype=np.uint8).reshape((-1,180,320,3))
            self.assertEqual(len(frames),48)
            self.assertGreater(frames[8,30,40,0],200)
            self.assertLess(frames[9,30,40,0],190)
            a, b = frames[12,:100].astype(int), frames[-1,:100].astype(int)
            self.assertGreater(np.abs(a-b).mean(),.25)
            # The white letters occupy the same pixels over both backgrounds.
            letters = lambda idx: np.min(frames[idx,115:165,:220], axis=-1)>235
            self.assertGreater(np.count_nonzero(letters(8) & letters(42)),100)
            for path in (out/"video.mp4", out/"web.mp4"):
                metadata = subprocess.check_output([ff,"-v","error","-i",str(path),"-f","ffmetadata","-"])
                self.assertIn(entry["asset"]["changes"].encode(),metadata)

    def test_speech_extends_the_scene_and_subtitles_follow_measured_voice(self):
        class ShortVoice:
            def create(self, text, **kwargs):
                length = 24000 if text=="First sentence." else 12000
                return .15*np.sin(np.arange(length)*.02),24000
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory)
            with patch("video_free_generator.render._load_voice", return_value=ShortVoice()):
                render([{"title":"Two sentences","duration":.2,"narration":"First sentence. Last one."}],
                       out,size=(320,180),fps=10,voice="bm_george",music=False)
            timeline = json.loads((out/"timeline.json").read_text(encoding="utf-8"))
            self.assertEqual(timeline["frames"],20)
            cues = (out/"captions.vtt").read_text(encoding="utf-8")
            self.assertIn("00:00:00.150 --> 00:00:01.150",cues)
            self.assertIn("00:00:01.300 --> 00:00:01.800",cues)
            ff = imageio_ffmpeg.get_ffmpeg_exe()
            mono = subprocess.check_output([ff,"-v","error","-i",str(out/"web.mp4"),
                                            "-map","0:a:0","-ac","1","-ar",str(RATE),"-f","s16le","-"])
            samples = np.frombuffer(mono,dtype="<i2")
            self.assertGreater(samples[round(1.38*RATE):round(1.75*RATE)].std(),1000)
            self.assertLess(samples[:round(.09*RATE)].std(),20)


if __name__=="__main__":
    unittest.main()
