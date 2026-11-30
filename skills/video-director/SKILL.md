---
name: video-director
description: Turn a creative brief into a locally rendered short video with the Video Free Generator project. Use for commercial spots, shot selection, narration, captions, stock licensing, optional ComfyUI shots and revisions to an existing cut.
---

# Video director

Work from a checkout of `alvrichh/Video-Free-Generator`. When a person sends one message and expects a finished video back, follow [AGENTS.md](../../AGENTS.md) step by step. Use the installed `vfg` command, or run `python -m video_free_generator` from the checkout. The README documents installation and the available sources.

The creative crew is part of the executable. To inspect its work before rendering, run `vfg plan "<brief>" --output storyboard.json --crew-output crew.json`. Read the separate writing, directing, lighting, editing and music contributions together with the coordinator's resolved choices. Change only requested scene fields before rendering the approved storyboard. [Production roles](../../docs/CREW.md)

- For an ordinary brief, use `vfg create "<brief>"`. For a directed edit, use `vfg plan "<brief>" --output storyboard.json`, refine the JSON, then run `vfg create --storyboard storyboard.json --output videos/cut-01`. Use a fresh output directory for each revision. Preserve approved lines, CTA and timing when the user asks for a small change.
- Write the shot as something the camera can see. Keep one subject or reference through the cut. For stock, use short visual search terms in English. For ComfyUI, replace the query with a descriptive camera and motion prompt. Match each piece of footage to the action it actually shows and use distinct shots.
- Each storyboard scene has `title`, `narration`, `query`, `duration` (seconds) and `lang`. Use `"kind":"endcard"` and an empty query for a closing card. A `card` with `label` and `value` can show a supplied metric. Keep titles short and preserve source numbers. With Kokoro, check the actual cut duration in `timeline.json`.
- Use the original authorised logo with `--logo` and optional `--brand`. Choose legible title placement, keep music under dialogue, and check pronunciation by listening to the rendered voice. Use separate editorial scenes when intricate graphics compete with the action.
- Inspect the master, web MP4, subtitles and rights for each shot in `sources.json`. Check the first and last seconds, transition into the CTA, mobile legibility, and that credits survive the delivery format. When a source falls back to graphics or depicts an approximate action, say so plainly in the handoff.

The checkout includes [production notes](../../docs/PRODUCTION.md), [stock sources](../../docs/STOCK.md), [voice setup](../../docs/VOICE.md) and [the ComfyUI workflow](../../docs/COMFY.md). For an installation of this skill outside the checkout, find those same paths in the repository.
