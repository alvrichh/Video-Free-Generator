"""Portable, CPU-only picture and sound compositor for Video Free Generator."""

import colorsys
import hashlib
import html
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import wave
from functools import lru_cache
from pathlib import Path

try:
    import imageio_ffmpeg
except ImportError:  # An offline sandbox can still render with an installed FFmpeg.
    imageio_ffmpeg = None
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps


RATE = 48000
STILLS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
DELIVERABLES = ("video.mp4", "web.mp4", "poster.jpg", "captions.vtt", "timeline.json")
VOICE_LANG = {"a": "en-us", "b": "en-gb", "e": "es", "f": "fr-fr",
              "i": "it", "p": "pt-br", "h": "hi"}
LOOK_FILTERS = {
    "neutral": "",
    "warm": "colorbalance=rs=.045:bs=-.04:rm=.07:gm=.015:bm=-.07:rh=.035:bh=-.03,eq=saturation=1.07",
    "cool": "colorbalance=rs=-.045:bs=.055:rm=-.06:gm=.012:bm=.08:rh=-.025:bh=.045,eq=saturation=.95",
    "high-contrast": "eq=contrast=1.24:saturation=1.12",
}
HORIZONTAL = {"left": 0.0, "center": 0.5, "right": 1.0}


@lru_cache(maxsize=1)
def _ffmpeg_exe():
    if imageio_ffmpeg is not None:
        return imageio_ffmpeg.get_ffmpeg_exe()
    found = os.environ.get("IMAGEIO_FFMPEG_EXE") or shutil.which("ffmpeg")
    if not found:
        raise RuntimeError("FFmpeg not found. Install imageio-ffmpeg or put an ffmpeg executable on PATH.")
    return found


def _probe(source):
    """Return the size and duration of a clip with or without imageio-ffmpeg."""
    if imageio_ffmpeg is not None:
        info = imageio_ffmpeg.read_frames(str(source),input_params=["-protocol_whitelist","file,pipe"])
        try:
            return next(info)
        finally:
            info.close()
    result = subprocess.run([_ffmpeg_exe(), "-hide_banner", "-nostdin", "-protocol_whitelist", "file,pipe",
                             "-i", str(source)], capture_output=True)
    text = result.stderr.decode("utf-8", "replace")
    size = re.search(r"Stream #.*Video:.*?\s(\d{2,5})x(\d{2,5})\b", text)
    duration = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", text)
    return {"size": (int(size[1]), int(size[2])) if size else None,
            "duration": int(duration[1])*3600 + int(duration[2])*60 + float(duration[3]) if duration else 0}


def _brightness(video, moment, decode_opts=()):
    try:
        raw = _ffmpeg(*decode_opts, "-ss", f"{moment:.3f}", "-i", video, "-frames:v", "1", "-vf", "scale=64:64",
                      "-f", "rawvideo", "-pix_fmt", "gray", "-")
    except RuntimeError:
        return None
    pixels = np.frombuffer(raw, np.uint8)
    return (float(pixels.mean()), float(pixels.std())) if pixels.size else None


def _lit_start(source, start, duration, target, decode_opts=()):
    """Move the entry point past a dark intro, keeping the default when the clip opens on a picture."""
    if not duration:
        return start
    latest = max(0.0, duration - target)
    for moment in dict.fromkeys(min(latest, t) for t in (start, duration*.2, duration*.4, duration*.6)):
        sample = _brightness(source, moment + min(target, duration)/2, decode_opts)
        if sample and sample[0] >= 24:
            return moment
    return start


def _poster_time(video, entries):
    """Use the first opening scene with a visible picture, so a dark intro never becomes the poster."""
    times = [max(0, (e["start"] + e["end"]) / 2) for e in entries[:3]] or [0]
    best, best_detail = times[0], -1.0
    for moment in times:
        sample = _brightness(video, moment)
        if not sample:
            continue
        if sample[0] >= 24:
            return moment
        if sample[1] > best_detail + 4:
            best, best_detail = moment, sample[1]
    return best


