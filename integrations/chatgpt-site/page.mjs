export const html = `<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="referrer" content="no-referrer">
<title>Conectar · Video Free Generator</title>
<style>
:root{color-scheme:light;--ink:#252925;--paper:#fff6e8;--green:#226847;--line:#c9c4b8}
*{box-sizing:border-box}body{margin:0;background:#eae6db;color:var(--ink);font:17px/1.5 "DM Sans",system-ui,sans-serif}
header,main,footer{max-width:760px;margin:auto;padding:20px clamp(18px,5vw,46px)}
header{display:flex;align-items:center;gap:12px;font-weight:700}header svg{width:42px;height:42px}main{background:var(--paper);border:1px solid var(--line);border-radius:18px;padding-top:30px;padding-bottom:30px}h1{font-size:clamp(30px,5vw,45px);line-height:1.04;letter-spacing:-.04em;margin:4px 0 16px}p{margin:10px 0 18px}ol{margin:1rem 0;padding-left:1.55rem}li{padding:3px 0 8px}a{color:var(--green);text-underline-offset:3px}label{display:block;font-weight:650;margin-bottom:6px}input,button{font:inherit;border-radius:8px}input{border:1px solid #716e65;background:#fffdfa;padding:12px;width:100%}button{margin-top:12px;border:0;background:var(--green);color:white;padding:11px 20px;cursor:pointer}button:disabled{opacity:.65}a:focus-visible,input:focus-visible,button:focus-visible{outline:3px solid #bb422b;outline-offset:3px}
#status{min-height:1.5em;margin:12px 0 0}#next{border-left:4px solid var(--green);padding-left:14px}footer{font-size:14px}code{overflow-wrap:anywhere}input:invalid:user-invalid{border-color:#b13820}
</style></head>
<body><header><svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64" aria-hidden="true">
  <title id="name">Video Free Generator</title>
  <defs><clipPath id="arm"><rect x="12" y="20" width="40" height="7" rx="2"/></clipPath></defs>
  <rect width="64" height="64" rx="15" fill="#204d39"/>
  <g transform="rotate(-14 13 27)">
    <rect x="12" y="20" width="40" height="7" rx="2" fill="#d4fc86"/>
    <path d="M19 20h6l-4 7h-6zm10 0h6l-4 7h-6zm10 0h6l-4 7h-6zm10 0h6l-4 7h-6z" fill="#17201d" clip-path="url(#arm)"/>
  </g>
  <rect x="12" y="29" width="40" height="23" rx="4" fill="#d4fc86"/>
  <path d="M28 34.5 38.5 40.5 28 46.5z" fill="#17201d" stroke="#17201d" stroke-width="1.5" stroke-linejoin="round"/>
</svg> <span>Video Free Generator</span></header>
<main><h1>Conecta tu generador a ChatGPT</h1>
<p>Configúralo una vez. Después podrás pedir un vídeo en el chat y descargar el MP4 desde la respuesta.</p>
<ol><li><a href="https://render.com/deploy?repo=https://github.com/alvrichh/Video-Free-Generator" target="_blank" rel="noopener noreferrer">Crea el servicio gratuito en Render</a> y espera hasta que aparezca como <strong>Live</strong>.</li>
<li>En el servicio de Render, copia <code>VFG_MCP_KEY</code> desde <strong>Environment</strong>. Abre la URL pública del servicio, introduce allí la clave y copia la dirección privada que aparecerá.</li>
<li>Pega esa dirección en el siguiente campo. Guárdala fuera del chat.</li></ol>
<form id="connect"><label for="endpoint">Dirección privada de Render</label><input id="endpoint" type="password" required autocomplete="off" spellcheck="false" autocapitalize="off" maxlength="240" placeholder="https://tu-servicio.onrender.com/mcp/…"><button id="submit" type="submit">Verificar y conectar</button></form>
<p id="status" role="status" aria-live="polite"></p>
<p id="next" hidden>En un chat, selecciona el plugin <strong>Video Free Generator</strong> y prueba «Crea un vídeo de 15 segundos en inglés sobre camiones cruzando el mar de Irlanda, con música».</p>
</main><footer><a href="https://github.com/alvrichh/Video-Free-Generator">Código del generador en GitHub</a></footer>
<script>
const statusText = document.querySelector('#status'), endpoint = document.querySelector('#endpoint'), button = document.querySelector('#submit'), next = document.querySelector('#next');
function show(result) {
  statusText.textContent = result.connected ? 'Conectado a ' + result.host + '.' : 'Pendiente de conectar.';
  next.hidden = !result.connected;
}
async function request(options) {
  const reply = await fetch('/api/connection', {credentials:'same-origin',cache:'no-store',...options});
  const data = await reply.json();
  if (!reply.ok) throw new Error(data.error || 'Vuelve a iniciar sesión e inténtalo de nuevo.');
  return data;
}
statusText.textContent = 'Comprobando la conexión…';
button.disabled = true;
request().then(show).catch(error => {statusText.textContent=error.message;}).finally(() => {button.disabled=false;});
document.querySelector('#connect').addEventListener('submit',async event => {
  event.preventDefault();
  button.disabled = true;
  statusText.textContent = 'Verificando el servicio. Si estaba en reposo, puede tardar un minuto…';
  try {
    const result = await request({method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({endpoint:endpoint.value.trim()})});
    endpoint.value = '';
    show(result);
  } catch (error) {statusText.textContent=error.message;}
  finally {button.disabled=false;}
});
</script></body></html>`;
