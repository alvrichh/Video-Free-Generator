# One prompt, one video

Someone gave you this repository and a single message describing a video. Your job is to return a finished MP4 in that same reply. Do not ask follow-up questions unless the message has no subject at all. Choose sensible defaults and state them in the handoff.

## 1. Get the code and dependencies

If the repository is not already checked out, clone it or unpack the ZIP:

```console
git clone https://github.com/alvrichh/Video-Free-Generator.git
cd Video-Free-Generator
python -m pip install -e .
```

ZIP: `https://github.com/alvrichh/Video-Free-Generator/archive/refs/heads/main.zip`

No internet for `pip`? The renderer only needs Pillow, NumPy and an FFmpeg with libx264 and AAC. Check with `python -c "import PIL, numpy"` and `ffmpeg -version`. Without the `imageio-ffmpeg` wheel, the renderer uses the `ffmpeg` on PATH, or the `IMAGEIO_FFMPEG_EXE` variable. Run every command below from the repository root as `python -m video_free_generator …`. That form works with or without installation.

## 2. Write the storyboard yourself

You are the writer and director. Your script is better than the built-in rules, so write the JSON instead of passing the raw prompt. Save it as `storyboard.json`:

```json
{"version": 1, "scenes": [
  {"title": "Tu café de barrio", "narration": "Cada mañana empieza aquí.", "query": "espresso machine", "lang": "es", "duration": 3},
  {"title": "Leche al punto", "narration": "La leche, cremosa y caliente.", "query": "barista steaming milk", "lang": "es", "duration": 3, "cut": "fade"},
  {"title": "Servido con calma", "narration": "Una taza hecha para ti.", "query": "cappuccino cup", "lang": "es", "duration": 3, "cut": "fade"},
  {"title": "Ven a probarlo", "narration": "Ven a probarlo.", "query": "", "lang": "es", "kind": "endcard", "duration": 3, "score": "upbeat"}
]}
```

- 3 to 6 scenes plus a final `"kind": "endcard"` with an empty `query`. Use the closing line the person gave. Otherwise write a short call to action.
- The durations add up to the length the person asked for. Without one, use 15 seconds.
- `title`: at most 5 words in the person's language, shown on screen. `narration`: one short sentence, used for the subtitles. `lang`: two-letter code.
- `query`: 2 to 4 concrete English words for something a camera can film. Use "barista steaming milk", not "quality" or "our passion". Each scene needs a different query.
- Optional: `look` (`neutral`, `warm`, `cool`, `high-contrast`), `score` (`calm`, `upbeat`, `cinematic`, `none`), `cut` (`straight`, `fade`), `framing` (`center`, `left`, `right`), `card` (`{"label": "Pallets", "value": "12"}`).

## 3. Render

```console
python -m video_free_generator create --storyboard storyboard.json --format portrait --output videos/cut-01
```

- `--format`: use `portrait` (9:16) unless the person asks for horizontal, YouTube or square (`landscape`, `full-hd`, `square`). A request sent from a phone chat usually means a vertical video.
- `--source auto` (the default) fetches licensed clips from Pexels when `PEXELS_API_KEY` is set, then from Wikimedia Commons, and uses motion graphics for any scene it cannot cover. If the network is blocked, add `--source graphics`.
- Brand: `--brand "Name"`, and `--logo path.png` if the person attached a logo.
- A render takes seconds on a CPU. Use a new `--output` folder for each attempt.

## 4. Check before you hand it over

Read `videos/cut-01/sources.json`. For every scene with `"type": "footage"`, check that the clip's `title` matches the scene. Commons sometimes returns a lecture or an unrelated clip. If one is wrong, change that scene's `query` to other concrete words and render again into `videos/cut-02`. Stop after two retries. Scenes that fell back to graphics are acceptable.

## 5. Deliver

- Attach `web.mp4` (smaller, plays on phones). Also attach `video.mp4` if asked for the master. Show `poster.jpg` if you can display images.
- Say in one line which format and length you chose, and which scenes are motion graphics instead of footage.
- List the credits from `sources.json` (title, author, licence). CC BY and CC BY-SA require attribution when the video is published.
- Never commit rendered videos. `videos/` is ignored on purpose.

Narration with a real voice needs `python -m pip install -e ".[voice]"` and `vfg setup-voice` (a few hundred MB). Skip it unless the person asks for a voice. More detail: [README](README.md), [skill](skills/video-director/SKILL.md), [sources and licences](docs/STOCK.md).