def _ffmpeg(*args):
    command = [_ffmpeg_exe(), "-hide_banner", "-nostdin", "-y",
               "-loglevel", "error", *map(str, args)]
    result = subprocess.run(command, capture_output=True)
    if result.returncode:
        detail = result.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(f"FFmpeg failed: {detail[-2200:]}")
    return result.stdout


@lru_cache(maxsize=256)
def _font(px, bold=True):
    names = (("DejaVuSans-Bold.ttf", "arialbd.ttf", "Arial Bold.ttf") if bold else
             ("DejaVuSans.ttf", "arial.ttf", "Arial.ttf"))
    for name in names:
        try:
            return ImageFont.truetype(name, px)
        except OSError:
            continue
    return ImageFont.load_default(size=px)


def _fit(text, width, max_lines, initial_size, minimum_size):
    """Keep titles within their bounds, including single unbroken tokens."""
    # Hundreds of headline glyphs already exceed every supported layout. The
    # transcript and timed captions retain the complete original narration.
    if len(text) > 512:
        text = text[:511] + "…"
    for px in range(initial_size, minimum_size-1, -1):
        face = _font(px)
        lines, line = [], ""
        for word in text.split():
            trial = (line + word).strip()
            if line and face.getlength(trial) > width:
                lines.append(line)
                line = ""
            for char in word:
                if face.getlength(line + char) > width and line:
                    lines.append(line)
                    line = ""
                line += char
            line += " "
        if line.strip():
            lines.append(line.strip())
        if len(lines) <= max_lines:
            return face, [s.strip() for s in lines]
    lines = [s.strip() for s in lines[:max_lines]]
    while lines[-1] and face.getlength(lines[-1] + "…") > width:
        lines[-1] = lines[-1][:-1]
    lines[-1] += "…"
    return face, lines


def _graphic(size, scene, index):
    """Draw coloured contour bands from the scene text, ready for a camera move."""
    w, h = size
    seed = hashlib.sha256(f"{index}:{scene['title']}".encode()).digest()
    hue = (seed[0]/255 + .07) % 1
    def colour(saturation, value, offset=0):
        return tuple(round(255*x) for x in colorsys.hsv_to_rgb((hue+offset)%1, saturation, value))
    img = Image.new("RGB", size)
    draw = ImageDraw.Draw(img)
    start, end = colour(.63, .20), colour(.69, .50, .045)
    for y in range(h):
        t = y/max(1,h-1)
        draw.line((0,y,w,y), fill=tuple(round(a*(1-t)+b*t) for a,b in zip(start,end)))
    center = .69 + .14*seed[1]/255
    if scene.get("framing") in ("left", "right"):
        center = .21 if scene["framing"]=="left" else .85
    cx, cy = round(w*center), round(h*(.16+.31*seed[2]/255))
    base = min(w,h)
    for ring in range(24,0,-1):
        radius = (ring/21+.11)*base*.77
        x = cx + math.sin(ring*.1 + seed[3]) * .12*base
        y = cy - ring*base*.007
        draw.ellipse((x-radius,y-radius,x+radius,y+radius),
                     fill=colour(.44+.25*ring/24, .38+.24*(1-ring/24), .055*ring/24))
        draw.arc((x-radius,y-radius,x+radius,y+radius), 188, 274,
                 fill=colour(.36, .62), width=max(1,round(base/720)))
    return img


