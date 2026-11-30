// ChatGPT Sites supplies the authenticated identity header at its trusted edge.
const SITE_MCP = "2026-07-28";
const RENDER_MCP = "2025-11-25";
const INFO = { name: "video-free-generator", version: "1.0.0" };
const INSTRUCTIONS = "Create a video once, keep its job_id, then call video_status until done. Give the user the web.mp4 and sources.json links.";
const RENDER_ENDPOINT = /^https:\/\/[a-z\d](?:[a-z\d-]{0,61}[a-z\d])?\.onrender\.com\/mcp\/[\w-]{32,128}$/;
const TOKEN = /^[\w-]{32,128}$/;
const JOB_HANDLE = /^[\w-]{80,210}$/;
const UUID4 = /^[a-f\d]{8}-[a-f\d]{4}-4[a-f\d]{3}-[89ab][a-f\d]{3}-[a-f\d]{12}$/i;
const FILES = ["web.mp4", "video.mp4", "captions.vtt", "sources.json", "crew.json", "poster.jpg"];
const encoder = new TextEncoder();
const decoder = new TextDecoder("utf-8", { fatal: true });

const tools = [
  {
    name: "video_create", title: "Create a short video",
    description: "Submit one render from a brief. Keep the job_id for video_status. Reuse a UUIDv4 request_id only when retrying the same submission. Auto can search Wikimedia Commons; graphics renders offline.",
    annotations: { readOnlyHint: false, destructiveHint: false, idempotentHint: false, openWorldHint: true },
    inputSchema: { type: "object", properties: {
      prompt: { type: "string", minLength: 1, maxLength: 1200 },
      duration: { type: "integer", minimum: 3, maximum: 30, default: 15 },
      format: { type: "string", enum: ["landscape", "portrait", "square"], default: "landscape" },
      source: { type: "string", enum: ["auto", "graphics"], default: "auto" },
      music: { type: "boolean", default: true },
      request_id: { type: "string", pattern: UUID4.source },
    }, required: ["prompt"], additionalProperties: false },
  },
  {
    name: "video_status", title: "Check progress and download a video",
    description: "Poll with the job_id returned to this ChatGPT user. A completed job includes temporary MP4 and source credit links.",
    annotations: { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false },
    inputSchema: { type: "object", properties: { job_id: { type: "string", pattern: JOB_HANDLE.source } }, required: ["job_id"], additionalProperties: false },
  },
];

const headers = { "cache-control": "private, no-store", "referrer-policy": "no-referrer", "x-content-type-options": "nosniff" };
const json = (data, status = 200) => Response.json(data, { status, headers });
const rpcResult = (id, result) => json({ jsonrpc: "2.0", id, result });
const rpcError = (id, code, message) => json({ jsonrpc: "2.0", id, error: { code, message } });
const toolError = message => ({ isError: true, content: [{ type: "text", text: message }] });
const object = value => value !== null && typeof value === "object" && !Array.isArray(value);
const isJSON = msg => msg.headers.get("content-type")?.split(";")[0].trim().toLowerCase() === "application/json";

async function readJSON(message, maxBytes) {
  if (!message.body || Number(message.headers.get("content-length")) > maxBytes) throw Error();
  const reader = message.body.getReader();
  const chunks = [];
  let bytes = 0;
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      bytes += value.byteLength;
      if (bytes > maxBytes) { await reader.cancel(); throw Error(); }
      chunks.push(value);
    }
  } finally { reader.releaseLock(); }
  const body = new Uint8Array(bytes);
  let offset = 0;
  for (const chunk of chunks) { body.set(chunk, offset); offset += chunk.byteLength; }
  return JSON.parse(decoder.decode(body));
}

function base64url(bytes) {
  return btoa(String.fromCharCode(...new Uint8Array(bytes))).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
}

function unbase64url(text) {
  return Uint8Array.from(atob(text.replaceAll("-", "+").replaceAll("_", "/")), c => c.charCodeAt(0));
}

async function settingsKey(env) {
  const encoded = env.VFG_SETTINGS_KEY;
  if (typeof encoded !== "string" || !/^[\w-]{43}$/.test(encoded)) throw Error();
  return crypto.subtle.importKey("raw", unbase64url(encoded), "AES-GCM", false, ["encrypt", "decrypt"]);
}

async function seal(key, value, context) {
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const cipher = await crypto.subtle.encrypt({ name: "AES-GCM", iv, additionalData: context }, key, encoder.encode(value));
  const packed = new Uint8Array(12 + cipher.byteLength);
  packed.set(iv);
  packed.set(new Uint8Array(cipher), 12);
  return base64url(packed);
}

