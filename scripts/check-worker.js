// Static privacy check of the Worker (SECURITY.md), run in CI next to the tests.
// Crude on purpose: it fails on anything that looks like logging or reading request
// data the design rules out, and a reviewer decides about the rare false alarm.
import { readFileSync, readdirSync } from "node:fs";

const errors = [];
for (const name of readdirSync("src")) {
  const text = readFileSync(`src/${name}`, "utf8");
  const code = text.replace(/\/\/.*$/gm, "");
  if (/\bconsole\s*\./.test(code)) errors.push(`${name}: console.* is not allowed`);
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
const index = readFileSync("src/index.js", "utf8");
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
