"""A single-user local studio. Downloads are restricted to completed job artifacts."""
import json
import mimetypes
import os
import re
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .app import create_video, default_output
from .cli import SIZES

PUBLIC = Path(__file__).parent
FILES = {'video.mp4','web.mp4','poster.jpg','captions.vtt','storyboard.json','sources.json','crew.json'}


def studio_progress(message):
    phrases = {
        'Preparing the storyboard': 'Preparando el guion…',
        'Production crew: director, lighting, editor and musician are preparing proposals.':
            'El equipo de dirección, iluminación, montaje y música está preparando sus propuestas…',
        'Production crew: coordinator is reconciling the specialist proposals.':
            'Coordinación está reuniendo las propuestas del equipo creativo…',
        'Using music/captions without narration. Set up a compatible Kokoro voice to add speech.':
            'Preparando los subtítulos. Para añadir locución, configura una voz Kokoro.',
        'Rendering the master, web video and subtitles': 'Montando el máster, la versión web y los subtítulos…',
        'Finished': 'Vídeo listo.',
    }
    if match := re.match(r'^Finding shot (\d+/\d+): (.+)$',message):
        return f'Buscando el plano {match[1]} · {match[2]}'
    if match := re.match(r'^Scene (\d+) will use motion graphics\.',message):
        return f'Preparando gráficos animados para la escena {match[1]}…'
    if message.startswith('Production crew used rules for '):
        return 'Se han aplicado reglas locales en algunos roles. Encontrarás los detalles en «Equipo creativo».'
    return phrases.get(message, message)


def make_server(port, output_root):
    root = Path(output_root).resolve()
    jobs = {}
    lock = threading.Lock()
    token = secrets.token_urlsafe(24)

    def update(key, **fields):
        with lock:
            jobs[key].update(fields)

    def produce(key, data):
        try:
            path = create_video(data['prompt'], output=default_output(root), source=data['source'],
                                size=SIZES[data['format']], model=os.environ.get('VFG_OLLAMA_MODEL'),
                                voice=os.environ.get('VFG_VOICE') or 'auto', model_dir=os.environ.get('VFG_KOKORO_DIR'),
                                music=data['music'], progress=lambda message:update(key,message=studio_progress(message)))
            update(key, state='done', path=path, message='Vídeo listo.')
        except Exception as exc:
            update(key, state='error', message=str(exc))

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def local_host(self):
            return self.headers.get('Host') in {f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'}

        def reply(self, body, mime='application/json; charset=utf-8', status=200):
            if isinstance(body, dict):
                body = json.dumps(body,ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not self.local_host():
                return self.send_error(403)
            url = urlsplit(self.path).path
            if url == '/':
                html = (PUBLIC/'studio.html').read_text(encoding='utf-8').replace('__VFG_TOKEN__',token)
                return self.reply(html.encode(), 'text/html; charset=utf-8')
            if url in ('/logo.svg','/favicon.ico'):
                return self.reply((PUBLIC/'logo.svg').read_bytes(), 'image/svg+xml')
            if url in ('/sample.jpg','/sample-credit.txt'):
                p = PUBLIC/url[1:]
                if p.is_file():
                    return self.reply(p.read_bytes(), 'image/jpeg' if p.suffix=='.jpg' else 'text/plain; charset=utf-8')
            parts = url.strip('/').split('/')
            if len(parts) not in (2,3) or parts[0]!='jobs':
                return self.send_error(404)
            with lock:
                job = dict(jobs.get(parts[1],{}))
            if not job:
                return self.send_error(404)
            if len(parts)==2:
                return self.reply({k:job[k] for k in ('state','message')})
            if job['state']!='done' or parts[2] not in FILES:
                return self.send_error(404)
            file = job['path']/parts[2]
            if not file.is_file():
                return self.send_error(404)
            size = file.stat().st_size
            start, end = 0, size-1
            header = self.headers.get('Range','')
            if header:
                match = re.fullmatch(r'bytes=(\d+)-(\d*)',header)
                if not match:
                    return self.send_error(416)
                start, end = int(match[1]), min(int(match[2]) if match[2] else end,end)
                if start > end:
                    return self.send_error(416)
            self.send_response(206 if header else 200)
            self.send_header('Content-Type',mimetypes.guess_type(file.name)[0] or 'application/octet-stream')
            self.send_header('Accept-Ranges','bytes')
            if header:
                self.send_header('Content-Range',f'bytes {start}-{end}/{size}')
            self.send_header('Content-Length',str(end-start+1))
            self.end_headers()
            try:
                with file.open('rb') as src:
                    src.seek(start)
                    remaining = end-start+1
                    while remaining:
                        chunk = src.read(min(131072,remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
            except (BrokenPipeError,ConnectionResetError):
                return

        def do_POST(self):
            if not self.local_host() or self.headers.get('X-VFG-Token') != token:
                return self.send_error(403)
            if self.path!='/jobs':
                return self.send_error(404)
            try:
                length = int(self.headers.get('Content-Length','0'))
                if not 1<=length<=40000:
                    raise ValueError('Solicitud demasiado larga o vacía.')
                data = json.loads(self.rfile.read(length))
                if not isinstance(data,dict) or not isinstance(data.get('prompt'),str) or not 1<=len(data['prompt'].strip())<=6000:
                    raise ValueError('Escribe un prompt de entre 1 y 6000 caracteres.')
                if data.get('source') not in ('auto','graphics') or data.get('format') not in SIZES or type(data.get('music')) is not bool:
                    raise ValueError('Ajustes desconocidos.')
            except (ValueError,TypeError) as exc:
                return self.reply({'error':str(exc)},status=400)
            with lock:
                if any(job['state']=='working' for job in jobs.values()):
                    return self.reply({'error':'Ya hay un vídeo en producción.'},status=409)
                if len(jobs)>=100:
                    del jobs[next(iter(jobs))]
                key = secrets.token_hex(12)
                jobs[key] = {'state':'working','message':'Preparando el guion…'}
            threading.Thread(target=produce,args=(key,data),daemon=True).start()
            self.reply({'id':key},status=202)

    return ThreadingHTTPServer(('127.0.0.1',port), Handler)


def serve(port, output_root):
    with make_server(port, output_root) as server:
        print(f'Video Free Generator: http://127.0.0.1:{server.server_port}',flush=True)
        print(f'Output: {Path(output_root).resolve()}',flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