async function openSealed(key, value, context) {
  const packed = unbase64url(value);
  const plain = await crypto.subtle.decrypt({ name: "AES-GCM", iv: packed.subarray(0, 12), additionalData: context }, key, packed.subarray(12));
  return decoder.decode(plain);
}

function validateEndpoint(value) {
  if (typeof value !== "string" || value.length > 240 || !RENDER_ENDPOINT.test(value) || new URL(value).href !== value) throw Error();
  return value;
}

async function connection(env, user) {
  const key = await settingsKey(env);
  const path = "connections/v1/" + base64url(await crypto.subtle.digest("SHA-256", encoder.encode(user)));
  const aad = encoder.encode(JSON.stringify(["connection-v1", user]));
  return {
    key,
    async read() {
      const item = await env.BUCKET.get(path);
      if (!item) return null;
      return validateEndpoint(await openSealed(key, await item.text(), aad));
    },
    async write(endpoint) { await env.BUCKET.put(path, await seal(key, endpoint, aad)); },
  };
}

async function remoteRPC(send, endpoint, method, params, signal) {
  const id = 1;
  const response = await send(endpoint, {
    method: "POST", redirect: "error", signal,
    headers: { "content-type": "application/json", accept: "application/json, text/event-stream", "MCP-Protocol-Version": RENDER_MCP },
    body: JSON.stringify({ jsonrpc: "2.0", id, method, params }),
  });
  if (!response.ok || response.redirected || !isJSON(response)) throw Error();
  const reply = await readJSON(response, 64 * 1024);
  if (reply?.jsonrpc !== "2.0" || reply.id !== id || !object(reply.result) || reply.error) throw Error();
  return reply.result;
}

async function checkRenderer(send, endpoint) {
  const signal = AbortSignal.timeout(65000); // Render Free can cold-start.
  const init = await remoteRPC(send, endpoint, "initialize", { protocolVersion: RENDER_MCP, capabilities: {}, clientInfo: INFO }, signal);
  if (init.protocolVersion !== RENDER_MCP || !object(init.capabilities?.tools)) throw Error();
  const list = await remoteRPC(send, endpoint, "tools/list", {}, signal);
  if (!Array.isArray(list.tools) || !tools.every(tool => list.tools.some(t => t?.name === tool.name))) throw Error();
}

async function configure(request, env, user, send) {
  if (!user) return json({ error: "Inicia sesión con ChatGPT." }, 401);
  if (request.method === "GET") {
    const endpoint = await (await connection(env, user)).read();
    return json(endpoint ? { connected: true, host: new URL(endpoint).hostname } : { connected: false });
  }
  if (request.method !== "POST") return json({ error: "Método no admitido." }, 405);
  if (request.headers.get("origin") !== new URL(request.url).origin) return json({ error: "Origen no autorizado." }, 403);
  if (!isJSON(request)) return json({ error: "Usa application/json." }, 415);
  let endpoint;
  try {
    const data = await readJSON(request, 1024);
    endpoint = validateEndpoint(data.endpoint);
  } catch { return json({ error: "Introduce la dirección privada de tu generador de Render." }, 400); }
  const store = await connection(env, user);
  try { await checkRenderer(send, endpoint); }
  catch { return json({ error: "No se pudo verificar el generador. Comprueba la dirección y que el servicio esté en marcha." }, 502); }
  await store.write(endpoint);
  return json({ connected: true, host: new URL(endpoint).hostname });
}

function validateArgs(name, args) {
  if (!object(args)) return false;
  const schema = tools.find(t => t.name === name).inputSchema;
  if (Object.keys(args).some(k => !Object.hasOwn(schema.properties, k))) return false;
  if (name === "video_status") return typeof args.job_id === "string" && JOB_HANDLE.test(args.job_id);
  return typeof args.prompt === "string" && !!args.prompt.trim() && Array.from(args.prompt).length <= 1200 &&
    (args.duration === undefined || (Number.isInteger(args.duration) && args.duration >= 3 && args.duration <= 30)) &&
    (args.format === undefined || schema.properties.format.enum.includes(args.format)) &&
    (args.source === undefined || schema.properties.source.enum.includes(args.source)) &&
    (args.music === undefined || typeof args.music === "boolean") &&
    (args.request_id === undefined || (typeof args.request_id === "string" && UUID4.test(args.request_id)));
}

const messages = {
  queued: "Your video is queued.", running: "Your video is rendering.", done: "Your video is ready.",
  error: "The render could not finish. Try a shorter prompt or graphics.", busy: "The render queue is full. Try again later.",
  not_found: "This job is unknown or has expired.",
};

