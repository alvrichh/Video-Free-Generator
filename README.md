<img src="video_free_generator/logo.svg" alt="Televisor retro con una puesta de sol, logo de Video Free Generator" width="72" height="72">

# Video Free Generator

Escribe un prompt y genera un vídeo en tu ordenador. La herramienta prepara el guion, busca planos reutilizables, monta las escenas con títulos y música y entrega dos MP4 con subtítulos y créditos. La instalación básica funciona en CPU y puede buscar en Wikimedia Commons sin cuenta. Puedes añadir narración local, un guionista con Ollama o generación de planos con ComfyUI.

[![Fotograma del ejemplo Field Notes, un zorro rojo](video_free_generator/sample.jpg)](examples/field-notes.mp4)

[Ver el ejemplo de 9 segundos](examples/field-notes.mp4) · [Guion que produjo el ejemplo](examples/field-notes.json) · [Crédito del metraje y del fotograma](video_free_generator/sample-credit.txt)

## Crear un vídeo desde ChatGPT

Hay dos caminos. Los dos funcionan desde el móvil.

**Sin configurar nada.** Pásale el repositorio a un asistente que pueda ejecutar código, por ejemplo el modo agente de ChatGPT o Codex. Copia este mensaje y cambia el brief:

> Usa https://github.com/alvrichh/Video-Free-Generator y sigue su AGENTS.md. Hazme un vídeo vertical de 15 segundos sobre una panadería de barrio: el horno al amanecer, el pan saliendo y una clienta sonriendo. Termina con «Te esperamos». Devuélveme el MP4.

[AGENTS.md](AGENTS.md) le indica al asistente cómo instalar el proyecto, escribir el guion con búsquedas en inglés, renderizar en 9:16, revisar que cada plano encaje y entregarte `web.mp4` con los créditos. Si el asistente no tiene internet, abre el enlace del repositorio en el móvil, descarga el ZIP (**Code → Download ZIP**), adjúntalo en el chat y envía el mismo mensaje. Sin conexión, el vídeo usa gráficos animados en lugar de metraje.