def _overlay(size, scene, logo, brand):
    w, h = size
    s = min(w,h)
    # Keep the text anchor stationary during scene and status changes.
    layer = Image.new("RGBA", size, (0,0,0,0))
    draw = ImageDraw.Draw(layer)
    for y in range(h):
        alpha = round(208*max(0,(y/h-.32)/.68)**1.35)
        draw.line((0,y,w,y), fill=(7,15,27,alpha))
    left = round(w*.063)
    top = round(h*.063)
    if logo:
        with Image.open(logo) as source:
            mark = ImageOps.exif_transpose(source).convert("RGBA")
        mark.thumbnail((round(w*.24), round(h*.11)), Image.Resampling.LANCZOS)
        layer.alpha_composite(mark,(left,top))
    elif brand:
        face, lines = _fit(str(brand), w*.7, 1, max(14,round(s*.045)), max(10,round(s*.025)))
        line = lines[0] if lines else ""
        if line:
            pad = max(4, round(s*.013))
            draw.rounded_rectangle((left-pad,top-pad,left+face.getlength(line)+pad,top+face.size+pad),
                                   radius=pad, fill=(8,22,32,175))
            draw.text((left,top), line, font=face, fill="white", anchor="lt")
    title = str(scene["title"]).strip()
    face, lines = _fit(title, w*.85, 3, max(16,round(s*.094)), max(12,round(s*.045)))
    step = round(face.size*1.14)
    bottom = h-round(h*.115)
    y = bottom - step*len(lines)
    draw.rounded_rectangle((left, y-round(s*.041), left+round(s*.076), y-round(s*.034)),
                           radius=max(1,round(s*.003)), fill=(125,225,222,255))
    for line in lines:
        draw.text((left,y),line,font=face,fill=(250,251,249,255),anchor="lt")
        y += step
    card = scene.get("card")
    if card and card.get("label") and card.get("value") is not None:
        # A supplied number or key fact gets its own translucent pane above the title.
        box_w, box_h = round(w*.43), round(h*.215)
        bx, by = w-left-box_w, round(h*.21)
        draw.rounded_rectangle((bx,by,bx+box_w,by+box_h),radius=round(s*.022),
                               fill=(13,37,48,195),outline=(201,235,239,180),width=max(1,round(s*.0025)))
        for text, yy, px in ((str(card["label"]),.15,.048),(str(card["value"]),.54,.065)):
            face, card_lines = _fit(text, box_w*.86, 1, max(13,round(s*px)), max(10,round(s*.024)))
            if card_lines:
                draw.text((bx+box_w*.07,by+box_h*yy),card_lines[0],font=face,fill="white",anchor="lt")
    return layer


def _encode_picture(inputs, filters, overlay, target, fps, frames):
    graph = (f"[0:v]{filters},setsar=1,format=yuv420p[base];"
             "[1:v]format=rgba[title];[base][title]overlay=0:0:format=yuv420[out]")
    progress = _ffmpeg(*inputs, "-i", overlay, "-filter_complex_threads", "2",
                       "-filter_complex", graph, "-map", "[out]", "-an", "-frames:v", frames,
                       "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-threads", "3",
                       "-pix_fmt", "yuv420p", "-video_track_timescale", fps*1000,
                       "-progress", "pipe:1", "-nostats", target)
    counts = re.findall(rb"^frame=\s*(\d+)", progress, re.M)
    if not counts or int(counts[-1]) == 0:
        raise ValueError(f"No video frames could be rendered for {target.name}.")
    return int(counts[-1])


def _finish_background(filters, look, fade_frames):
    grade = LOOK_FILTERS[look]
    if grade:
        filters += "," + grade
    if fade_frames:
        filters += f",fade=in:0:{fade_frames}"
    return filters


def _animated_still(scene, idx, source, work, size, fps, frames, overlay, target, fade_frames=0):
    w, h = size
    artwork = work/f"back{idx}.png"
    if source:
        with Image.open(source) as image:
            center = HORIZONTAL[scene.get("framing", "center")]
            frame = ImageOps.fit(ImageOps.exif_transpose(image).convert("RGB"), size,
                                 method=Image.Resampling.LANCZOS, centering=(center, .5))
    else:
        frame = _graphic(size, scene, idx)
    frame.save(artwork)
    # Supersampling before the zoom removes the one-pixel jumps of small stills.
    filters = (f"scale={w*2}:{h*2},zoompan=z='1+0.07*on/{frames}':"
               f"x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d={frames}:s={w}x{h}:fps={fps}")
    filters = _finish_background(filters, scene.get("look", "neutral"), fade_frames)
    written = _encode_picture(["-framerate", fps, "-i", artwork], filters, overlay, target, fps, frames)
    if written != frames:
        raise RuntimeError(f"Expected {frames} animation frames, received {written}.")


