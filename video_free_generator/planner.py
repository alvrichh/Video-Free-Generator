"""Turn a written brief into a portable shot list, optionally using local Ollama."""
import json
import math
import re
from urllib import request
from pathlib import Path

_SECONDS = r"(?<!\w)(\d{1,3})\s*[- ]?\s*(?:seconds?|segundos?|secs?|segs?|s)\b"
_WORD = r"[^\W_]+(?:[-'][^\W_]+)*"
_QUOTE = r'["“«]([^"”»\n]+)["”»]'
_STOP = set("a an and the of to with for in on from at your our their is as un una unos unas de del la el los las y en por con para que su al se sus mi mís show showing scene video film shot clip make create crea haz muestra plano planos escena escenas sobre about then luego despues después".split())
# Literal visual concepts make useful English stock searches for a bilingual brief.
_TERMS = {
    'camión':'truck','camiones':'trucks','carretera':'road','carreteras':'roads',
    'café':'coffee','cafés':'coffee','granos':'beans','cosecha':'harvest',
    'tueste':'coffee roasting','tostado':'coffee roasting','taza':'cup','bosque':'forest',
    'bosques':'forests','montaña':'mountain','montañas':'mountains','río':'river',
    'playa':'beach','mar':'sea','amanecer':'sunrise','atardecer':'sunset',
    'ciudad':'city','tren':'train','trenes':'trains','bicicleta':'bicycle',
    'palés':'pallets','almacén':'warehouse','ferri':'ferry','ferris':'ferries',
    'barco':'ship','puerto':'harbor','pan':'bread','flores':'flowers',
    'ascensor':'elevator','ascensores':'elevators','inspección':'inspection','inspecciones':'inspection',
    'subida':'climb','llegada':'arrival','mirador':'viewpoint','obrador':'bakery','horno':'oven',
    'cargando':'loading','carga':'loading','descargando':'unloading','saliendo':'departing',
    'declaración':'declaration','aduanas':'customs','actualizándose':'updating','rueda':'wheel',
    'rojo':'red','roja':'red','zorro':'fox','doce':'twelve','bicicletas':'bicycles',
}
# Story seeds are editorial examples; explicit scene descriptions always take precedence.
_SEEDS = [
    (r'\b(coffee|café|espresso)\b',
     [('Coffee cherries','Coffee cherry harvest','Cerezas de café'),('Into the roaster','Coffee roasting beans','El tueste'),('The first pour','Espresso coffee pouring','El primer espresso')]),
    (r'\b(freight|logística|logistics|trucks|camiones)\b',
     [('At the loading bay','Forklift loading truck','En el muelle de carga'),('On the road','Truck on highway','En carretera'),('The delivery','Truck unloading pallets','La entrega')]),
    (r'\b(cycling|ciclismo|bicycles?|bicicletas?)\b',
     [('Before the ride','Bicycle wheel','Antes de salir'),('On the climb','Cyclist climbing hill','La subida'),('The open road','Bicycle country road','Carretera abierta')]),
]
_PREFIX = re.compile(r'^(?:(?:please\s+)?(?:make|create|generate|produce|haz|crea|genera|produce)\s+(?:(?:me|un|una|a|an)\s+)?|(?:a|un|una)\s+)?(?:(?:short|corto|cinematic|comercial|promocional|promotional|vertical|horizontal|square|portrait|landscape|de|\d+[- ]?(?:seconds?|segundos?))\s+)*(?:video|vídeo|film|spot|anuncio|commercial|montage|montaje|reels?|tik ?tok)\b\s*(?:(?:short|corto|commercial|comercial|promocional|cinemático|vertical|horizontal|cuadrado|square|(?:de\s+)?\d+[- ]?(?:seconds?|segundos?))\s*)*(?:(?:de|about|for|sobre|of|para|showing|featuring)\s+)?', re.I)
_SYSTEM = ('Return JSON with an array named scenes. For each scene give title '
           '(short, legible on screen), narration (one speakable sentence), query (concrete English '
           'stock footage keywords), and lang (two-letter language of narration). Follow the brief, '
           'audience, spoken language, exact CTA and chronology. Select distinct shots, 2–8 scenes, '
           'within the requested duration at a natural speaking pace. Never invent business metrics.')

_LANG_NAMES = {'inglés':'en','ingles':'en','english':'en',
               'español':'es','castellano':'es','spanish':'es'}
_NAMES = '|'.join(_LANG_NAMES)
_LANG_REQUEST = re.compile(
    rf'\b(?:(?:(?:con (?:voz|locución|narración)|(?:voiceover|narration))\s+)?(?:en|in)\s+({_NAMES})'
    rf'|({_NAMES})[- ](?:language|voiceover|voice-over|narration))\b', re.I)
