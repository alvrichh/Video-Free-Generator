# Pedir un MP4 desde ChatGPT

El plugin recibe un encargo, lo envía a tu generador y consulta el progreso hasta que hay un MP4 para descargar. Puedes usarlo desde el navegador. La configuración inicial requiere una cuenta de Render y una cuenta de ChatGPT con acceso a Sites y permiso para crear plugins. [Disponibilidad de plugins alojados en Sites](https://help.openai.com/en/articles/20001547-hosting-a-plugin-with-chatgpt-sites)

## Conectar una vez

1. **Crea el generador.** Inicia sesión en Render, abre el despliegue de este repositorio y confirma que el servicio utiliza el plan **Free**. La plantilla prepara el programa y genera una clave privada. Espera al estado **Live**. [Desplegar Video Free Generator en Render](https://render.com/deploy?repo=https://github.com/alvrichh/Video-Free-Generator)
2. **Copia la dirección de conexión.** En el servicio de Render abre **Environment** y copia `VFG_MCP_KEY`. Visita la URL pública del propio servicio (o su ruta `/connect` si activaste la [web privada](WEB.md)) y usa **Copiar dirección para ChatGPT** con esa clave. La página prepara la dirección en tu navegador. Guárdala como una contraseña.
3. **Vincula tu plugin personal.** Abre tu Site privado de **Video Free Generator**, pega la dirección en **Dirección privada de Render** y pulsa **Verificar y conectar**. Cuando aparezca el nombre de tu servicio, abre **Plugins → Personal → Created by you** en ChatGPT y elige **Install** o **Connect** si se te pide. Si acabas de encontrar el proyecto en GitHub y todavía necesitas tu propio Site, usa la sección siguiente. [Instalar un plugin de Sites](https://help.openai.com/en/articles/20001547-hosting-a-plugin-with-chatgpt-sites)
4. **Pide un vídeo.** Selecciona el plugin en un chat y escribe, por ejemplo, «Crea un vídeo horizontal de 15 segundos en inglés sobre camiones cruzando el mar de Irlanda. Usa música y entrega el MP4 y los créditos». La respuesta incluye el MP4 cuando termina el montaje. Si el chat termina antes, pídele «Consulta el estado del mismo vídeo y dame el enlace».

## Crear el Site desde el repositorio

Si es tu primera vez, puedes darle a ChatGPT o Codex este encargo con el repositorio conectado y Sites disponible:

> Crea y publica para mí un Site privado llamado Video Free Generator con los archivos de integrations/chatgpt-site de alvrichh/Video-Free-Generator. Conserva el project_id que Sites asigne y combina con él hosting.example.json en .openai/hosting.json. El Site necesita la capacidad mcp y el binding R2 BUCKET. Genera 32 bytes aleatorios, codifícalos en base64url sin relleno y guarda el valor en el secreto de ejecución VFG_SETTINGS_KEY sin mostrarlo en el chat ni subirlo al código. Ejecuta las pruebas con Node y construye el Worker con node build.mjs desde esa carpeta. Muéstrame el enlace del Site y el plugin para instalarlo.

El módulo genera un Worker autocontenido en `dist/server/index.js`. Los ajustes se cifran por usuario en R2. Mantén estable `VFG_SETTINGS_KEY` tras publicar para que el plugin pueda leer las conexiones guardadas.

## Conexión directa para un equipo

Si tu workspace de Business, Enterprise o Edu permite servidores MCP personalizados, puedes usar la dirección privada de Render directamente. En ChatGPT web abre **Plugins → + → Add custom MCP server**, pega la dirección HTTPS, selecciona **No authentication** (la dirección lleva la clave), revisa las herramientas `video_create` y `video_status` y guarda la conexión. Un único endpoint compartido da a todos sus usuarios acceso al mismo servicio de montaje. [Permisos y configuración de servidores MCP en ChatGPT](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)

## Qué genera el servicio gratuito

- Vídeos de 3 a 30 segundos, a 20 fps. Horizontal de 640 × 360, vertical de 360 × 640 o cuadrado de 480 × 480.
- Gráficos animados o búsqueda de metraje reutilizable en Pexels (si defines `PEXELS_API_KEY`) y Wikimedia Commons, con gráficos cuando falta un plano compatible. Los seis roles creativos utilizan las reglas locales. Incluye música opcional, títulos y subtítulos. La narración, Ollama y ComfyUI son opciones de la instalación local.
- Un montaje en curso y otro en espera. El chat recibe enlaces al MP4, la versión web, el póster, los subtítulos, los créditos y las decisiones del equipo.
- **Descarga el MP4 al terminar.** Los enlaces son privados por posesión y caducan como máximo una hora después del montaje. También caducan si el servicio se reinicia o entra en reposo. Render Free entra en reposo tras 15 minutos sin tráfico y puede tardar alrededor de un minuto en volver a responder. [Límites de Render Free](https://render.com/docs/free)
