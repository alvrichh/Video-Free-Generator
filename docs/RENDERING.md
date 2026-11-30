# Picture, voice and delivery

The CPU renderer uses Pillow to typeset titles and composite the original logo, NumPy for the instrumental and dialogue mix, and FFmpeg for clip framing, animation, encoding and muxing. The Python dependency is imageio-ffmpeg. Its usual desktop wheels include FFmpeg. On other platforms set the standard IMAGEIO_FFMPEG_EXE variable to an installed FFmpeg executable with the libx264 and AAC encoders. [FFmpeg wrapper](https://github.com/imageio/imageio-ffmpeg)

The base render runs entirely offline once dependencies and any input footage are on disk. A real clip is cropped to fill the output canvas. Each cut uses a different asset. Short footage can stretch to 1.5 times its original running time. When the scene needs more time, an original animated graphic covers the remainder while the title and soundtrack continue. A supplied still or a procedural graphic receives a gentle camera push. Titles stay in the lower left. An optional transparent PNG logo keeps its proportions. A scene can include a glass fact card by supplying a label and a value, for example JSON `"card": {"label": "Pallets", "value": "12"}`.

## Scene direction

The renderer applies these optional storyboard choices to the exported picture and sound. An existing storyboard without these choices keeps its original edit.

| Scene field | Choices and effect |
|---|---|
| `look` | `neutral`, `warm`, `cool` or `high-contrast`. The grade affects the footage, still or procedural background. Logos and titles retain their own colours. |
| `framing` | `center`, `left` or `right`. When the source is wider than the canvas, retain that side of the shot. For original graphics, left and right put the motif on the corresponding side. |
| `cut` | `straight` or `fade`. A fade brings the incoming picture up from black over roughly a quarter of a second. Titles stay anchored throughout. The opening shot starts immediately. |
| `score` | `calm` uses soft keys and sustained chords, `upbeat` adds a quicker beat, bass and percussion, `cinematic` adds slower minor pads and a low pulse, and `none` silences the instrumental. The original plucked arrangement remains the default. |

The instrumental follows one sample clock across scenes. A change of arrangement has a short musical transition, and speech stays in front of the score. Disabling music for the whole film silences every arrangement.

## Optional natural speech

Install the project's voice extra and download the ONNX model and the voice bank from the Kokoro-ONNX model release into one local directory. Their filenames are `kokoro-v1.0.onnx` and `voices-v1.0.bin`. The current voice runtime supports Python 3.10–3.13. Inference uses the local model on CPU. Select a voice such as `bm_george` for British English, `af_heart` for American English or `ef_dora` for Spanish. The selected voice must exist in the downloaded voice bank. [Model and voice bank](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0) · [Kokoro model card](https://huggingface.co/hexgrad/Kokoro-82M)

The compositor measures each spoken phrase, times its subtitle and extends its scene if the natural reading takes longer than the requested duration. The instrumental plays quietly under the speech. With voice disabled, captions display the scene narration across the scheduled scene time. `timeline.json` records the resulting frame counts, final runtime and resolved credits.

## Export

| File | Use |
|---|---|
| `video.mp4` | High-quality H.264 master, 48 kHz stereo AAC, selectable captions. |
| `web.mp4` | Smaller H.264 encode with the same soundtrack and captions. Both files support progressive download. |
| `captions.vtt` | Captions for an HTML video player. |
| `poster.jpg` | Branded first-scene poster. |
| `timeline.json` | Scene timing, footage attribution and edits. For video scenes `footage_frames` counts the sourced portion and `graphic_tail_frames` counts any animated extension. Both MP4 comments include each asset's title, creator, source, licence and `changes`. |

Use the credits alongside a published video if the hosting platform strips MP4 metadata. A channel can use its own brand and artwork with the same package.