_CLOSING = re.compile(
    r'\b(?:end (?:with|on)|close with|finish with|termina con|cierra con|finaliza con|'
    r'(?:y )?al final (?:que )?(?:diga|di)|cta)\s*[:=]?\s*'
    r'(?:["“«]([^"”»\n]+)["”»]|‘([^’\n]+)’|\'([^\'\n]+)\'|([^;\n]+))', re.I)
_VISUAL = re.compile(
    r'^(?:(?:first|next|then|finally|primero|después|luego|finalmente|y|and)\b[\s,:-]*)*'
    r'(?:(?:que se (?:vea|vean)|(?:quiero que )?(?:muestres|enseñes)|muestra(?:me)?|muéstrame|'
    r'enseña(?:me)?|enséñame|incluye|vemos|show|include|cut to|open (?:with|on)|we see|empieza con)\b'
    r'[\s,:-]*)?', re.I)
_VISUAL_START = re.compile(r'^(?:que se vean?|muestra|muéstrame|enseña|enséñame|incluye|vemos|'
                           r'show|include|cut to|open (?:with|on)|we see|empieza con)\b',re.I)
_STYLE = re.compile(r'^(?:(?:usa|use|add|incluye|con|with|sin|without|quiero|pon|que (?:sea|tenga))\s+)?'
                    r'(?:(?:un |una |some |the |a |más |more |upbeat |soft |quiet |natural )*)'
                    r'(?:música|music|voiceover|voice-over|narrador|locución|subtítulos|captions|subtitles|'
                    r'planos sin repetir|no repeated (?:shots|footage)|sin repetir|repeated (?:shots|footage))\b',re.I)
_SPOKEN = re.compile(r'\b(?:narración|locución|guion|guión|voiceover|voice-over|narration|script)'
                     r'\s*(?:[:=]|que diga)\s*'+_QUOTE,re.I)
_EDIT_NOTE = re.compile(r'^(?:no (?:repitas|repetir)|sin (?:planos|tomas|vídeos|videos) repetid[oa]s|'
                        r'que no se repitan|don.t repeat|avoid repeat|make it (?:upbeat|short|cinematic)|'
                        r'que sea (?:más |muy )?(?:corto|cinematográfico|dinámico|realista))\b',re.I)


def _detect_language(text):
    if re.search(r'[¿¡ñáíóú]|\b(el|los|las|con|para|crea|haz|sobre|un|una|segundos|'
                 r'vídeo|muestra|nuestro|nuestra|cada|sus|tu|tus|de|del|y|en)\b', text, re.I):
        return 'es'
    tokens = set(re.findall(_WORD,text.lower()))
    if tokens & {'the','a','an','our','with','its','on','to','is','we','of','your','and','it','in','from','under'}:
        return 'en'
    if tokens & set(_TERMS):
        return 'es'
    if tokens & set(_TERMS.values()):
        return 'en'
    return None


def language_of(text):
    return _detect_language(text) or 'en'


def desired_duration(prompt, explicit=None):
    if explicit is None:
        match = re.search(_SECONDS, prompt, re.I)
        explicit = int(match[1]) if match else 24
    value = float(explicit)
    if not math.isfinite(value) or not 3 <= value <= 180:
        raise ValueError('Duration must be between 3 and 180 seconds.')
    return value


def search_terms(text):
    tokens = re.findall(_WORD, text.lower())
    words = [_TERMS.get(token, token) for token in tokens if token not in _STOP and not token.isnumeric()]
    return ' '.join(dict.fromkeys(words[:7])) or text[:60]


def short_title(line):
    words = line.rstrip('.!?').split()
    if not words:
        return line
    short = ' '.join(words[:7])
    if len(words) > 7:
        short += '…'
    return short[:1].upper() + short[1:]


def _translation_help():
    return ValueError("For a free-form translation, use --ollama-model with a local model, "
                      "or supply the script in the final language, e.g. Narración: «The ferry is ready.»")


def _row(line, query, lang):
    line = line.strip()
    return dict(title=short_title(line),
                narration=line if line.endswith(('.', '!', '?', '…')) else line + '.',
                query=query, lang=lang)


