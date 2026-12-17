"""Command line entry point for the studio, planner and renderer."""
import argparse
import json
import os
import re
import sys
from pathlib import Path

from .app import create_video, default_cache, direct_video
from .local_planner import install_planner

SIZES = {'landscape':(1280,720), 'portrait':(720,1280), 'square':(960,960), 'full-hd':(1920,1080)}
# A phone brief usually names its destination instead of an aspect ratio.
FORMAT_HINTS = (('portrait', re.compile(r'\b(?:vertical|portrait|9:16|tik ?tok|reels?|youtube shorts|instagram stories)\b', re.I)),
                ('square', re.compile(r'\b(?:cuadrado|square|1:1)\b', re.I)))


def format_for(prompt):
    """Pick the frame a written brief asks for; landscape when it names none."""
    for name, pattern in FORMAT_HINTS:
        if prompt and pattern.search(prompt):
            return name
    return 'landscape'


def main(argv=None):
    parser = argparse.ArgumentParser(prog='vfg', description='Turn a written brief into a local video.')
    commands = parser.add_subparsers(dest='command')
    studio = commands.add_parser('studio', help='Start the browser app on this machine')
    studio.add_argument('--port', type=int, default=7860)
    studio.add_argument('--output-root', type=Path, default=Path('videos'))
    setup = commands.add_parser('setup-voice', help='Download and verify the optional Kokoro voice models')
    commands.add_parser('setup-planner', help='Download the optional local Qwen3 4B model using Ollama')
    commands.add_parser('setup-gpu', help='Report the GPU/RAM and the GGUF quantisation that fits for llama.cpp')
    comfy = commands.add_parser('setup-comfy', help='Check the GPU and download the Wan 2.2 5B files into ComfyUI')
    comfy.add_argument('--comfy-dir', type=Path, required=True, help='Your ComfyUI folder, the one with main.py')
    comfy.add_argument('--check', action='store_true', help='Only report the GPU and which files are in place')
    setup.add_argument('--directory', type=Path, default=Path(os.environ.get('VFG_KOKORO_DIR') or default_cache()/'kokoro'))
    plan = commands.add_parser('plan', help='Create an editable JSON storyboard')
    plan.add_argument('prompt')
    plan.add_argument('--duration', type=float)
    plan.add_argument('--output', type=Path)
    plan.add_argument('--crew-output', type=Path, help='Save the separate creative decisions without rendering')
    plan.add_argument('--ollama-model', default=os.environ.get('VFG_OLLAMA_MODEL'))
    plan.add_argument('--planner-backend', choices=['auto','ollama','llamacpp','basic'],
                        default=os.environ.get('VFG_PLANNER_BACKEND') or 'auto',
                        help='llamacpp runs a big quantized GGUF model on a consumer GPU (see setup-gpu)')
    plan.add_argument('--llamacpp-url', default=os.environ.get('VFG_LLAMACPP_URL'),
                        help='llama-server origin; may be another machine with a GPU')
    plan.add_argument('--llamacpp-model', default=os.environ.get('VFG_LLAMACPP_MODEL'))
    create = commands.add_parser('create', help='Render a new video from a prompt or storyboard')
    inputs = create.add_mutually_exclusive_group(required=True)
    inputs.add_argument('prompt', nargs='?')
    inputs.add_argument('--storyboard', type=Path)
    create.add_argument('-o','--output', type=Path)
    create.add_argument('--duration', type=float, help='Target seconds, 3 to 180; voice can extend the edit')
    create.add_argument('--format', choices=['auto', *SIZES], default='auto',
                        help='auto reads vertical, TikTok, Reels or square from the prompt; otherwise landscape')
    create.add_argument('--source', choices=['auto','commons','pexels','graphics','local','comfy'], default='auto')
    create.add_argument('--cache', type=Path)
    create.add_argument('--clips', type=Path, help='Your folder of licensed footage for --source local')
    create.add_argument('--ollama-model', default=os.environ.get('VFG_OLLAMA_MODEL'))
    create.add_argument('--planner-backend', choices=['auto','ollama','llamacpp','basic'],
                        default=os.environ.get('VFG_PLANNER_BACKEND') or 'auto',
                        help='llamacpp runs a big quantized GGUF model on a consumer GPU (see setup-gpu)')
    create.add_argument('--llamacpp-url', default=os.environ.get('VFG_LLAMACPP_URL'),
                        help='llama-server origin; may be another machine with a GPU')
    create.add_argument('--llamacpp-model', default=os.environ.get('VFG_LLAMACPP_MODEL'))
    create.add_argument('--voice', default=os.environ.get('VFG_VOICE') or 'auto', help='auto, none, or a Kokoro voice ID')
    create.add_argument('--model-dir', default=os.environ.get('VFG_KOKORO_DIR'), type=Path)
    create.add_argument('--no-music', action='store_true')
    create.add_argument('--logo', type=Path)
    create.add_argument('--brand')
    create.add_argument('--workflow', type=Path, help='ComfyUI API workflow JSON')
    create.add_argument('--server', default='http://127.0.0.1:8188', help='Local ComfyUI server')
    args = parser.parse_args(argv)
    try:
        if args.command in (None, 'studio'):
            from .studio import serve
            serve(getattr(args,'port',7860),getattr(args,'output_root',Path('videos')))
        elif args.command == 'setup-planner':
            print(install_planner())
        elif args.command == 'setup-gpu':
            from .gpu_planner import report
            print('\n'.join(report()))
        elif args.command == 'setup-comfy':
            from .comfy_setup import gpus, report, setup_comfy
            for line in report(args.comfy_dir):
                print(line)
            if not args.check:
                if not gpus():
                    print('Downloading anyway: copy the files to a machine with an NVIDIA GPU, or run this there.')
                for path in setup_comfy(args.comfy_dir, emit=lambda m: print(m, file=sys.stderr, flush=True)):
                    print(f'ready  {path}')
        elif args.command == 'setup-voice':
            from .voice_setup import setup_voice
            print(setup_voice(args.directory))
        elif args.command == 'plan':
            data, crew = direct_video(args.prompt,duration=args.duration,model=args.ollama_model,
                                      backend=args.planner_backend,llamacpp_url=args.llamacpp_url,
                                      llamacpp_model=args.llamacpp_model)
            targets = [p for p in (args.output, args.crew_output) if p]
            if len({p.resolve() for p in targets}) != len(targets) or any(p.exists() for p in targets):
                raise ValueError('Choose distinct new paths for the storyboard and crew report.')
            if args.crew_output:
                with args.crew_output.open('x',encoding='utf-8') as file:
                    json.dump(crew,file,indent=2,ensure_ascii=False)
                    file.write('\n')
            if args.output:
                with args.output.open('x',encoding='utf-8') as file:
                    json.dump(data,file,indent=2,ensure_ascii=False)
                    file.write('\n')
                print(args.output)
            else:
                print(json.dumps(data,indent=2,ensure_ascii=False))
        else:
            frame = format_for(args.prompt) if args.format == 'auto' else args.format
            if args.format == 'auto':
                print(f'Format: {frame}', file=sys.stderr, flush=True)
            out = create_video(args.prompt, output=args.output, source=args.source, duration=args.duration,
                               storyboard=args.storyboard, cache=args.cache, local_dir=args.clips, model=args.ollama_model,
                               voice=args.voice, model_dir=args.model_dir, music=not args.no_music, logo=args.logo,
                               brand=args.brand, size=SIZES[frame], workflow=args.workflow, server=args.server,
                               backend=args.planner_backend, llamacpp_url=args.llamacpp_url,
                               llamacpp_model=args.llamacpp_model,
                               progress=lambda msg: print(msg,file=sys.stderr,flush=True))
            print(out/'video.mp4')
    except (ValueError, RuntimeError, OSError, ImportError) as exc:
        print(f'vfg: {exc}',file=sys.stderr)
        return 1
    return 0
