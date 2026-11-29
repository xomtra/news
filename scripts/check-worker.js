// Static privacy check of the Worker (SECURITY.md), run in CI next to the tests.
// Crude on purpose: it fails on anything that looks like logging or reading request
// data the design rules out, and a reviewer decides about the rare false alarm.
import { readFileSync, readdirSync } from "node:fs";

const errors = [];
for (const name of readdirSync("src")) {
  const text = readFileSync(`src/${name}`, "utf8");
  const code = text.replace(/\/\/.*$/gm, "");
  if (/\bconsole\b/.test(code)) errors.push(`${name}: console is not allowed`);
  if (/\[\s*["'`](headers|fetch|cf|console)["'`]\s*\]/.test(code)) {
    errors.push(`${name}: no bracket access to headers, fetch, cf or console`);
  }
  if (/\.cf\b|\["cf"\]/.test(code)) errors.push(`${name}: the cf object is not allowed`);
  const ip = code.match(/CF-Connecting-IP|X-Forwarded-For|X-Real-IP/gi) ?? [];
  if (name !== "index.js" ? ip.length : ip.length > 1) {
    errors.push(`${name}: the client IP may only key the rate limiter`);
  }
  const points = code.match(/writeDataPoint\s*\(/g) ?? [];
  if (name !== "index.js" ? points.length : points.length !== 1) {
    errors.push(`${name}: exactly one writeDataPoint call, in index.js`);
  }
}
const index = readFileSync("src/index.js", "utf8").replace(/\/\/.*$/gm, "");
// Request headers only one by one, and only the three the design needs.
const ALLOWED_HEADERS = /^\.get\("(X-Xomtra-Count|User-Agent|CF-Connecting-IP)"\)/;
for (const m of index.matchAll(/request\.headers/g)) {
  if (!ALLOWED_HEADERS.test(index.slice(m.index + m[0].length))) {
    errors.push("index.js: request.headers only as .get() of X-Xomtra-Count, User-Agent or CF-Connecting-IP");
  }
}
// No outgoing requests on the request path: only the assets binding.
for (const m of index.matchAll(/\bfetch\s*\(/g)) {
  if (!index.slice(0, m.index).endsWith("env.ASSETS.")) errors.push("index.js: fetch() only as env.ASSETS.fetch()");
}
if ((index.match(/\bpoint\s*=/g) ?? []).length !== 1 || !index.includes("const point = countable(request);")) {
  errors.push("index.js: the data point comes only from `const point = countable(request);`");
}
if (!index.includes("writeDataPoint({ blobs: [point.version, point.edition], doubles: [1] })")) {
  errors.push("index.js: the data point must be blobs [version, edition] and doubles [1]");
}
const config = readFileSync("wrangler.jsonc", "utf8").replace(/^\s*\/\/.*$/gm, "");
const wrangler = JSON.parse(config);
if (wrangler.observability?.enabled !== false || wrangler.observability?.logs?.enabled !== false) {
  errors.push("wrangler.jsonc: observability and logs must be off");
}
if (wrangler.logpush !== false) errors.push("wrangler.jsonc: logpush must be false");
if (wrangler.workers_dev !== false || wrangler.preview_urls !== false) {
  errors.push("wrangler.jsonc: workers.dev and preview URLs must be off");
}
if (wrangler.tail_consumers?.length) errors.push("wrangler.jsonc: no tail consumers");
if (errors.length) {
  for (const e of errors) process.stderr.write(`::error::${e}\n`);
  process.exit(1);
}
process.stdout.write("Worker privacy check passed\n");