def _topic_rows(topic, lang, needs_translation):
    # A named topic is different from an explicitly directed single shot.
    # Use distinct camera setups even when the subject has no built-in storyline.
    core = re.sub(r'^(?:(?:the|el|la|los|las|un|una|a|an)\s+)', '', topic, flags=re.I)
    for pattern, seed in _SEEDS:
        if re.fullmatch(pattern, core, re.I):
            return [_row(spanish if lang == 'es' else english, query, lang)
                    for english, query, spanish in seed]
    if needs_translation:
        # A dictionary can translate a single subject, not a customer's free-form copy.
        dictionary = _TERMS if lang=='en' else {value:key for key,value in _TERMS.items()}
        translated = dictionary.get(core.lower())
        if not translated:
            raise _translation_help()
        topic = translated
    terms = search_terms(topic)
    if re.search(r'\b(inspection|inspección|inspecciones|inspections|reparación|repair|mantenimiento|maintenance)\b',
                 topic, re.I):
        queries = (terms+' technician arrival', terms+' equipment check', terms+' written report')
        copy = ([topic, 'El técnico revisa el equipo.', 'Las observaciones quedan por escrito.'] if lang=='es'
                else [topic, 'A technician checks the equipment.', 'The findings go into the report.'])
        return [_row(line, query, lang) for line, query in zip(copy, queries)]
    if lang == 'es':
        copy = [topic, 'Los detalles, vistos de cerca.', 'La escena completa desde otro ángulo.']
    else:
        copy = [topic, 'A closer look brings out the details.', 'Those details make up the whole picture.']
    return [_row(line, terms + ' ' + shot, lang)
            for line, shot in zip(copy, ('wide shot', 'close-up detail', 'different angle'))]


def _shot_lines(body):
    # Treat a cut marker or a new subject as a scene boundary; keep natural
    # phrases such as "black and white" and "café con leche" together.
    fragments = re.split(r'(?:→|->|[;\n]|(?<=[.!?])\s+|,\s*|\s+(?:and then|y luego|'
                         r'después de esto|seguido de|followed by)\s+|\s+(?:y|and)\s+'
                         r'(?=(?:un|una|el|la|los|las|a|an|the|que se vea|show|muestra)\b))',
                         body, flags=re.I)
    lines = []
    for fragment in fragments:
        fragment = fragment.strip(' \t,.;:–-“”«»"')
        if not fragment or _STYLE.match(fragment) or _EDIT_NOTE.match(fragment):
            continue
        fragment = _VISUAL.sub('',fragment,count=1).strip(' ,.:–-')
        if fragment and not _STYLE.match(fragment):
            lines.append(fragment)
    return lines


def _written_plan(prompt):
    # Protect literal copy before interpreting language, durations or shot syntax.
    cta = _CLOSING.search(prompt)
    closing = next((value.strip() for value in cta.groups() if value), '') if cta else ''
    body = (prompt[:cta.start()] + prompt[cta.end():]) if cta else prompt
    spoken = _SPOKEN.search(body)
    script = spoken[1].strip() if spoken else None
    if spoken:
        body = body[:spoken.start()] + body[spoken.end():]
    request_lang = _LANG_REQUEST.search(body)
    requested = (_LANG_NAMES[next(value.lower() for value in request_lang.groups() if value)]
                 if request_lang else None)
    body = _LANG_REQUEST.sub('', body)
    brief_lang = language_of(body)
    lang = requested or (language_of(script) if script else brief_lang)
    body = re.sub(_SECONDS, '', body, flags=re.I).strip()
    body = body.strip(' \t\n.,;')
    body = re.sub(r'^(?:quiero (?:que (?:hagas|crees)|hacer)|me gustaría (?:hacer|crear)|'
                  r'i(?: would like| want) (?:you )?to (?:create|make))\s+', '', body, flags=re.I)
    body = re.sub(r'\bde\s+(?=sobre\b|para\b|de\b|:)', '', body, flags=re.I)
    body = _PREFIX.sub('', body).strip(' ,.-')
    body = re.sub(r'^(?:about|sobre|de|para|for)\s+', '', body, flags=re.I)
    # A colon introduces a literal shot list; topics by themselves get editorial coverage.
    directed = ':' in body or bool(_VISUAL_START.match(body))
    concept = ''
    if ':' in body:
        concept, shots = body.split(':',1)
        body = shots.strip() or concept.strip()
    body = re.sub(r'\s+(?:con (?:una )?música|with (?:upbeat |soft |quiet )?music)\b[^,.;]*', '', body, flags=re.I)
    # A subject followed by "Show …" provides context for the shots, not narration.
    visual_start = re.search(r'(?<=[.!?;])\s*(?=(?:que se vean?|muestra|muéstrame|enseña|include|show|cut to)\b)',
                             body, re.I)
    if visual_start:
        concept = body[:visual_start.start()].strip(' .;')
        body = body[visual_start.end():]
        directed = True
    lines = _shot_lines(body)
    if script:
        parts = re.split(r'(?<=[.!?…])\s+', script)
        if requested and _detect_language(script) not in (None, requested):
            raise _translation_help()
        if directed and len(lines) > len(parts):
            raise ValueError('Provide one spoken sentence per shot or use an editable storyboard.')
        rows = [_row(part, search_terms(lines[i] if i < len(lines) else part), lang)
                for i, part in enumerate(parts)]
    elif not lines:
        if not closing:
            raise ValueError('Describe the subject, shots or words to speak.')
        rows = []
    else:
        if len(lines) == 1 and not directed:
            rows = _topic_rows(lines[0], lang,
                               bool(requested and (_detect_language(lines[0]) or brief_lang) != requested))
        else:
            if requested and any((_detect_language(line) or brief_lang) != requested for line in lines):
                raise _translation_help()
            rows = [_row(line, search_terms(line), lang) for line in lines]
        if concept and not _STYLE.match(concept) and (not requested or _detect_language(concept) in (None, requested)):
            rows[0]['title'] = short_title(concept)
    if closing:
        rows.append(dict(title=closing, narration=closing, query='', lang=lang, kind='endcard'))
    return rows


