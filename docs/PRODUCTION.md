# Del primer prompt al vídeo entregable

Esta es la receta que dio origen al generador. El anuncio de referencia se editó en CPU con metraje real, gráficos animados, voces locales y una mezcla propia. Mantener las tomas separadas del montaje permitió ajustar una frase o una tarjeta y volver a exportar el vídeo.

| Etapa | Herramientas utilizadas en el proceso original | Qué guardar para reproducirla |
|---|---|---|
| Dirección | Guion por escenas, lista de planos y una idea visual que se mantiene durante todo el spot | Prompt, idioma, texto pronunciado, duración, intención de cada plano y llamada a la acción literal |
| Selección | Pexels, Wikimedia Commons y archivos locales, fotogramas de contacto y recortes | Autor, enlace original, licencia, modificaciones y punto de entrada por toma. Comprobar la acción en varios fotogramas y elegir tomas distintas |
| Imagen y montaje | Pillow y NumPy para gráficos y rótulos, PyAV para decodificar e inspeccionar, FFmpeg a través de imageio-ffmpeg para convertir, concatenar y multiplexar | Guion gráfico, dimensiones, fps, orden de escenas, tipografías, logo original, fotogramas clave y fuentes de cada plano |
| Voz | Kokoro-82M con kokoro-onnx y ONNX Runtime. La voz británica del ejemplo fue `bm_george` | Una toma por frase, pronunciación de siglas y dominios, tiempos de voz, pista WAV y subtítulos WebVTT. [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) · [Runtime y descargas ONNX](https://github.com/thewh1teagle/kokoro-onnx) |
| Música | NumPy y SciPy para componer y mezclar una base instrumental. En el anuncio se usaron notas individuales CC0 de VSCO 2 Community Edition | Instrumental y voz por separado. Bajar el nivel de música durante la voz y escuchar la llamada a la acción completa. [Fuente de las muestras y licencia](https://github.com/sgossner/VSCO-2-CE) |
| Entrega | H.264, audio AAC, máster y compresión web, subtítulos seleccionables y póster | Reproducir ambos archivos, comprobar longitud, continuidad de imagen y voz, subtítulos, créditos y lectura en móvil |

La instalación de producción también tenía ComfyUI 0.45.0 con PyTorch CPU, un grafo de importación/exportación de vídeo y una plantilla de Wan 2.2 para GPU. Los planos reales del anuncio procedían de las fuentes de metraje. Para crear planos nuevos por inferencia local, sigue la [guía de ComfyUI y Wan](COMFY.md). Las dependencias de instalación de esta herramienta están en el archivo de proyecto. SciPy, PyAV y las muestras orquestales figuran aquí para documentar la cadena de producción original.

Para un nuevo encargo, empieza por una acción visible. Por ejemplo, pasa de «vídeo sobre ciclismo» a «una rueda en movimiento sobre adoquines, un mecánico ajusta el cambio, la ciclista vuelve a la carretera». Decide qué muestra cada escena con el sonido silenciado, graba las frases y ajusta los cortes a su duración. Usa material y datos autorizados para el proyecto que estés produciendo. Si empleas una marca, añade sus archivos originales y una licencia de uso adecuada al proyecto.
