import { mkdir, readFile, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { html } from "./page.mjs";

const root = dirname(fileURLToPath(import.meta.url));
const worker = await readFile(join(root, "worker.mjs"), "utf8");
const out = join(root, "dist", "server");
await mkdir(out, { recursive: true });
const code = worker + "\nexport default createWorker(" + JSON.stringify(html) + ");\n";
await writeFile(join(out, "index.js"), code);