def _ollama_plan(prompt, model, total):
    role = (Path(__file__).parent/'roles'/'writer.md').read_text(encoding='utf-8')
    payload = {'model':model, 'system':role+'\n'+_SYSTEM, 'prompt':f'{prompt}\nTarget length: {total:g} seconds.',
               'stream':False, 'format':'json', 'options':{'temperature':0.35}}
    req = request.Request('http://127.0.0.1:11434/api/generate', data=json.dumps(payload).encode(),
                          headers={'Content-Type':'application/json'})
    try:
        # Keep local briefs on the loopback interface even if a system proxy is set.
        opener = request.build_opener(request.ProxyHandler({}))
        with opener.open(req, timeout=180) as response:
            result = json.load(response)
        return json.loads(result['response'])['scenes']
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f'Could not plan with local Ollama model {model!r}. Check ollama serve and ollama list, or omit --ollama-model. {exc}') from exc


def _llamacpp_plan(prompt, total, url=None, model=None):
    from .gpu_planner import chat_json

    role = (Path(__file__).parent/'roles'/'writer.md').read_text(encoding='utf-8')
    try:
        reply = chat_json(role+'\n'+_SYSTEM, f'{prompt}\nTarget length: {total:g} seconds.',
                          url=url, model=model, temperature=0.35)
        return reply['scenes']
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        raise ValueError('Could not plan with llama.cpp. Check llama-server is running '
                         '(vfg setup-gpu shows how), or use --planner-backend basic. '
                         f'{exc}') from exc


def validate_scenes(rows, total=None):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 12:
        raise ValueError('A storyboard needs 1–12 scenes.')
    clean = []
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f'Scene {i} needs title, narration and query.')
        scene = {}
        for key in ('title','narration','query'):
            value = row.get(key)
            if not isinstance(value, str) or (key != 'query' and not value.strip()):
                raise ValueError(f'Scene {i}: invalid {key}.')
            scene[key] = value.strip()
        if len(scene['title']) > 150 or len(scene['narration']) > 700 or len(scene['query']) > 200:
            raise ValueError(f'Scene {i}: text too long for a short film.')
        lang = row.get('lang') or language_of(scene['narration'])
        if not isinstance(lang, str) or not re.fullmatch(r'[a-z]{2}', lang):
            raise ValueError(f'Scene {i}: use a two-letter language code.')
        scene['lang'] = lang
        if row.get('kind') == 'endcard':
            scene['kind'] = 'endcard'
        if 'card' in row:
            card = row['card']
            if not isinstance(card, dict) or not all(isinstance(card.get(k), str) and 0 < len(card[k]) <= 70 for k in ('label', 'value')):
                raise ValueError(f'Scene {i}: card needs a short label and value.')
            scene['card'] = {k:card[k] for k in ('label','value')}
        weight = float(row.get('duration', max(3, len(scene['narration'].split()) / 2.4)))
        if not math.isfinite(weight) or not 0 < weight <= 180:
            raise ValueError(f'Scene {i}: invalid duration.')
        scene['duration'] = weight
        clean.append(scene)
    weights = sum(row['duration'] for row in clean)
    if total is None and weights > 180:
        raise ValueError('The storyboard exceeds 180 seconds.')
    if total is not None:
        for scene in clean:
            scene['duration'] = scene['duration'] * total / weights
    return clean


def make_plan(prompt, duration=None, model=None, backend=None,
              llamacpp_url=None, llamacpp_model=None):
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 6000:
        raise ValueError('Enter a brief of 1–6000 characters.')
    total = desired_duration(prompt, duration)
    if backend == 'llamacpp':
        rows = _llamacpp_plan(prompt, total, llamacpp_url, llamacpp_model)
    elif model:
        rows = _ollama_plan(prompt, model, total)
    else:
        rows = _written_plan(prompt)
    if (model or backend == 'llamacpp') and isinstance(rows, list) and rows and isinstance(rows[-1], dict):
        closing = _CLOSING.search(prompt)
        if closing:
            literal = next((value.strip() for value in closing.groups() if value), '')
            # The last shot is the sign-off when the brief explicitly supplies its copy.
            rows[-1] = dict(rows[-1], title=literal, narration=literal, query='', kind='endcard')
    return {'version':1, 'scenes':validate_scenes(rows, total)}