def _hosted_footage_info(source, decode_opts, pixel_cap):
    # Decode just one bounded frame. No frame pixels or untrusted logs leave this subprocess.
    command = [_ffmpeg_exe(), "-hide_banner", "-nostdin", *decode_opts,
               "-i", str(source), "-map", "0:v:0", "-frames:v", "1", "-an", "-sn", "-f", "null", "-"]
    try:
        probe = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=25)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("The clip could not be inspected within the hosted frame limit.") from exc
    header = probe.stderr.decode(errors="replace").split("Stream mapping:", 1)[0]
    dim = re.search(r"^\s*Stream #0:[^\n]*?Video:[^\n]*?\b([1-9]\d{0,5})x([1-9]\d{0,5})\b", header, re.M)
    if probe.returncode or not dim:
        raise RuntimeError("The clip could not be decoded within the hosted frame limit.")
    width, height = map(int, dim.groups())
    if width*height > pixel_cap or max(width,height) > 5*min(width,height):
        raise RuntimeError("The clip exceeds the hosted frame or aspect-ratio limit.")
    stamp = re.search(r"^\s*Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", header, re.M)
    duration = int(stamp[1])*3600 + int(stamp[2])*60 + float(stamp[3]) if stamp else 0
    return {"size": (width,height), "duration":duration}


