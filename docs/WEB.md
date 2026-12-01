# Web privada para el móvil

El servidor alojado puede mostrar una página propia, protegida con contraseña. Escribes una idea, eliges formato y duración y pulsas **Generar vídeo**. Al terminar puedes ver el vídeo, descargarlo o compartirlo directamente en WhatsApp o Instagram. La página se puede añadir a la pantalla de inicio del móvil y abrirse como una app.

La web usa el mismo servidor y la misma cola que el plugin de ChatGPT ([docs/CHATGPT.md](CHATGPT.md)). Sólo se activa si defines `VFG_WEB_PASSWORD`. Sin esa variable, el servidor funciona igual que antes y la página de conexión sigue en `/`. Con la web activa, esa página pasa a `/connect`. En `/` aparece una página de presentación con el botón **Entrar**, y el inicio de sesión está en `/login`.

## Secretos

| Variable | Para qué sirve |
| --- | --- |
| `VFG_WEB_PASSWORD` | La contraseña de la página. Debe tener al menos 10 caracteres; una frase de varias palabras es lo más fácil de recordar. Si la cambias, todos los móviles tienen que volver a entrar. |
| `VFG_MCP_KEY` | La clave del plugin de ChatGPT. El servidor no arranca sin ella. Usa un valor aleatorio largo aunque no vayas a usar el plugin. |
| `PEXELS_API_KEY` | Opcional. Tu clave gratuita de [Pexels](https://www.pexels.com/api/). Con ella, cada plano se busca primero en Pexels, después en Wikimedia Commons y, si no aparece nada, se dibuja con gráficos animados. |

Guarda estos valores sólo en el panel del alojamiento. No los escribas en el repositorio, en un chat ni en un archivo `.env` que vayas a subir. La clave de Pexels nunca llega al navegador: la usa el servidor cuando busca los planos.

## Publicar en Hugging Face Spaces

> Desde finales de noviembre de 2026, Hugging Face sólo deja crear Spaces **Docker** o **Gradio** con un plan de pago (PRO). Los Spaces gratuitos son sólo estáticos y no pueden ejecutar este servidor. Para publicar gratis, usa [Render](#publicar-en-render).

1. En [huggingface.co/new-space](https://huggingface.co/new-space) crea un Space con **SDK Docker** y el hardware gratuito **CPU basic**. Puede ser público: la página pide contraseña.
2. Sube los dos archivos de [`deploy/huggingface/`](../deploy/huggingface) a la raíz del Space: `README.md` y `Dockerfile`. El `Dockerfile` instala el programa desde este repositorio. Para fijar una versión probada, cambia `VFG_REF` por el identificador de un commit.
3. En **Settings → Variables and secrets** crea los secretos `VFG_WEB_PASSWORD`, `VFG_MCP_KEY` y, si la tienes, `PEXELS_API_KEY`.
4. Espera a que el Space muestre **Running**. Abre la app en su dirección directa, `https://<usuario>-<space>.hf.space`. La página del Space en huggingface.co la muestra dentro de un marco, y la web lo bloquea a propósito.
5. Entra con tu contraseña y genera un vídeo de prueba. En el móvil, usa **Instalar en el móvil** si aparece, o **Añadir a pantalla de inicio** desde el menú del navegador.

El servidor toma la dirección pública de la variable `SPACE_HOST` que Hugging Face define. Un Space gratuito se duerme tras un tiempo sin visitas; la primera visita después tarda un poco más en responder.

## Publicar en Render

La plantilla [`render.yaml`](../render.yaml) ya pide `VFG_WEB_PASSWORD` y `PEXELS_API_KEY` al crear el servicio. En un servicio existente, añádelas en **Environment** y vuelve a desplegar. Render Free tiene muy poca CPU, así que cada vídeo tarda más que en Hugging Face. El servicio se duerme tras 15 minutos sin tráfico y tarda alrededor de un minuto en despertar.

## Qué puedes generar

- Vídeos de 3 a 30 segundos: vertical de 360 × 640, horizontal de 640 × 360 o cuadrado de 480 × 480, a 20 fps.
- Si el texto no se puede planificar (por ejemplo, pide otro idioma o enumera demasiadas cosas), el vídeo se hace con sus palabras clave, una escena por objeto, y la página dice qué palabras usó. Si el servidor se queda sin tiempo o memoria, se reintenta una vez con palabras clave y gráficos animados.
- Dos montajes a la vez como máximo. Si la cola está llena, la página lo indica.
- Los vídeos y sus enlaces se borran una hora después de terminar, o antes si el servidor se reinicia o se duerme. Descarga o comparte el vídeo cuando esté listo.
- El guion lo escriben las reglas básicas del programa, sin modelo de IA. Para un guion más trabajado, usa el camino de [AGENTS.md](../AGENTS.md) o la instalación local con Ollama.

## Seguridad

- La sesión dura 30 días en el mismo navegador. **Salir** la cierra en ese dispositivo.
- Cinco contraseñas incorrectas desde la misma conexión bloquean los intentos durante 15 minutos. Treinta fallos en total bloquean a todo el mundo durante ese tiempo.
- Cada petición que cambia algo debe venir de la propia página. Las peticiones desde otras webs se rechazan.
- El proceso que monta el vídeo recibe la clave de Pexels, pero no la contraseña de la web ni la clave del plugin.

## Probar en tu ordenador

```console
python -m pip install -e ".[chatgpt]"
set VFG_PUBLIC_URL=https://localhost:7860
set VFG_MCP_KEY=una-clave-aleatoria-de-al-menos-32-caracteres
set VFG_WEB_PASSWORD=una-frase-de-prueba
python -m video_free_generator.chatgpt_server
```

En macOS o Linux usa `export` en lugar de `set`. Abre `http://localhost:7860`. La página acepta peticiones desde `localhost` para que puedas probarla sin certificado.
