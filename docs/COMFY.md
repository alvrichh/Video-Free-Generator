# Generar planos con ComfyUI

El generador puede editar metraje y gráficos en CPU. ComfyUI es una segunda fuente de planos. Con los modelos descargados funciona en tu máquina y el adaptador se conecta al puerto local. *Open Source Higgsfield* es el nombre de la convocatoria de Comfy y reúne proyectos independientes. El flujo de este repositorio utiliza los nodos nativos de vídeo de ComfyUI y Wan 2.2. [Convocatoria de Comfy](https://comfy.org/open-source-higgsfield) · [Ejemplos oficiales de Wan 2.2](https://comfyanonymous.github.io/ComfyUI_examples/wan22/)

## Preparar el equipo

1. Instala ComfyUI en un entorno separado siguiendo las instrucciones para tu sistema y tu GPU. En una instalación manual, instala la versión de PyTorch indicada para tu hardware y las dependencias de ComfyUI. [Instalación oficial](https://docs.comfy.org/installation/manual_install)
2. Comprueba la tarjeta gráfica y descarga los modelos con un solo comando desde el entorno del generador:

   ```console
   vfg setup-comfy --comfy-dir C:uta\ComfyUI --check
   vfg setup-comfy --comfy-dir C:uta\ComfyUI
   ```

   El primero sólo informa de la GPU NVIDIA y su memoria, y de qué archivos faltan. El segundo descarga unos 18 GB en las carpetas correctas, comprueba el tamaño y la huella SHA-256 de cada archivo y, si la conexión se corta, continúa donde se quedó al repetirlo. Los modelos no se guardan en el repositorio: GitHub no admite archivos tan grandes. Wan 2.2 5B necesita una GPU NVIDIA con unos 8 GB de VRAM o más; en CPU un plano de cinco segundos puede tardar días.

   Si prefieres descargarlos a mano, usa los tres archivos de la tabla y respeta sus nombres. El ejemplo utiliza el modelo Wan 2.2 TI2V de 5B parámetros. El modelo original y el reempaquetado de Comfy-Org se distribuyen bajo Apache 2.0. Reserva espacio para varios gigabytes por archivo. El tiempo y la memoria de generación dependen del dispositivo y de las dimensiones del plano. [Modelo original y condiciones](https://huggingface.co/Wan-AI/Wan2.2-TI2V-5B) · [Reempaquetado para ComfyUI](https://huggingface.co/Comfy-Org/Wan-2.2)
3. Desde el entorno y la carpeta de ComfyUI arranca el servidor local con `python main.py --listen 127.0.0.1 --port 8188 --offline --disable-all-custom-nodes`. Las descargas de modelos se hacen antes de arrancarlo en modo offline. Abre `http://127.0.0.1:8188/system_stats` para comprobar que responde.

| Archivo | Carpeta dentro de ComfyUI | Origen |
|---|---|---|
| `wan2.2_ti2v_5B_fp16.safetensors` | `models/diffusion_models/` | [Modelo 5B](https://huggingface.co/Comfy-Org/Wan-2.2/blob/main/split_files/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors) |
| `umt5_xxl_fp8_e4m3fn_scaled.safetensors` | `models/text_encoders/` | [Codificador de texto](https://huggingface.co/Comfy-Org/Wan-2.2/blob/main/split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors) |
| `wan2.2_vae.safetensors` | `models/vae/` | [VAE](https://huggingface.co/Comfy-Org/Wan-2.2/blob/main/split_files/vae/wan2.2_vae.safetensors) |

## Crear un plano

Para comprobar la lectura y exportación de vídeo en CPU, copia `examples/field-notes.mp4` a la carpeta `input/` de ComfyUI. Abre el [workflow visual de importación y exportación](../workflows/video-roundtrip-ui.json) en la interfaz de ComfyUI y pulsa *Run*. El grafo conecta `LoadVideo` a `SaveVideo`. Para generar contenido nuevo desde texto usa el workflow API de Wan que se describe a continuación.

El [grafo API incluido](../workflows/wan22-5b-api.json) genera 121 fotogramas de 1280 × 704 a 24 fps a partir de texto, unos cinco segundos. Usa el modo ComfyUI de la CLI para producir el vídeo completo. Para probar un solo plano desde la raíz del repositorio puedes ejecutar este código en el entorno del generador.

```python
from pathlib import Path
from video_free_generator.comfy import generate_clip

clip = generate_clip(
    "Close-up of a bicycle wheel rolling across sunlit cobblestones, camera at axle height",
    Path(".cache/video-free-generator"),
    workflow=Path("workflows/wan22-5b-api.json"),
    seed=17,
)
print(clip["path"])
```

La primera petición envía el grafo a `/prompt`, consulta el identificador de esa ejecución en `/history` y descarga el MP4 desde `/view`. Peticiones idénticas reutilizan la copia local. Si sustituyes un modelo por otro con el mismo nombre, utiliza una caché nueva. El argumento `timeout` permite ampliar los 900 segundos de espera predeterminados. Si se agota el plazo, revisa el identificador en la cola de ComfyUI antes de volver a enviar. [API local de ComfyUI](https://docs.comfy.org/development/comfyui-server/comms_routes)

## Usar otro grafo

Abre el ejemplo *5B → Text to video* desde la galería oficial, o un flujo local de tu elección. En el campo de texto positivo coloca `{{prompt}}`. Termina en `CreateVideo` → `SaveVideo` y elige MP4. Exporta el **formato API** desde el menú de workflows de ComfyUI. El archivo debe tener identificadores de nodos con `class_type` e `inputs`. En el JSON exportado puedes reemplazar el número de la semilla por la cadena `"{{seed}}"`; el adaptador enviará un entero. Prueba el grafo con un solo plano antes de montar el vídeo. [Flujos oficiales de texto e imagen a vídeo](https://comfyanonymous.github.io/ComfyUI_examples/wan22/)

Si ComfyUI devuelve un error de validación en un cargador de modelos, comprueba los tres nombres y reinicia el servidor tras instalar los archivos. Si se agota la memoria, reduce el largo temporal (por ejemplo, de 121 a 49 fotogramas) y las dimensiones en múltiplos de 32, o utiliza metraje de archivo.

## Comprobaciones de esta integración

En ComfyUI 0.45.0 se ejecutó el recorrido completo en un servidor CPU local con un grafo de cuatro nodos sin modelos. El cliente recibió un MP4 H.264 que se decodificó a cuatro fotogramas y un segundo. En ese mismo servidor, la validación del grafo Wan señaló los tres archivos de modelos ausentes. La generación de imágenes con Wan queda pendiente de una ejecución con esos pesos y hardware compatible. Las pruebas automatizadas del adaptador también cubren sustitución de texto y semilla, reutilización de caché, fallo de ejecución, salida vacía y tiempo de espera.
