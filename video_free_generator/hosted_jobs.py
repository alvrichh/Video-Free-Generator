"""Private, bounded render queue for the single-process hosted adapter."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass
from pathlib import Path

FILES = ('web.mp4', 'video.mp4', 'captions.vtt', 'sources.json', 'crew.json', 'poster.jpg')
SIZES = {'landscape': (640, 360), 'portrait': (360, 640), 'square': (480, 480)}
FPS = 20
MAX_RECORDS = 12
JOB_BYTES = 384 * 1024**2
RENDER_RSS = 320 * 1024**2
RENDER_SECONDS = 240
SESSION_MARKER = '.vfg-hosted-session-v1'
# Fixed failure reasons that may be logged; anything else is logged by exception type only.
REASONS = {'time budget exceeded', 'disk budget exceeded', 'memory budget exceeded', 'incomplete output',
           'Worker stopping.'} | {f'worker exited with code {n}' for n in range(-64, 256)}
LOG = logging.getLogger(__name__)


class BusyError(RuntimeError):
    """Retry after an existing render finishes."""


class JobNotFound(KeyError):
    """Unknown or expired job or artifact."""


class ArtifactNotReady(RuntimeError):
    """The job has no downloadable output yet."""


@dataclass
class _Job:
    token: str
    request: dict
    directory: Path
    retry_key: str | None
    state: str = 'queued'
    message: str = 'Waiting for the render worker.'
    finished: float | None = None
    simplified: str | None = None


def _remove(path):
    if path.is_symlink():
        path.unlink()
    elif path.exists():
        shutil.rmtree(path)


def _lock_store(base):
    handle = (base/'.worker.lock').open('a+b')
    try:
        if os.name == 'nt':
            import msvcrt
            if os.fstat(handle.fileno()).st_size == 0:
                handle.write(b'1')
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        handle.close()
        raise RuntimeError('Another worker already manages this render store.') from exc
    return handle


def _validate(prompt, duration, format, source, music, request_id):
    if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 1200:
        raise ValueError('Enter a prompt of 1–1200 characters.')
    if type(duration) is not int or not 3 <= duration <= 30:
        raise ValueError('Choose an integer duration of 3–30 seconds.')
    if not isinstance(format, str) or format not in SIZES or source not in ('auto', 'graphics') or type(music) is not bool:
        raise ValueError('Choose a supported format, source and music setting.')
    key = None
    if request_id is not None:
        try:
            u = uuid.UUID(request_id) if isinstance(request_id, str) else None
        except ValueError:
            u = None
        if not u or u.version != 4 or str(u) != request_id.lower():
            raise ValueError('Use a fresh random UUIDv4 as request_id, or omit it.')
        key = hashlib.sha256(u.bytes).hexdigest()
    return dict(prompt=prompt.strip(), duration=duration, format=format, source=source, music=music), key


def _summary(job):
    result = {'job_id': job.token, 'state': job.state, 'message': job.message}
    if job.state == 'done':
        result['artifacts'] = list(FILES)
        if job.simplified:
            result['simplified'] = job.simplified
    return result


def _disk_size(root):
    total = 0
    for folder, _, files in os.walk(root):
        for name in files:
            try:
                total += (Path(folder)/name).lstat().st_size
            except FileNotFoundError:
                pass
    return total


def _linux_tree_rss(pid):
    """Sample the worker plus its active encoders; Linux is the deployment platform."""
    if not sys.platform.startswith('linux'):
        return 0
    total, pending, visited = 0, [pid], set()
    while pending:
        current = pending.pop()
        if current in visited:
            continue
        visited.add(current)
        proc = Path('/proc')/str(current)
        try:
            for line in (proc/'status').read_text().splitlines():
                if line.startswith('VmRSS:'):
                    total += int(line.split()[1]) * 1024
                    break
            for thread in (proc/'task').iterdir():
                pending.extend(int(child) for child in (thread/'children').read_text().split())
        except (OSError, ValueError):
            continue
    return total


def _stop_process(proc):
    if os.name == 'nt':
        subprocess.run(['taskkill', '/pid', str(proc.pid), '/T', '/F'],
                       capture_output=True, timeout=15, check=False)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    proc.kill()
    proc.wait(timeout=15)


def _worker(request, directory):
    # The free host shares its CPU and memory with the MCP and HTTP server.
    if hasattr(os, 'sched_getaffinity'):
        try:
            os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
        except (OSError, ValueError):
            pass
    from .app import create_video, write_json
    from .simplify import keyword_plan
    cache, output = directory/'cache', directory/'output'
    kwargs = dict(output=output, cache=cache, model='basic', voice='none',
                  size=SIZES[request['format']], fps=FPS, duration=request['duration'],
                  music=request['music'])
    source = request['source']
    # The whole brief first; its keywords when the planner or the stock cannot cope; graphics last.
    if request.get('light'):
        attempts = [('keywords', 'graphics')]
    else:
        attempts = [('brief', source)] + ([('brief', 'graphics')] if source == 'auto' else [])
        attempts += [('keywords', source)] + ([('keywords', 'graphics')] if source == 'auto' else [])
    error, words, storyboard = None, None, directory/'keywords.json'
    for how, chosen in attempts:
        if how == 'brief' and chosen == 'graphics' and isinstance(error, ValueError):
            continue  # The planner rejected the brief; graphics would not change that.
        try:
            if how == 'keywords':
                if words is None:
                    plan, words = keyword_plan(request['prompt'], request['duration'])
                    write_json(storyboard, plan)
                create_video('', storyboard=storyboard, source=chosen, **kwargs)
            else:
                create_video(request['prompt'], source=chosen, **kwargs)
        except (ValueError, RuntimeError, OSError) as exc:
            error = exc
            _remove(cache)
            continue
        break
    else:
        raise error
    fallback = chosen == 'graphics' and source != 'graphics'
    if how == 'keywords':
        (output/'simplified.txt').write_text(', '.join(words or ())[:300], encoding='utf-8')
    # Public credits explain stock fallbacks without publishing raw provider exceptions.
    sources_path = output/'sources.json'
    sources = json.loads(sources_path.read_text(encoding='utf-8'))
    for shot in sources:
        if fallback or shot.get('note'):
            shot['note'] = 'Stock was unavailable for this cut. Original motion graphics were used.'
    sources_path.write_text(json.dumps(sources, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')


class RenderJobs:
    """A capability-addressed queue; run one server process per dedicated store."""

    def __init__(self, root: Path, *, ttl_seconds=3600, runner=None):
        if not isinstance(ttl_seconds, (int, float)) or not 0 < ttl_seconds <= 86400:
            raise ValueError('TTL must be positive and at most one day.')
        base = Path(root).resolve()/'vfg-hosted-jobs-v1'
        base.mkdir(mode=0o700, parents=True, exist_ok=True)
        if base.is_symlink():
            raise ValueError('Render store must be a real directory.')
        self._file_lock = _lock_store(base)
        try:
            # Remove only prior marked sessions inside this exclusively held store.
            for old in base.glob('session-*'):
                if not old.is_symlink() and (old/SESSION_MARKER).is_file():
                    _remove(old)
            self._session = Path(tempfile.mkdtemp(prefix='session-', dir=base))
            (self._session/SESSION_MARKER).touch()
        except BaseException:
            self._file_lock.close()
            raise
        self._ttl = ttl_seconds
        self._runner = runner
        self._condition = threading.Condition()
        self._stopping = threading.Event()
        self._jobs = {}
        self._keys = {}
        self._queue = deque()
        self._thread = threading.Thread(target=self._serve, name='vfg-hosted-render', daemon=True)
        self._thread.start()

    def _expire(self, reserve=False):
        now = time.monotonic()
        terminal = sorted((job for job in self._jobs.values() if job.finished is not None),
                          key=lambda job: job.finished)
        for job in terminal:
            elapsed = now-job.finished >= self._ttl
            if not elapsed and not (reserve and len(self._jobs) >= MAX_RECORDS):
                break
            if elapsed and job.retry_key is not None:
                # A Windows reader can hold an expired artifact open. A retry must get a fresh job.
                self._keys.pop(job.retry_key, None)
                job.retry_key = None
            try:
                _remove(job.directory)
            except OSError:
                # A download can keep the file open on Windows. Retry on the next sweep.
                continue
            self._jobs.pop(job.token)
            if job.retry_key is not None:
                self._keys.pop(job.retry_key, None)

    def create(self, prompt, duration=15, format='landscape', source='auto', music=True, request_id=None):
        payload, key = _validate(prompt, duration, format, source, music, request_id)
        with self._condition:
            if self._stopping.is_set():
                raise BusyError('The render worker is shutting down.')
            self._expire()
            if key and key in self._keys:
                job = self._jobs[self._keys[key]]
                if job.request != payload:
                    raise ValueError('Use a new request_id for a different render.')
                return _summary(job)
            if sum(job.finished is None for job in self._jobs.values()) >= 2:
                raise BusyError('The render queue is full. Try again after an existing job finishes.')
            self._expire(reserve=True)
            if len(self._jobs) >= MAX_RECORDS:
                raise BusyError('Render storage is busy. Please retry later.')
            token = secrets.token_urlsafe(32)
            directory = self._session/token
            directory.mkdir(mode=0o700)
            job = _Job(token, payload, directory, key)
            self._jobs[token] = job
            if key:
                self._keys[key] = token
            self._queue.append(job)
            self._condition.notify()
            return _summary(job)

    def _lookup(self, job_id):
        self._expire()
        job = self._jobs.get(job_id) if isinstance(job_id, str) else None
        if job is None or (job.finished is not None and time.monotonic()-job.finished >= self._ttl):
            raise JobNotFound('Unknown or expired render.')
        return job

    def status(self, job_id):
        with self._condition:
            return _summary(self._lookup(job_id))

    def artifact(self, job_id, filename):
        with self._condition:
            if filename not in FILES:
                raise JobNotFound('Unknown artifact.')
            job = self._lookup(job_id)
            if job.state != 'done':
                raise ArtifactNotReady('The render has no files available yet.')
            folder = job.directory/'output'
            path = folder/filename
            if path.resolve() != path or not path.is_file():
                raise JobNotFound('Unknown artifact.')
            return path

    def _subprocess(self, job, request):
        env = os.environ.copy()
        # The render needs the Pexels key, but never the page password or the MCP key.
        for secret in ('VFG_WEB_PASSWORD', 'VFG_MCP_KEY'):
            env.pop(secret, None)
        # FFmpeg can reject 4K originals before allocating decoded frames. Commons 720p is preferred.
        env['VFG_MAX_INPUT_PIXELS'] = str(1920 * 1088)
        for key in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'NUMEXPR_NUM_THREADS',
                    'VECLIB_MAXIMUM_THREADS', 'BLIS_NUM_THREADS'):
            env[key] = '1'
        proc = subprocess.Popen([sys.executable, '-m', 'video_free_generator.hosted_jobs', str(job.directory)],
                                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=(os.name != 'nt'), env=env)
        try:
            with proc.stdin:
                proc.stdin.write(json.dumps(request).encode())
            deadline = time.monotonic()+RENDER_SECONDS
            while proc.poll() is None:
                if self._stopping.wait(.35):
                    raise RuntimeError('Worker stopping.')
                if time.monotonic() > deadline:
                    raise RuntimeError('time budget exceeded')
                if _disk_size(job.directory) > JOB_BYTES:
                    raise RuntimeError('disk budget exceeded')
                if _linux_tree_rss(proc.pid) > RENDER_RSS:
                    raise RuntimeError('memory budget exceeded')
            if proc.returncode:
                raise RuntimeError(f'worker exited with code {proc.returncode}')
        finally:
            if proc.poll() is None:
                _stop_process(proc)

    def _serve(self):
        while True:
            with self._condition:
                self._expire()
                if self._stopping.is_set():
                    return
                if not self._queue:
                    self._condition.wait(timeout=min(30, self._ttl))
                    continue
                job = self._queue.popleft()
                job.state, job.message = 'running', 'Preparing the footage, music and captions.'
            out, cache = job.directory/'output', job.directory/'cache'
            state, message, simplified = 'error', 'The render could not finish. Try again in a minute.', None
            # A failed or over-budget render gets one light retry: keywords and motion graphics only.
            for light in (False, True):
                request = dict(job.request, light=True) if light else dict(job.request)
                try:
                    if self._runner is None:
                        self._subprocess(job, request)
                    else:
                        self._runner(request, out, cache)
                    if _disk_size(out) > JOB_BYTES or any(
                            (out/name).resolve() != out/name or not (out/name).is_file() or not (out/name).stat().st_size
                            for name in FILES):
                        raise RuntimeError('incomplete output')
                    _remove(cache)
                    marker = out/'simplified.txt'
                    if marker.is_file():
                        simplified = marker.read_text(encoding='utf-8', errors='replace')[:300] or None
                    state, message = 'done', 'Your video is ready.'
                    break
                except Exception as exc:
                    # Only fixed reasons or exception types are logged; the prompt never reaches the log.
                    reason = str(exc) if isinstance(exc, RuntimeError) and str(exc) in REASONS else type(exc).__name__
                    LOG.warning('A hosted render failed (%s)%s.', reason,
                                '' if light else '; retrying with keywords and motion graphics')
                    for folder in (out, cache):
                        try:
                            _remove(folder)
                        except OSError:
                            pass
                    if self._stopping.is_set():
                        break
            if state != 'done':
                try:
                    _remove(job.directory)
                except OSError:
                    pass
            job.simplified = simplified
            with self._condition:
                job.state, job.message, job.finished = state, message, time.monotonic()

    def close(self):
        with self._condition:
            self._stopping.set()
            self._condition.notify_all()
        self._thread.join()
        with self._condition:
            if not self._file_lock.closed:
                try:
                    _remove(self._session)
                finally:
                    self._jobs.clear()
                    self._keys.clear()
                    self._queue.clear()
                    self._file_lock.close()


if __name__ == '__main__':
    _worker(json.load(sys.stdin), Path(sys.argv[1]))