**Con un plugin.** Puedes pedir un vídeo de hasta 30 segundos y recibir el enlace al MP4 en el chat. La configuración inicial se hace en el navegador. El plugin usa tu servicio gratuito de Render para el montaje. [Desplegar en Render](https://render.com/deploy?repo=https://github.com/alvrichh/Video-Free-Generator) · [Conectar con ChatGPT paso a paso](docs/CHATGPT.md)

## Web privada en el móvil

El servidor gratuito también puede mostrar una página propia con contraseña: escribes la idea, pulsas **Generar vídeo** y lo compartes en WhatsApp o Instagram desde el mismo móvil. Se instala en la pantalla de inicio como una app y, con tu clave gratuita de Pexels, busca metraje real antes que gráficos. [Publicar la web en Hugging Face o Render](docs/WEB.md)

## El equipo creativo

Cada vídeo pasa por seis roles. El **guionista** escribe las escenas y la locución. El **director** elige el encuadre. **Iluminación** decide el tratamiento del color. El **editor** propone los cortes y fundidos. El **músico** elige el ritmo y el arreglo. El **coordinador** compara propuestas, respeta las decisiones que has fijado y entrega las instrucciones al montaje.

Con Ollama, los cuatro especialistas reciben el mismo brief y guion y preparan sus propuestas en llamadas independientes. El coordinador las revisa en otra llamada. En un equipo sin modelo, las seis funciones usan criterios locales reproducibles. En **Equipo creativo** puedes abrir el informe de cada vídeo y ver qué decidió cada uno. [Instrucciones editables de los seis roles](video_free_generator/roles) · [Cómo funciona la coordinación](docs/CREW.md) · [Decisiones del vídeo de ejemplo](examples/field-notes-crew.json)

## Abrir el estudio

Necesitas Git y Python 3.10 o posterior. Python 3.12 es una buena elección si quieres añadir la voz. En Windows PowerShell:

```powershell
git clone https://github.com/alvrichh/Video-Free-Generator.git
cd Video-Free-Generator
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\vfg.exe studio
```

En macOS o Linux, desde el repositorio clonado:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
vfg studio
```

Abre **http://127.0.0.1:7860**. Escribe el prompt, elige el formato y pulsa **Generar vídeo**. Al terminar puedes reproducirlo, descargar el máster o recuperar el guion para otra versión. Cada corte se guarda en una carpeta nueva dentro de `videos/`.

> Crea un vídeo de 18 segundos sobre café: una finca al amanecer, granos en el tostador y espresso en una taza. Termina con «Sabor de origen».

## Usarlo desde la terminal

Los ejemplos usan `vfg` con el entorno virtual activo. En Windows también puedes usar `.\.venv\Scripts\vfg.exe` directamente.

```console
vfg create "A 9-second video: red fox; end with «Stay curious.»" --brand "FIELD NOTES"
vfg create "Crea un vídeo de 12 segundos sobre ciclismo" --source graphics --format portrait
vfg plan "Una finca de café; el tueste; una taza de espresso" --output cafe.json --crew-output equipo.json
vfg create --storyboard cafe.json --output videos/cafe-01
```

Si no indicas `--format`, las palabras «vertical», «TikTok», «Reels» o «9:16» del prompt eligen el formato vertical, y «cuadrado» el 1:1. El director básico entiende escenas escritas en español o inglés. Usa frases cortas o separa las tomas con punto y coma. Puedes fijar una duración en el prompt o con `--duration`, y dar una frase de cierre entre comillas. Para una campaña con una historia más elaborada, el planificador opcional escribe el guion con un modelo local. En el JSON editable también puedes definir el texto exacto de cada toma, sus palabras de búsqueda, una tarjeta de datos y el cierre. `--logo ruta/logo.png` y `--brand "Tu marca"` incorporan tu identidad al montaje.

## Elegir de dónde salen las imágenes

| Modo | Qué hace |
| --- | --- |
| `auto` | Busca vídeos con licencia compatible en Pexels si has definido `PEXELS_API_KEY`, y después en Wikimedia Commons. Si una búsqueda falla o se queda sin tomas distintas, dibuja gráficos en movimiento y registra el motivo. |
| `commons` | Exige metraje de Commons para cada toma con búsqueda. Devuelve un error si una toma queda sin cubrir. |
| `pexels` | Busca a través de la API oficial con tu clave gratuita `PEXELS_API_KEY`. |
| `local` | Usa tus vídeos con `--clips ruta/carpeta`. Los nombres o los títulos en sus fichas deben describir la toma. |
| `graphics` | Crea fondos animados, rótulos y tarjetas. Funciona completamente sin conexión. |
| `comfy` | Envía cada toma a un servidor local de ComfyUI mediante un workflow API. Incluimos una plantilla Wan 2.2 y la lista de modelos. |

Con `auto`, `commons` o `pexels`, las palabras de búsqueda de las tomas se envían al proveedor elegido. Los archivos descargados se guardan en la caché del usuario. La herramienta evita repetir un clip dentro del vídeo. Elige el metraje que mejor represente tu historia y revisa sus atribuciones antes de distribuir el montaje. [Fuentes y licencias](docs/STOCK.md)

## Voz, guion con IA y ComfyUI

| Opción | Instalación y uso |
| --- | --- |
| Voz natural en CPU | Instala `python -m pip install -e ".[voice]"` y ejecuta `vfg setup-voice` una vez. Con los modelos disponibles, el modo automático elige George para inglés y Dora para español. Puedes fijar `--voice bm_george`, elegir `--voice none` o usar `--no-music`. [Guía de Kokoro y pesos verificados](docs/VOICE.md) |
| Dirección con Ollama | Instala y arranca Ollama. Ejecuta `vfg setup-planner` para descargar Qwen3 4B. El estudio y la terminal lo detectan en local. También puedes usar `--ollama-model nombre` o fijar `VFG_OLLAMA_MODEL`. Usa `--ollama-model basic` para el director sin modelo. [Instalar Ollama](https://ollama.com/download) · [Modelo Qwen3 4B](https://ollama.com/library/qwen3:4b) |
| Guionista grande en GPU | Ejecuta `vfg setup-gpu` para ver qué cuantización GGUF cabe en tu VRAM y RAM, sirve el modelo con llama.cpp y usa `--planner-backend llamacpp`. Sin gráfica, un modelo pequeño en CPU o `--llamacpp-url` hacia otra máquina con GPU. [Guía de llama.cpp y GPU](docs/GPU.md) |
| Generar planos con IA | Instala ComfyUI en su propio entorno en un equipo con GPU NVIDIA, ejecuta `vfg setup-comfy --comfy-dir ruta/a/ComfyUI` para descargar y comprobar los modelos y usa `vfg create "A cyclist on a forest trail" --source comfy --workflow workflows/wan22-5b-api.json`. [Instalación, pesos y pruebas de ComfyUI](docs/COMFY.md) |

*Open Source Higgsfield* es la convocatoria de Comfy que inspiró la exploración. El montaje de los anuncios se hizo con Python, FFmpeg, metraje y voz local. Este repositorio incluye esa receta y el camino opcional para crear imágenes en movimiento con modelos abiertos. [Convocatoria de Comfy](https://comfy.org/open-source-higgsfield) · [Paquetes y acciones del proceso original](docs/PRODUCTION.md)

## Entregables y skill

Cada carpeta contiene `video.mp4` (máster), `web.mp4`, `poster.jpg`, `captions.vtt`, `storyboard.json`, `timeline.json` y `sources.json`. El último archivo identifica las fuentes, autores y licencias. Los MP4 también llevan créditos en sus metadatos. Cuando hay voz, la duración de cada escena puede alargarse para que la frase termine de forma natural. [Detalles del montaje](docs/RENDERING.md)

Para dirigir el generador desde otra conversación, indica al agente que use la skill del repo: **“Usa la skill video-director de este repositorio y crea un spot de 20 segundos con este brief…”**. También puedes copiar la carpeta `skills/video-director` a tu directorio de skills. [Abrir la skill](skills/video-director/SKILL.md)

Ejecuta `python -m unittest discover -s tests -v` para comprobar el proyecto. El código original se distribuye bajo MIT. Los modelos y el material audiovisual mantienen sus propias licencias. [Licencia del código](LICENSE) · [Créditos del ejemplo](video_free_generator/sample-credit.txt)