def _picture(scene, idx, work, size, fps, frames, logo, brand):
    w,h = size
    overlay = work/f"overlay{idx}.png"
    _overlay(size,scene,logo,brand).save(overlay)
    asset = scene.get("asset") or {}
    source = Path(asset["path"]).resolve() if asset.get("path") else None
    if source and not source.is_file():
        raise FileNotFoundError(f"Scene {idx+1} input clip does not exist: {source}")
    cut = work/f"scene{idx}.mp4"
    fade_frames = min(round(fps*.24), frames//3) if idx and scene.get("cut") == "fade" else 0
    if not source or source.suffix.lower() in STILLS:
        _animated_still(scene, idx, source, work, size, fps, frames, overlay, cut, fade_frames)
        return 0, 0, "Reframed with a camera move and titles."

    decode_opts = ["-protocol_whitelist", "file,pipe"]
    cap = os.environ.get("VFG_MAX_INPUT_PIXELS")
    if cap is not None:
        cap = int(cap)
        if cap <= 0:
            raise ValueError("VFG_MAX_INPUT_PIXELS must be positive.")
        decode_opts += ["-threads", "1", "-max_alloc", str(64 * 1024**2), "-max_pixels", str(cap)]
        metadata = _hosted_footage_info(source, decode_opts, cap)
    else:
        metadata = _probe(source)
    if not metadata.get("size"):
        raise ValueError(f"No video stream in scene {idx+1}: {source.name}")
    duration = metadata.get("duration") or 0
    target = frames/fps
    stretch = max(1.0, min(1.5, target / duration)) if duration else 1.0
    limit = min(frames, max(1, math.floor(duration*fps*1.5 + 1e-6))) if duration else frames
    if limit < frames:
        # Reserve a readable graphic beat even when a clip narrowly misses its target.
        limit = min(limit, frames - min(frames//2, max(1, round(.4*fps))))
    start = _lit_start(source, min(1.0, max(0,(duration-target)/3)), duration, target, decode_opts)
    inputs = [*decode_opts, "-ss", f"{start:.6f}", "-i", source]
    center = HORIZONTAL[scene.get("framing", "center")]
    filters = (f"setpts=(PTS-STARTPTS)*{stretch:.9f},fps={fps}:round=up:eof_action=pass,"
               f"scale={w}:{h}:force_original_aspect_ratio=increase,"
               f"crop={w}:{h}:(iw-ow)*{center}:(ih-oh)/2,tpad=stop_mode=clone:stop=1")
    filters = _finish_background(filters, scene.get("look","neutral"), min(fade_frames, limit//3))
    film = work/f"footage{idx}.mp4"
    filmed = _encode_picture(inputs, filters, overlay, film, fps, limit)
    tail = frames - filmed
    changes = "Edited for length and framing, with titles and the original audio removed."
    if tail:
        graphic = work/f"graphic{idx}.mp4"
        _animated_still(scene, idx, None, work, size, fps, tail, overlay, graphic)
        join = work/f"join{idx}.txt"
        join.write_text(f"file '{film.name}'\nduration {filmed/fps:.9f}\nfile '{graphic.name}'\n", encoding="ascii")
        _ffmpeg("-f", "concat", "-safe", "1", "-i", join, "-an", "-c:v", "copy", cut)
        changes += " Followed by an original animated graphic."
    else:
        film.replace(cut)
    if stretch > 1:
        changes += f" Footage stretched to {stretch:.2f}× its original running time."
    return filmed, tail, changes


def _caption_chunks(text):
    chunks = []
    for phrase in re.split(r"(?<=[.!?…])\s+", " ".join(text.split())):
        words = phrase.split()
        line = []
        for word in words:
            if line and len(" ".join([*line, word])) > 82:
                chunks.append(" ".join(line))
                line = []
            line.append(word)
        if line:
            chunks.append(" ".join(line))
    return chunks


def _load_voice(voice, model_dir):
    if not voice or voice == "none":
        return None
    if not model_dir:
        raise ValueError("Set model_dir to the folder containing kokoro-v1.0.onnx and voices-v1.0.bin.")
    folder = Path(model_dir)
    weights, voices = folder/"kokoro-v1.0.onnx", folder/"voices-v1.0.bin"
    if not weights.is_file() or not voices.is_file():
        raise FileNotFoundError("Kokoro needs both kokoro-v1.0.onnx and voices-v1.0.bin in the model directory.")
    try:
        from kokoro_onnx import Kokoro
    except ImportError as exc:
        raise RuntimeError("Install the project's voice extra to use Kokoro speech.") from exc
    if voice[:1] not in VOICE_LANG:
        raise ValueError(f"Unsupported Kokoro voice language prefix: {voice[:1]!r}")
    engine = Kokoro(str(weights), str(voices))
    if voice not in engine.get_voices():
        raise ValueError(f"Voice {voice!r} is absent from the installed Kokoro voice bank.")
    return engine


def _speech(engine, voice, text):
    samples, sr = engine.create(text, voice=voice, speed=1.0, lang=VOICE_LANG[voice[0]])
    samples = np.asarray(samples,dtype=np.float32).reshape(-1)
    if not len(samples) or sr <= 0 or not np.isfinite(samples).all():
        raise ValueError("Speech engine returned invalid audio. Check the narration and voice.")
    count = max(1,round(len(samples)*RATE/sr))
    wave_48 = np.interp(np.arange(count)*sr/RATE,np.arange(len(samples)),samples).astype(np.float32)
    energy = float(np.sqrt(np.mean(wave_48**2)))
    if energy < 1e-6:
        raise ValueError("Speech engine returned silence. Check the narration language.")
    return np.tanh(wave_48 * min(4,.145/energy)).astype(np.float32)


def _score(start, length, seed, style="original"):
    """Render a slice of a score on the global sample clock, so cuts keep musical time."""
    if style == "none":
        return np.zeros((length, 2), dtype=np.float32)
    time = (np.arange(length, dtype=np.float64)+start)/RATE
    tempo = {"original": 100+seed%14, "calm": 68+seed%7,
             "upbeat": 118+seed%9, "cinematic": 80+seed%7}[style]
    beat = 60/tempo
    idx = np.floor(time/beat).astype(np.int64)
    phase = time - idx*beat
    roots = np.array([146.832,174.614,130.813,195.998])*2**((seed%5)/12)
    root = roots[(idx//4)%4]
    if style in ("calm", "cinematic"):
        bar = 4*beat
        bar_time = time % bar
        envelope = (1-np.exp(-bar_time*3)) * np.minimum(1, (bar-bar_time)/.18)
        tone = 2*np.pi*root*bar_time
        third = 1.25992 if style == "calm" else 1.18921
        pad = envelope*(np.sin(tone) + .58*np.sin(tone*third) + .46*np.sin(tone*1.4983))
        if style == "calm":
            # A soft electric piano answers the sustained major chord every two beats.
            note_time = time % (beat*2)
            bell = ((1-np.exp(-note_time*45))*np.exp(-note_time*3.1)
                    * np.sin(2*np.pi*root*np.where(idx%4 < 2, 2., 2.51984)*note_time))
            return np.column_stack((.031*pad+.034*bell,.026*pad+.040*bell)).astype(np.float32)
        # A low pulse under a minor string-like pad gives the cinematic pass its longer arc.
        pulse = ((1-np.exp(-phase*19))*np.exp(-phase*4)
                 * np.sin(2*np.pi*(root/2*phase + 2.2*(1-np.exp(-phase*14)))))
        swell = envelope*np.sin(tone*.5)*(.30+.70*np.sin(np.pi*bar_time/bar)**2)
        return np.column_stack((.024*pad+.048*pulse+.035*swell,
                                .028*pad+.043*pulse+.041*swell)).astype(np.float32)
    melody = root*np.array([2.,2.51984,3.,2.24492,2.,3.,2.51984,2.24492])[idx%8]
    attack = 1-np.exp(-phase*80)
    pluck = attack*np.exp(-phase*5.7)*(np.sin(2*np.pi*melody*phase)+.23*np.sin(4*np.pi*melody*phase))
    bass = attack*np.exp(-phase*3.1)*np.sin(2*np.pi*root/2*phase)
    tick = .15*np.exp(-phase*45)*np.sin(2*np.pi*(1920*phase+90*phase**2))
    if style == "upbeat":
        eighth = time % (beat/2)
        hat = (1-np.exp(-eighth*160))*np.exp(-eighth*45)*(
            np.sin(2*np.pi*2757*eighth)+.45*np.sin(2*np.pi*5191*eighth))
        kick = (1-np.exp(-phase*110))*np.exp(-phase*15)*np.sin(
            2*np.pi*(47*phase + 2.4*(1-np.exp(-phase*22))))
        return np.column_stack((.043*pluck+.034*bass+.015*hat+.044*kick,
                                .038*pluck+.036*bass+.020*hat+.040*kick)).astype(np.float32)
    return np.column_stack((.044*pluck+.036*bass+.015*tick,.037*pluck+.041*bass+.015*tick)).astype(np.float32)


def _scene_sound(scene, engine, voice, fps, frame_start, start_sample, first, last, music, seed,
                 previous_score, following_score):
    """Build measured caption cues and extend rather than truncate natural speech."""
    chunks = _caption_chunks(str(scene.get("narration") or scene["title"]))
    frames = max(1,math.ceil(float(scene["duration"])*fps-1e-8))
    lead = round(RATE*.15)
    cursor = lead
    dialogue, cues = [], []
    start_time = frame_start/fps
    if engine:
        for words in chunks:
            take = _speech(engine, voice, words)
            dialogue.append((cursor,take))
            cues.append((start_time+cursor/RATE, start_time+(cursor+len(take))/RATE, words))
            cursor += len(take)+round(.15*RATE)
        frames = max(frames,math.ceil(cursor/RATE*fps))
    else:
        weights = [max(1,len(words.split())) for words in chunks]
        elapsed = 0
        for words, weight in zip(chunks,weights):
            begin = start_time+(frames/fps)*elapsed/sum(weights)
            elapsed += weight
            cues.append((begin,start_time+(frames/fps)*elapsed/sum(weights),words))
    count = round((frame_start+frames)*RATE/fps)-start_sample
    style = scene.get("score","original")
    mix = _score(start_sample,count,seed,style) if music else np.zeros((count,2),np.float32)
    if music and style != "none":
        cross = min(count,round(RATE*.14))
        # Transition arrangements inside the new scene without moving the audio clock.
        # A silent scene stays silent; soften its neighbouring musical edges instead.
        if previous_score is not None and previous_score != style:
            incoming = np.linspace(0,1,cross)[:,None]
            old = _score(start_sample, cross, seed, previous_score)
            mix[:cross] = old*(1-incoming) + mix[:cross]*incoming
        if following_score == "none":
            mix[-cross:] *= np.linspace(1,0,cross)[:,None]
    fade = min(count,round(RATE*.28))
    if first:
        mix[:fade] *= np.linspace(0,1,fade)[:,None]
    if last:
        mix[-fade:] *= np.linspace(1,0,fade)[:,None]
    if dialogue:
        mix *= .47
        for offset,take in dialogue:
            mix[offset:offset+len(take)] += take[:,None]
    return frames,cues,(np.clip(mix,-.92,.92)*32767).astype("<i2").tobytes()


def _stamp(seconds):
    hours, remainder = divmod(round(seconds*1000),3600000)
    minutes, remainder = divmod(remainder,60000)
    secs, ms = divmod(remainder,1000)
    return f"{hours:02}:{minutes:02}:{secs:02}.{ms:03}"


def _asset_credit(asset, changes):
    return {**{key: str(asset.get(key) or "") for key in
               ("id","title","creator","source_url","license","license_url")}, "changes": changes}


def render(scenes, out: Path, *, size=(1280,720), fps=24, voice="none", model_dir=None,
           music=True, logo=None, brand=None) -> None:
    """Write master/web H.264, timed captions, poster and timeline into an output directory."""
    scenes = list(scenes)
    size = tuple(size)
    if not scenes or not isinstance(fps,int) or not 1<=fps<=120:
        raise ValueError("Provide at least one scene and an integer frame rate between 1 and 120.")
    if len(size)!=2 or not all(isinstance(n,int) and 128<=n<=8192 and n%2==0 for n in size):
        raise ValueError("Both picture dimensions must be even integers between 128 and 8192.")
    if logo is not None and not Path(logo).is_file():
        raise FileNotFoundError(f"Logo not found: {logo}")
    seen_ids, seen_paths = set(),set()
    for scene in scenes:
        if not str(scene.get("title","")).strip():
            raise ValueError("Each scene needs a title.")
        duration = float(scene["duration"])
        if not math.isfinite(duration) or duration<=0:
            raise ValueError("Each scene needs a positive, finite duration.")
        for field, choices in (("look", LOOK_FILTERS), ("framing", HORIZONTAL),
                               ("cut", ("straight","fade")), ("score", ("calm","upbeat","cinematic","none"))):
            if field in scene and (not isinstance(scene[field], str) or scene[field] not in choices):
                raise ValueError(f"Unknown scene {field}: {scene[field]!r}. Choose from {', '.join(choices)}.")
        asset = scene.get("asset")
        if asset:
            if not asset.get("path"):
                raise ValueError("Each selected asset needs a local file path.")
            path = Path(asset["path"]).resolve()
            asset_id = asset.get("id")
            if path in seen_paths or (asset_id and asset_id in seen_ids):
                raise ValueError("A clip was selected twice. Select distinct footage for each scene.")
            seen_paths.add(path)
            if asset_id:
                seen_ids.add(asset_id)
    engine = _load_voice(voice,model_dir)
    out = Path(out)
    out.mkdir(parents=True,exist_ok=True)
    seed = hashlib.sha256(" ".join(scene["title"] for scene in scenes).encode()).digest()[0]
    with tempfile.TemporaryDirectory(prefix=".vfg-",dir=out) as name:
        work = Path(name)
        frame_start = 0
        cues, entries, credits = [],[],[]
        with wave.open(str(work/"mix.wav"),"wb") as track:
            track.setparams((2,2,RATE,0,"NONE","not compressed"))
            for i, scene in enumerate(scenes):
                previous = scenes[i-1].get("score", "original") if i else None
                following = scenes[i+1].get("score", "original") if i+1 < len(scenes) else None
                frames,scene_cues,sound = _scene_sound(scene,engine,voice,fps,frame_start,
                    round(frame_start*RATE/fps),i==0,i==len(scenes)-1,music,seed,previous,following)
                track.writeframes(sound)
                filmed, tail, changes = _picture(scene,i,work,size,fps,frames,logo,brand)
                if scene.get("look", "neutral") != "neutral":
                    changes += f" Colour graded with the {scene['look']} look."
                credit = _asset_credit(scene["asset"], changes) if scene.get("asset") else None
                if credit:
                    credits.append(credit)
                entries.append({"scene":i+1,"title":scene["title"],"start":frame_start/fps,
                                "end":(frame_start+frames)/fps,"frames":frames,"footage_frames":filmed,
                                "graphic_tail_frames":tail,"asset":credit,
                                "look":scene.get("look","neutral"),"framing":scene.get("framing","center"),
                                "cut":scene.get("cut","straight"),"score":scene.get("score","original") if music else "none"})
                cues.extend(scene_cues)
                frame_start += frames
        blocks = [f"{_stamp(a)} --> {_stamp(b)}\n{html.escape(words,quote=False)}" for a,b,words in cues]
        (work/"captions.vtt").write_text("WEBVTT\n\n"+"\n\n".join(blocks)+"\n",encoding="utf-8")
        # Scene filenames are created internally; manifest entries are relative to the manifest.
        # Container durations can be rounded to milliseconds. Supply the actual
        # frame duration of every segment to avoid cumulative drift at 24/30 fps.
        cuts = "".join(
            f"file 'scene{i}.mp4'\nduration {entry['frames'] / fps:.9f}\n"
            for i, entry in enumerate(entries)
        )
        (work/"cuts.txt").write_text(cuts, encoding="ascii")
        commentary = "\n".join(" | ".join(v for v in (c["title"],c["creator"],c["source_url"],
                    c["license"],c["license_url"],c["changes"]) if v) for c in credits)
        language = str(scenes[0].get("lang") or (VOICE_LANG.get(voice[:1],"und") if engine else "und")).lower().split("-")[0]
        iso = {"en":"eng","es":"spa","fr":"fra","it":"ita","pt":"por","hi":"hin"}.get(language,"und")
        _ffmpeg("-f","concat","-safe","1","-i",work/"cuts.txt","-i",work/"mix.wav","-i",work/"captions.vtt",
                "-map","0:v:0","-map","1:a:0","-map","2:s:0","-c:v","copy","-c:a","aac","-b:a","192k",
                "-c:s","mov_text","-metadata:s:s:0",f"language={iso}","-disposition:s:0","0",
                "-metadata:s:a:0",f"language={iso}","-metadata","comment="+commentary,
                "-movflags","+faststart",work/"video.mp4")
        _ffmpeg("-i",work/"video.mp4","-map","0","-c:v","libx264","-threads","3","-preset","veryfast",
                "-crf","24","-pix_fmt","yuv420p","-c:a","copy","-c:s","copy","-movflags","+faststart",work/"web.mp4")
        _ffmpeg("-ss",_poster_time(work/"video.mp4",entries),"-i",work/"video.mp4","-frames:v","1",
                "-q:v","2","-update","1",work/"poster.jpg")
        timeline = {"duration":frame_start/fps,"frames":frame_start,"fps":fps,"width":size[0],"height":size[1],
                    "voice":voice or "none","music":bool(music),"scenes":entries,"credits":credits}
        (work/"timeline.json").write_text(json.dumps(timeline,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
        for item in DELIVERABLES:
            os.replace(work/item,out/item)
