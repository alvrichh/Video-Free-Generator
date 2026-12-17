"""Shared application service for the CLI and the local studio."""
import json
import importlib.util
import os
import tempfile
import uuid
from datetime import datetime
from pathlib import Path

from .planner import desired_duration, make_plan, validate_scenes
from .local_planner import choose_model


def default_output(base=Path('videos')):
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    return Path(base) / f'film-{stamp}-{uuid.uuid4().hex[:6]}'


def default_cache():
    home = os.environ.get('LOCALAPPDATA') or os.environ.get('XDG_CACHE_HOME') or Path.home()/'.cache'
    return Path(home) / 'video-free-generator'


def stock_providers(source):
    """Auto prefers Pexels when its free key is configured, then Commons; motion graphics cover the rest."""
    if source != 'auto':
        return [source]
    return (['pexels'] if os.environ.get('PEXELS_API_KEY', '').strip() else []) + ['commons']


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')


def from_storyboard(path, duration=None):
    data = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if not isinstance(data, dict) or data.get('version') != 1:
        raise ValueError('Expected a version 1 storyboard JSON.')
    original = data.get('scenes')
    scenes = validate_scenes(original, desired_duration('', duration) if duration is not None else None)
    for row, scene in zip(original, scenes, strict=True):
        for field, options in (('look',('neutral','warm','cool','high-contrast')),
                               ('score',('calm','upbeat','cinematic','none')),
                               ('cut',('straight','fade')), ('framing',('center','left','right'))):
            if field in row:
                if row[field] not in options:
                    raise ValueError(f'Unsupported {field} in storyboard: {row[field]}')
                scene[field] = row[field]
    return {'version':1, 'scenes':scenes}


def direct_video(prompt='', *, storyboard=None, duration=None, model=None, music=True, progress=None,
                 backend=None, llamacpp_url=None, llamacpp_model=None):
    from .crew import decide_crew
    backend = backend or os.environ.get('VFG_PLANNER_BACKEND') or None
    if backend not in (None, 'auto', 'ollama', 'llamacpp', 'basic'):
        raise ValueError('Planner backend must be auto, ollama, llamacpp or basic.')
    if backend == 'basic':
        backend, model = None, 'basic'
    chosen_model = None if backend == 'llamacpp' else choose_model(model)
    engine = 'llamacpp' if backend == 'llamacpp' else None
    plan = from_storyboard(storyboard, duration) if storyboard else make_plan(
        prompt, duration, chosen_model, backend=engine,
        llamacpp_url=llamacpp_url, llamacpp_model=llamacpp_model)
    plan['script_source'] = 'storyboard' if storyboard else (
        'llamacpp' if engine else 'ollama' if chosen_model else 'rules')
    return decide_crew(prompt or '',plan,model=chosen_model,music=music,progress=progress,
                       locked=bool(storyboard),backend=engine,
                       llamacpp_url=llamacpp_url,llamacpp_model=llamacpp_model)


def create_video(prompt='', *, output=None, source='auto', duration=None, storyboard=None,
                 cache=None, local_dir=None, model=None, voice='auto', model_dir=None,
                 music=True, logo=None, brand=None, size=(1280,720), fps=24,
                 workflow=None, server='http://127.0.0.1:8188', progress=None,
                 backend=None, llamacpp_url=None, llamacpp_model=None):
    from .render import render
    from .stock import find_clip, StockError

    output = Path(output) if output is not None else default_output()
    if output.exists():
        raise FileExistsError(f'Choose a new output directory: {output}')
    if source not in ('auto', 'commons', 'pexels', 'local', 'comfy', 'graphics'):
        raise ValueError(f'Unknown source: {source}')
    if source == 'local' and (not local_dir or not Path(local_dir).is_dir()):
        raise ValueError('--source local requires --clips pointing to a directory.')
    if source == 'comfy' and (not workflow or not Path(workflow).is_file()):
        raise ValueError('--source comfy requires --workflow with an exported API workflow.')
    if logo and not Path(logo).is_file():
        raise ValueError('Logo file not found.')
    model_dir = Path(model_dir or os.environ.get('VFG_KOKORO_DIR') or default_cache()/'kokoro')
    cache = Path(cache) if cache else default_cache()
    emit = progress or (lambda message: None)
    emit('Preparing the storyboard')
    plan, crew = direct_video(prompt, storyboard=storyboard, duration=duration, model=model, music=music,
                              progress=emit, backend=backend, llamacpp_url=llamacpp_url,
                              llamacpp_model=llamacpp_model)
    rows = plan['scenes']
    if voice == 'auto':
        supported = {'en':'bm_george', 'es':'ef_dora'}
        ready = all((model_dir/name).is_file() for name in ('kokoro-v1.0.onnx','voices-v1.0.bin'))
        voice = supported.get(rows[0]['lang'],'none') if ready and importlib.util.find_spec('kokoro_onnx') else 'none'
        if voice == 'none':
            emit('Using music/captions without narration. Set up a compatible Kokoro voice to add speech.')
    used = set()
    scenes, sources = [], []
    for index, row in enumerate(rows, 1):
        scene = dict(row)
        asset, note = None, None
        if row.get('kind') != 'endcard' and row['query'] and source != 'graphics':
            emit(f'Finding shot {index}/{len(rows)}: {row["query"]}')
            if source == 'comfy':
                from .comfy import generate_clip
                asset = generate_clip(row['query'], cache, workflow=Path(workflow), server=server, seed=index)
            else:
                for provider in stock_providers(source):
                    try:
                        asset = find_clip(row['query'], cache, used, provider=provider,
                                          local_dir=Path(local_dir) if local_dir else None)
                    except StockError as exc:
                        if source != 'auto':
                            raise
                        note = str(exc)
                        continue
                    if asset is not None:
                        note = None
                        break
                if asset is None and source != 'auto':
                    raise ValueError(f'No unused {source} clip for scene {index} ({row["query"]}). Try another query, add footage, or select auto.')
            if asset is None:
                note = note or 'No unused matching clip passed the stock source filters.'
                emit(f'Scene {index} will use motion graphics. {note}')
            else:
                if asset['id'] in used:
                    raise ValueError(f'Duplicate shot for scene {index}.')
                used.add(asset['id'])
        scene['asset'] = asset
        scenes.append(scene)
        sources.append({'scene':index, 'query':row['query'], 'type':'footage' if asset else 'graphics',
                        'source':{k:v for k,v in asset.items() if k != 'path'} if asset else None,
                        'note':note})
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.vfg-', dir=output.parent) as temp:
        dest = Path(temp)/'film'
        dest.mkdir()
        emit('Rendering the master, web video and subtitles')
        render(scenes, dest, size=size, fps=fps, voice=voice, model_dir=Path(model_dir) if model_dir else None,
               music=music, logo=Path(logo) if logo else None, brand=brand)
        timeline = json.loads((dest/'timeline.json').read_text(encoding='utf-8'))
        for shot, entry in zip(sources, timeline['scenes'], strict=True):
            if shot['source']:
                shot['source']['changes'] = entry['asset'].get('changes', 'Trimmed and reframed, original audio replaced, titles added.')
        write_json(dest/'storyboard.json', plan)
        write_json(dest/'crew.json', crew)
        write_json(dest/'sources.json', sources)
        for file in ('video.mp4','web.mp4','captions.vtt','poster.jpg'):
            if not (dest/file).is_file() or not (dest/file).stat().st_size:
                raise RuntimeError(f'Renderer did not complete {file}.')
        dest.rename(output)
    emit('Finished')
    return output.resolve()