async function retryId(user, endpoint, id) {
  // The upstream queue deduplicates UUIDs across its whole instance.
  const input = encoder.encode(JSON.stringify(["retry-v1", user, endpoint, id.toLowerCase()]));
  const bytes = new Uint8Array(await crypto.subtle.digest("SHA-256", input), 0, 16);
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = Array.from(bytes, b => b.toString(16).padStart(2, "0")).join("");
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join("-");
}

async function callTool(params, env, user, send) {
  if (!user) return toolError("Open the Site and sign in with ChatGPT.");
  const { name, arguments: args } = params;
  if (!validateArgs(name, args)) return toolError("Invalid tool arguments. Check the tool's input schema.");
  const store = await connection(env, user);
  const endpoint = await store.read();
  if (!endpoint) return toolError("Open the Video Free Generator Site and connect your Render service first.");
  const context = encoder.encode(JSON.stringify(["job-v1", user, endpoint]));
  let job = null;
  let upstreamArgs = args;
  if (name === "video_status") {
    try { job = await openSealed(store.key, args.job_id, context); } catch { return toolError(messages.not_found); }
    if (!TOKEN.test(job)) return toolError(messages.not_found);
    upstreamArgs = { job_id: job };
  } else if (args.request_id) {
    upstreamArgs = { ...args, request_id: await retryId(user, endpoint, args.request_id) };
  }
  const result = await remoteRPC(send, endpoint, "tools/call", { name, arguments: upstreamArgs }, AbortSignal.timeout(65000));
  const record = result.structuredContent;
  if (result.isError || !object(record) || !Object.hasOwn(messages, record.state)) throw Error();
  const safe = { state: record.state, message: messages[record.state] };
  if (record.state !== "busy" && record.state !== "not_found") {
    const raw = record.job_id;
    if (typeof raw !== "string" || !TOKEN.test(raw) || (job && raw !== job) || raw.includes(endpoint.split("/").pop())) throw Error();
    safe.job_id = job ? args.job_id : await seal(store.key, raw, context);
    if (record.state === "done") {
      safe.artifacts = {};
      for (const file of FILES) {
        const url = new URL(endpoint).origin + "/files/" + raw + "/" + file;
        if (record.artifacts?.[file] === url) safe.artifacts[file] = url;
      }
      if (!safe.artifacts["web.mp4"]) throw Error();
    }
  }
  return { content: [{ type: "text", text: JSON.stringify(safe) }], structuredContent: safe };
}

async function mcp(request, env, user, send) {
  if (request.method !== "POST") return json({ error: "Use POST." }, 405);
  if (!isJSON(request)) return json({ error: "Use application/json." }, 415);
  let data;
  try { data = await readJSON(request, 8192); } catch { return rpcError(null, -32700, "Invalid JSON or body size."); }
  if (!object(data) || data.jsonrpc !== "2.0" || typeof data.method !== "string") return rpcError(null, -32600, "Invalid request.");
  if (data.id === undefined && data.method === "notifications/initialized") return new Response(null, { status: 202, headers });
  const id = data.id;
  if (!(Number.isSafeInteger(id) || (typeof id === "string" && id.length <= 128))) return rpcError(null, -32600, "Invalid request ID.");
  switch (data.method) {
    case "server/discover":
      return rpcResult(id, { supportedVersions: [SITE_MCP], capabilities: { tools: {} }, serverInfo: INFO, instructions: INSTRUCTIONS });
    case "initialize":
      return rpcResult(id, { protocolVersion: data.params?.protocolVersion === RENDER_MCP ? RENDER_MCP : SITE_MCP, capabilities: { tools: {} }, serverInfo: INFO, instructions: INSTRUCTIONS });
    case "ping": return rpcResult(id, {});
    case "tools/list": return rpcResult(id, { tools });
    case "tools/call":
      if (!tools.some(t => t.name === data.params?.name)) return rpcError(id, -32602, "Unknown tool.");
      try { return rpcResult(id, await callTool(data.params, env, user, send)); }
      catch { return rpcResult(id, toolError("The renderer is unavailable or gave an invalid response. Check the connection on the Site.")); }
    default: return rpcError(id, -32601, "Method not found.");
  }
}

export function createWorker(html, send = fetch) {
  return {
    async fetch(request, env) {
      const { pathname } = new URL(request.url);
      const identity = request.headers.get("oai-authenticated-user-id");
      const user = identity && identity.length <= 255 ? identity : null;
      try {
        if (pathname === "/api/connection") return await configure(request, env, user, send);
        if (pathname === "/mcp") return await mcp(request, env, user, send);
        if (pathname === "/" && request.method === "GET") return new Response(html, { headers: { ...headers, "content-type": "text/html; charset=utf-8" } });
        return json({ error: "Not found." }, 404);
      } catch { return json({ error: "No se ha podido acceder a la configuración." }, 503); }
    },
  };
}
