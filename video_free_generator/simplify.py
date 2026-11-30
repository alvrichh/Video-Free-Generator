"""Rescue plan: when a brief cannot be planned, keep its objects as keywords and film one per scene."""
from __future__ import annotations

import re

from .planner import _CLOSING, _QUOTE, _STOP, _TERMS, _WORD, language_of, validate_scenes

MAX_SCENES = 5
# Common things people ask to see, so stock searches run in English.
EXTRA_TERMS = {
    'perro': 'dog', 'perros': 'dogs', 'gato': 'cat', 'gatos': 'cats', 'pelota': 'ball', 'caballo': 'horse',
    'pájaro': 'bird', 'pájaros': 'birds', 'pez': 'fish', 'peces': 'fish', 'vaca': 'cow', 'vacas': 'cows',
    'gente': 'people', 'persona': 'person', 'personas': 'people', 'chica': 'woman', 'chico': 'man',
    'mujer': 'woman', 'hombre': 'man', 'niño': 'child', 'niña': 'girl', 'niños': 'children', 'familia': 'family',
    'amigos': 'friends', 'clienta': 'customer', 'cliente': 'customer', 'clientes': 'customers',
    'ropa': 'clothes', 'vestido': 'dress', 'zapatos': 'shoes', 'tienda': 'shop', 'escaparate': 'shop window',
    'probador': 'fitting room', 'caja': 'checkout', 'bolsa': 'shopping bag', 'rebajas': 'sale', 'calle': 'street',
    'puerta': 'door', 'cartel': 'sign', 'casa': 'house', 'cocina': 'kitchen', 'comida': 'food', 'mesa': 'table',
    'restaurante': 'restaurant', 'bar': 'bar', 'cerveza': 'beer', 'vino': 'wine', 'panadería': 'bakery',
    'pastel': 'cake', 'tarta': 'cake', 'fruta': 'fruit', 'leche': 'milk', 'chocolate': 'chocolate',
    'gimnasio': 'gym', 'pesas': 'weights', 'correr': 'running', 'corriendo': 'running', 'bailando': 'dancing',
    'jugando': 'playing', 'nadando': 'swimming', 'comiendo': 'eating', 'bebiendo': 'drinking',
    'trabajando': 'working', 'cocinando': 'cooking', 'comprando': 'shopping', 'riendo': 'laughing',
    'sonriendo': 'smiling', 'paseando': 'walking', 'caminando': 'walking', 'volando': 'flying',
    'coche': 'car', 'coches': 'cars', 'moto': 'motorbike', 'avión': 'airplane', 'barcos': 'ships',
    'oficina': 'office', 'ordenador': 'computer', 'móvil': 'phone', 'teléfono': 'phone', 'reunión': 'meeting',
    'equipo': 'team', 'fábrica': 'factory', 'obra': 'construction site', 'hospital': 'hospital',
    'escuela': 'school', 'colegio': 'school', 'libro': 'book', 'libros': 'books', 'música': 'music',
    'jardín': 'garden', 'parque': 'park', 'árbol': 'tree', 'árboles': 'trees', 'flor': 'flower',
    'lluvia': 'rain', 'nieve': 'snow', 'sol': 'sun', 'cielo': 'sky', 'nubes': 'clouds', 'noche': 'night',
    'mañana': 'morning', 'lago': 'lake', 'campo': 'countryside', 'pueblo': 'village', 'puente': 'bridge',
    'cruzando': 'crossing', 'feliz': 'happy', 'felices': 'happy', 'irlanda': 'ireland', 'españa': 'spain',
    'ola': 'wave', 'olas': 'waves', 'arena': 'sand', 'fuego': 'fire', 'agua': 'water', 'luz': 'light',
}
# Requests, formats and style words: they describe the video, not what the camera should see.
FILLER = set("""
quiero quieres quiere queremos hazme haz hace hacer hagas crea crear creame créame genera generar generame
produce producir make create generate please can could would want need necesito video vídeo videos vídeos
clip clips spot anuncio anuncios reel reels tiktok instagram youtube facebook story stories short shorts
segundos segundo seconds second secs minuto minutos minute minutes horizontal vertical cuadrado square
portrait landscape formato format inglés ingles english español espanol spanish francés frances french
alemán german italiano italian portugués idioma language música musica music canción song sonido sound
usa usar use using entrega entregar deliver dame give mp4 créditos creditos credits final termina terminar
acaba acabar end ending que sea salga salgan salen sale aparezca aparezcan aparece aparecen vean vea ver
see muestra muestre muestren mostrar show showing enseña enseñar bonito bonita bonitos bonitas emotivo
emotiva chulo chula guay precioso preciosa cool nice beautiful lovely emotional estilo style cinematic
cinematográfico cinematografico hola hello hi gracias thanks thank porfa favor algo algún alguna mucho
mucha muy very también tambien also cada every todo toda todos todas fin mis tus nuestro nuestra nuestros
nuestras my your this that these those esta este estos estas ese esa eso unos unas otro otra como like
sin without más mas menos less after antes before primero first pero but tiene tener have has será sera
will just solo sólo only bien well mejor better narración narracion narration narrador voz voice
texto text frase locución locucion
""".split())


def _translate(word):
    return _TERMS.get(word) or EXTRA_TERMS.get(word) or word


def _closing_and_rest(prompt):
    closing, rest = '', prompt
    match = _CLOSING.search(rest)
    if match:
        closing = next((value.strip() for value in match.groups() if value), '')
        rest = rest[:match.start()] + ' ' + rest[match.end():]
    quotes = re.findall(_QUOTE, rest)
    if quotes and not closing:
        closing = quotes[-1].strip()
    rest = re.sub(_QUOTE, ' ', rest)
    return closing[:80].strip(' .'), rest


def keywords(prompt, limit=MAX_SCENES):
    """Return the brief's distinct content words in order, without requests, formats or numbers."""
    _, rest = _closing_and_rest(prompt or '')
    found = []
    for word in re.findall(_WORD, rest.lower()):
        word = word.strip("-'")
        if len(word) < 3 or word.isnumeric() or word in _STOP or word in FILLER or word in found:
            continue
        found.append(word)
        if len(found) == limit:
            break
    return found


def keyword_plan(prompt, duration=15):
    """A plan that always validates: one scene per keyword, the subject kept in every search."""
    closing, _ = _closing_and_rest(prompt or '')
    words = keywords(prompt)
    lang = language_of(prompt or '') if prompt else 'es'
    rows = []
    subject = _translate(words[0]) if words else ''
    for index, word in enumerate(words):
        title = word[:1].upper() + word[1:]
        query = _translate(word) if index == 0 else f'{_translate(word)} {subject}'
        rows.append(dict(title=title, narration=title + '.', query=query, lang=lang))
    if not rows:
        title = closing or 'Tu vídeo'
        rows.append(dict(title=title, narration=title + '.', query='', lang=lang))
        closing = ''
    if closing:
        rows.append(dict(title=closing, narration=closing, query='', lang=lang, kind='endcard'))
    plan = {'version': 1, 'scenes': validate_scenes(rows, float(duration))}
    return plan, words
