import test from "node:test";
import assert from "node:assert/strict";
import { createWorker } from "./worker.mjs";

const site = "https://example.site.test";
const service = "https://my-video.onrender.com";
const secret = "s".repeat(43);
const endpoint = service + "/mcp/" + secret;
const rawJob = "r".repeat(43);
const files = Object.fromEntries(["web.mp4", "sources.json", "poster.jpg"].map(name => [name, service + "/files/" + rawJob + "/" + name]));

function fixture() {
  const rows = new Map(), upstream = [];
  const env = {
    VFG_SETTINGS_KEY: Buffer.from(crypto.getRandomValues(new Uint8Array(32))).toString("base64url"),
    BUCKET: {
      async put(k, v) { rows.set(k, v); },
      async get(k) { return rows.has(k) ? { text: async () => rows.get(k) } : null; },
    },
  };
  const stub = { state: "queued" };
  async function send(url, opts) {
    upstream.push({ url, opts });
    const data = JSON.parse(opts.body);
    if (stub.override) return stub.override(data, opts);
    let result;
    switch (data.method) {
      case "initialize": result = { protocolVersion: "2025-11-25", capabilities: { tools: {} } }; break;
      case "tools/list": result = { tools: [{ name: "video_create" }, { name: "video_status" }] }; break;
      case "tools/call": {
        if (data.params.name === "video_status") assert.equal(data.params.arguments.job_id, rawJob);
        const record = { state: stub.state, job_id: rawJob, message: endpoint, artifacts: stub.artifacts ?? files };
        result = { structuredContent: record, content: [{ type: "text", text: endpoint }] };
        break;
      }
      default: throw Error("Unexpected RPC");
    }
    return Response.json({ jsonrpc: "2.0", id: data.id, result });
  }
  const worker = createWorker("<h1>Video</h1>", send);
  const route = (path, options = {}, user = "alpha") => {
    const headers = new Headers(options.headers);
    if (user) headers.set("oai-authenticated-user-id", user);
    return worker.fetch(new Request(site + path, { ...options, headers }), env);
  };
  async function configure(value = endpoint, user = "alpha", origin = site) {
    return route("/api/connection", {
      method: "POST", headers: { "content-type": "application/json", origin }, body: JSON.stringify({ endpoint: value }),
    }, user);
  }
  async function rpc(method, params = {}, user = "alpha") {
    const response = await route("/mcp", {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params }),
    }, user);
    assert.equal(response.status, 200);
    return response.json();
  }
  const call = async (name, args, user) => (await rpc("tools/call", { name, arguments: args }, user)).result;
  return { rows, env, route, upstream, stub, configure, rpc, call };
}

test("discovery is public and creating a video requires an authenticated, configured user", async () => {
  const f = fixture();
  assert.equal(await (await f.route("/")).text(), "<h1>Video</h1>");
  assert.deepEqual((await f.rpc("server/discover", {}, null)).result.supportedVersions, ["2026-07-28"]);
  assert.equal((await f.rpc("initialize", { protocolVersion: "2025-11-25" }, null)).result.protocolVersion, "2025-11-25");
  assert.deepEqual((await f.rpc("tools/list", {}, null)).result.tools.map(t => t.name), ["video_create", "video_status"]);
  assert.equal((await f.call("video_create", { prompt: "Trucks" }, null)).isError, true);
  assert.match((await f.call("video_create", { prompt: "Trucks" })).content[0].text, /connect your Render/);
  assert.equal((await f.configure(endpoint, null)).status, 401);
  assert.equal((await f.route("/api/connection", {}, null)).status, 401);
  assert.equal(f.upstream.length, 0);
});

test("connection validates both tools and encrypts settings independently for each user", async () => {
  const f = fixture();
  const reply = await f.configure();
  assert.deepEqual(await reply.json(), { connected: true, host: "my-video.onrender.com" });
  assert.deepEqual(f.upstream.map(c => JSON.parse(c.opts.body).method), ["initialize", "tools/list"]);
  assert.equal(f.upstream.every(c => c.opts.redirect === "error" && c.opts.signal instanceof AbortSignal && c.url === endpoint), true);
  assert.equal(f.upstream.every(c => !("oai-authenticated-user-id" in c.opts.headers)), true);
  const [keyA, cipherA] = [...f.rows.entries()][0];
  assert.ok(!keyA.includes("alpha") && !cipherA.includes(endpoint) && !cipherA.includes(secret));
  assert.deepEqual(await (await f.route("/api/connection", {}, "beta")).json(), { connected: false });
  await f.configure(endpoint, "beta");
  const [keyB, cipherB] = [...f.rows.entries()][1];
  assert.notEqual(cipherA, cipherB);
  f.rows.set(keyB, cipherA);
  assert.equal((await f.route("/api/connection", {}, "beta")).status, 503);
  assert.deepEqual(await (await f.route("/api/connection")).json(), { connected: true, host: "my-video.onrender.com" });
});

test("only exact private Render endpoints and same-origin JSON writes can reach the renderer", async () => {
  const f = fixture();
  for (const bad of [service, endpoint + "/", endpoint + "?key=x", endpoint + "#x", endpoint.replace("https", "http"),
    endpoint.replace("my-video.", "my.evil."), endpoint.replace("my-video.", "evil.tld@my-video."), endpoint.replace("onrender.com", "onrender.com.evil"),
    endpoint.replace("onrender.com", "onrender.com:443"), endpoint.replace("/mcp/", "/fake/../mcp/"), "https://127.0.0.1/mcp/" + secret]) {
    assert.equal((await f.configure(bad)).status, 400, bad);
  }
  assert.equal((await f.configure(endpoint, "alpha", "https://other.example")).status, 403);
  assert.equal((await f.route("/api/connection", { method: "POST", headers: { origin: site }, body: "{}" })).status, 415);
  assert.equal(f.upstream.length, 0);
  assert.equal(f.rows.size, 0);
});

test("redirects, bad tool catalogs and oversized responses fail closed without replacing a working connection", async () => {
  const f = fixture();
  await f.configure();
  const original = [...f.rows.values()][0];
  for (const override of [
    () => new Response(null, { status: 302, headers: { location: "https://other.example" } }),
    req => Response.json({ jsonrpc: "2.0", id: 1, result: req.method === "initialize" ? { protocolVersion: "2025-11-25", capabilities: { tools: {} } } : { tools: [{ name: "video_status" }] } }),
    () => Response.json({ description: secret.repeat(2000) }),
    () => { throw Error(endpoint); },
  ]) {
    f.stub.override = override;
    const res = await f.configure(endpoint.replace("my-video", "new-video"));
    assert.equal(res.status, 502);
    assert.ok(!(await res.text()).includes(secret));
    assert.equal([...f.rows.values()][0], original);
  }
});

test("create, poll and return exact same-render MP4 links without leaking upstream text or MCP tokens", async () => {
  const f = fixture();
  await f.configure();
  const submission = await f.call("video_create", { prompt: "Road freight", duration: 7 });
  const job = submission.structuredContent.job_id;
  assert.ok(job && job !== rawJob);
  assert.equal(submission.structuredContent.state, "queued");
  assert.ok(!JSON.stringify(submission).includes(secret));
  f.stub.state = "running";
  assert.equal((await f.call("video_status", { job_id: job })).structuredContent.state, "running");
  f.stub.state = "done";
  f.stub.artifacts = { ...files, "video.mp4": endpoint, "captions.vtt": "https://other.example/file", "extra": endpoint };
  const final = await f.call("video_status", { job_id: job });
  assert.deepEqual(final.structuredContent.artifacts, files);
  assert.equal(final.structuredContent.job_id, job);
  assert.ok(!JSON.stringify(final).includes(secret));
  f.stub.artifacts = { "web.mp4": endpoint };
  assert.equal((await f.call("video_status", { job_id: job })).isError, true);
});

test("a second user or a changed renderer cannot poll another connection's job", async () => {
  const f = fixture();
  await f.configure();
  await f.configure(endpoint, "beta");
  const { job_id } = (await f.call("video_create", { prompt: "Sea" })).structuredContent;
  const before = f.upstream.length;
  assert.equal((await f.call("video_status", { job_id }, "beta")).isError, true);
  assert.equal(f.upstream.length, before);
  await f.configure(endpoint.replace("my-video", "new-video"));
  const after = f.upstream.length;
  assert.equal((await f.call("video_status", { job_id })).isError, true);
  assert.equal(f.upstream.length, after);
});

test("retries deduplicate within a user even on a shared renderer", async () => {
  const f = fixture();
  await f.configure();
  await f.configure(endpoint, "beta");
  const args = { prompt: "Sea", request_id: crypto.randomUUID() };
  const sent = [];
  for (const user of ["alpha", "alpha", "beta"]) {
    assert.ok(!(await f.call("video_create", args, user)).isError);
    sent.push(JSON.parse(f.upstream.at(-1).opts.body).params.arguments.request_id);
  }
  assert.equal(sent[0], sent[1]);
  assert.notEqual(sent[0], sent[2]);
  assert.notEqual(sent[0], args.request_id);
  assert.match(sent[0], /^[a-f\d]{8}-[a-f\d]{4}-4[a-f\d]{3}-[89ab][a-f\d]{3}-[a-f\d]{12}$/);
});

test("bounded tool arguments and busy, expired, failed jobs yield actionable responses", async () => {
  const f = fixture();
  await f.configure();
  const before = f.upstream.length;
  for (const args of [{ prompt: " " }, { prompt: "hi", duration: 900 }, { prompt: "hi", source: "http" }, { prompt: "hi", extra: true }, { prompt: "x".repeat(1201) }]) {
    assert.equal((await f.call("video_create", args)).isError, true);
  }
  assert.equal(f.upstream.length, before);
  f.stub.state = "busy";
  assert.equal((await f.call("video_create", { prompt: "Sea" })).structuredContent.state, "busy");
  f.stub.state = "queued";
  const { job_id } = (await f.call("video_create", { prompt: "Sea" })).structuredContent;
  for (const state of ["not_found", "error"]) {
    f.stub.state = state;
    assert.equal((await f.call("video_status", { job_id })).structuredContent.state, state);
  }
  const huge = await f.route("/mcp", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ padding: "x".repeat(8192) }) });
  assert.equal((await huge.json()).error.code, -32700);
});
