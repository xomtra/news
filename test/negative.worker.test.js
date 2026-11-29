// Negative tests of the Worker, written from ADR 075 §7 and §8 by a different session
// than the author of the code (ADR 104). They try to make the Worker count what it must
// not count, keep or send what it must not keep, and answer what it must not answer.
//
// `xfail` marks a known finding: the test fails today on purpose and turns red once the
// finding is fixed, so the marker is removed in the same pull request as the fix.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { cpSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import worker, { handleFetch } from "../src/index.js";
import { rollup } from "../src/rollup.js";

const UA_OK = "xomtra/0.11.0 (addon)";
const IP = "203.0.113.7";
const SECRET_BITS = [IP, "198.51.100.9", "AS64500", "PRG", "CZ", "session=abc", "Mozilla"];

function env({ published = true, limit = true, assetStatus = 200 } = {}) {
  const points = [];
  const assetRequests = [];
  const limiterCalls = [];
  return {
    points,
    assetRequests,
    limiterCalls,
    NEWS_COUNTS: { writeDataPoint: (p) => points.push(p) },
    RATE_LIMITER: {
      limit: async (arg) => {
        limiterCalls.push(arg);
        return { success: limit };
      },
    },
    ASSETS: {
      fetch: async (r) => {
        assetRequests.push(r);
        if (!published) return new Response("", { status: 404 });
        return new Response(assetStatus === 304 ? null : '{"type":"xomtra-news"}\n', {
          status: assetStatus,
          headers: { ETag: '"e"', "Last-Modified": "Sun, 29 Nov 2026 00:00:00 GMT", "Set-Cookie": "a=b", Vary: "Cookie" },
        });
      },
    },
  };
}

function req(path, headers = {}, method = "GET") {
  return new Request(`https://news.xomtra.com${path}`, { method, headers });
}

/** A request the way Cloudflare delivers it: with a `cf` object full of location data. */
function cfReq(path, headers = {}) {
  const r = req(path, headers);
  Object.defineProperty(r, "cf", {
    value: { country: "CZ", asn: 64500, asOrganization: "AS64500", colo: "PRG", city: "Praha", latitude: "50.08" },
  });
  return r;
}

function xfail(name, fn) {
  test(`${name} [xfail: known finding]`, async () => {
    let failed = false;
    try {
      await fn();
    } catch {
      failed = true;
    }
    assert.ok(failed, "the finding is fixed: remove xfail in the same pull request");
  });
}

const COUNT = { "User-Agent": UA_OK, "X-Xomtra-Count": "1", "CF-Connecting-IP": IP };

// --- §8: other paths are 404, nothing is fetched or counted ---------------------------

test("lookalike paths are 404 and touch neither the assets nor the count", async () => {
  for (const path of [
    "/v1/feed.json/",
    "//v1/feed.json",
    "/V1/feed.json",
    "/v1/FEED.JSON",
    "/v1/feed.json%00",
    "/v1/feed%2Ejson",
    "/v1/feed.json;x",
    "/v1/feed.json.bak",
    "/v1/feed.json.minisig/",
    "/v1/.gitkeep",
    "/.assetsignore",
    "/v2/feed.json",
    "/feed.json",
    "/v1/feed.json?",
    "/v1/feed.json?x",
    "/v1/feed.json?X-Xomtra-Count=1",
  ]) {
    const e = env();
    const res = await handleFetch(req(path, COUNT), e);
    // "?" alone has an empty search and is the same URL; everything else must be 404
    if (path === "/v1/feed.json?") {
      assert.equal(res.status, 200, path);
      continue;
    }
    assert.equal(res.status, 404, path);
    assert.deepEqual(e.points, [], path);
    assert.deepEqual(e.assetRequests, [], path);
  }
});

test("methods other than GET and HEAD are 405 and never counted", async () => {
  for (const method of ["POST", "PUT", "DELETE", "PATCH", "OPTIONS"]) {
    const e = env();
    const res = await handleFetch(req("/v1/feed.json", COUNT, method), e);
    assert.equal(res.status, 405, method);
    assert.deepEqual(e.points, [], method);
    assert.deepEqual(e.assetRequests, [], method);
  }
});

// --- §8: counted only with X-Xomtra-Count: 1 and a valid UA ---------------------------

test("only the exact value 1 of X-Xomtra-Count counts", async () => {
  for (const value of ["01", "1.0", "+1", "yes", "true", "", "1;", "11", "-1"]) {
    const e = env();
    await handleFetch(req("/v1/feed.json", { ...COUNT, "X-Xomtra-Count": value }), e);
    assert.deepEqual(e.points, [], JSON.stringify(value));
  }
  // the header twice: one request must not be able to count twice or count with "1, 1"
  const h = new Headers({ "User-Agent": UA_OK });
  h.append("X-Xomtra-Count", "1");
  h.append("X-Xomtra-Count", "1");
  const e = env();
  await handleFetch(new Request("https://news.xomtra.com/v1/feed.json", { headers: h }), e);
  assert.ok(e.points.length <= 1);
});

test("a UA outside the ADR regex is never counted", async () => {
  for (const ua of [
    "Xomtra/0.11.0 (addon)",
    "xomtra/0.11.0 (ADDON)",
    "xomtra/0.11.0  (addon)",
    // (leading and trailing spaces are trimmed by HTTP itself, so they are not tested)
    "xomtra/v0.11.0 (addon)",
    "xomtra/0.11.0+build.1 (addon)",
    "xomtra/0.11.0- (addon)",
    "xomtra/0.11.0-rc_1 (addon)",
    "xomtra/0.11.0 (compose-lite)",
    "xomtra/0.11.0 (addon,compose)",
    "xomtra/0.11.0 (addon)\tx",
    "xomtra/0.11.0-" + "a".repeat(90) + " (addon)",
    "curl/8.11.0",
    "",
  ]) {
    const e = env();
    await handleFetch(req("/v1/feed.json", { ...COUNT, "User-Agent": ua }), e);
    assert.deepEqual(e.points, [], JSON.stringify(ua));
  }
});

test("a pre-release tag cannot carry data into the count: it becomes other", async () => {
  for (const ua of [
    `xomtra/0.11.0-${IP} (addon)`,
    "xomtra/0.11.0-c0ffee.deadbeef.1234 (compose)",
    "xomtra/0.11.0-rc.1 (addon)", // looks like a release, but is not in releases.txt
    "xomtra/00.11.0 (addon)",
    "xomtra/999999999.0.0 (addon)",
  ]) {
    const e = env();
    await handleFetch(req("/v1/feed.json", { ...COUNT, "User-Agent": ua }), e);
    assert.equal(e.points.length, 1, ua);
    assert.equal(e.points[0].blobs[0], "other", ua);
  }
});

test("over the rate limit nothing is counted", async () => {
  const e = env({ limit: false });
  await handleFetch(req("/v1/feed.json", COUNT), e);
  assert.deepEqual(e.points, []);
});

xfail("over the rate limit the file is still served with 200 (MD 2026-11-29)", async () => {
  // MD decided 2026-11-29: the limit guards the count only (ADR 075 §8), it must not
  // block the download (T7). Today the Worker answers 429.
  for (const path of ["/v1/feed.json", "/v1/feed.json.minisig"]) {
    const res = await handleFetch(req(path, COUNT), env({ limit: false }));
    assert.equal(res.status, 200, path);
  }
});

test("not counted when the answer is not 200", async () => {
  for (const opts of [{ published: false }, { assetStatus: 304 }, { assetStatus: 206 }]) {
    const e = env(opts);
    const res = await handleFetch(req("/v1/feed.json", { ...COUNT, Range: "bytes=0-1", "If-None-Match": '"e"' }), e);
    assert.notEqual(res.status, 200, JSON.stringify(opts));
    assert.deepEqual(e.points, [], JSON.stringify(opts));
  }
});

test("HEAD with the mark is never counted, even many times", async () => {
  const e = env();
  for (let i = 0; i < 5; i++) await handleFetch(req("/v1/feed.json", COUNT, "HEAD"), e);
  assert.deepEqual(e.points, []);
});

// --- §8: the data point is version and edition and 1, nothing else ----------------------

test("the data point holds no IP, cf data, header or URL, whatever the request carries", async () => {
  const e = env();
  const res = await handleFetch(
    cfReq("/v1/feed.json", {
      ...COUNT,
      "X-Forwarded-For": "198.51.100.9",
      "X-Real-IP": "198.51.100.9",
      "True-Client-IP": "198.51.100.9",
      Cookie: "session=abc",
      Referer: "https://example.com/Mozilla",
      "Accept-Language": "cs-CZ",
      "CF-IPCountry": "CZ",
    }),
    e,
  );
  assert.equal(res.status, 200);
  assert.equal(e.points.length, 1);
  const [point] = e.points;
  assert.deepEqual(Object.keys(point).sort(), ["blobs", "doubles"]);
  assert.deepEqual(point, { blobs: ["0.11.0", "addon"], doubles: [1] });
  const text = JSON.stringify(e.points);
  for (const bit of [...SECRET_BITS, "news.xomtra.com", "feed.json"]) assert.ok(!text.includes(bit), bit);
});

test("the rate limiter gets only the connecting IP as its key, never other headers", async () => {
  const e = env();
  await handleFetch(req("/v1/feed.json", { ...COUNT, "X-Forwarded-For": "198.51.100.9" }), e);
  assert.deepEqual(e.limiterCalls, [{ key: IP }]);
  // without CF-Connecting-IP it must not fall back to a header the client controls
  const f = env();
  await handleFetch(req("/v1/feed.json", { "User-Agent": UA_OK, "X-Forwarded-For": "198.51.100.9" }), f);
  for (const call of f.limiterCalls) assert.notEqual(call.key, "198.51.100.9");
});

test("no answer echoes the request or hands the client any state", async () => {
  const cases = [
    ["/v1/feed.json", "GET", {}],
    ["/v1/feed.json.minisig", "GET", {}],
    ["/v1/feed.json", "HEAD", {}],
    ["/nope", "GET", {}],
    ["/v1/feed.json", "POST", {}],
    ["/v1/feed.json", "GET", { limit: false }],
    ["/v1/feed.json", "GET", { published: false }],
  ];
  for (const [path, method, opts] of cases) {
    const res = await handleFetch(req(path, { ...COUNT, Cookie: "session=abc", Origin: "https://evil.example" }, method), env(opts));
    const where = `${method} ${path} ${JSON.stringify(opts)}`;
    for (const h of ["Set-Cookie", "ETag", "Last-Modified", "Vary", "Access-Control-Allow-Origin", "Location"]) {
      assert.equal(res.headers.get(h), null, `${where}: ${h}`);
    }
    const all = JSON.stringify([...res.headers]) + (method === "HEAD" ? "" : await res.text());
    for (const bit of SECRET_BITS) assert.ok(!all.includes(bit), `${where}: ${bit}`);
    assert.equal(res.headers.get("Cache-Control"), "no-store", where);
  }
});

test("the asset fetch never carries client headers (no ranges, no conditions, no cookies)", async () => {
  const e = env();
  const res = await handleFetch(
    req("/v1/feed.json", { ...COUNT, Range: "bytes=0-3", "If-Modified-Since": "Sun, 29 Nov 2026 00:00:00 GMT", Cookie: "session=abc" }),
    e,
  );
  assert.equal(res.status, 200);
  assert.equal(e.assetRequests.length, 1);
  assert.deepEqual([...e.assetRequests[0].headers], []);
  assert.equal(new URL(e.assetRequests[0].url).search, "");
});

// --- §8: cron to D1 without identifiers -----------------------------------------------

function db() {
  const statements = [];
  return {
    statements,
    prepare(sql) {
      return { bind: (...args) => ({ sql, args }) };
    },
    async batch(list) {
      statements.push(...list);
    },
    exec() {
      throw new Error("rollup must not run free SQL");
    },
  };
}

test("roll-up writes only daily(day, version, edition, count), whatever the API returns", async () => {
  const day = "2026-12-01 00:00:00";
  const hostile = [
    { version: "0.11.0", edition: "addon", count: 7, ip: IP, country: "CZ" },
    { version: "0.11.0'); DROP TABLE daily; --", edition: "addon", count: 1 },
    { version: IP, edition: "addon", count: 1 },
    { version: "0.11.0", edition: "a".repeat(41), count: 1 },
    { version: "0.11.0", edition: "addon\n", count: 1 },
    { version: "0.11.0", edition: "compose", count: -5 },
    { version: "0.11.0", edition: "compose", count: "NaN" },
    { version: "0.11.0", edition: "compose", count: null },
  ].map((row) => ({ day, ...row }));
  const calls = [];
  const fetchImpl = async (url, init) => {
    calls.push({ url, init });
    return new Response(JSON.stringify({ data: hostile, meta: [{ name: "ip" }] }), { status: 200 });
  };
  const d = db();
  await rollup({ CF_ACCOUNT_ID: "acc", WAE_API_TOKEN: "tok", DB: d }, new Date(Date.UTC(2026, 11, 2, 0, 15)), fetchImpl);
  assert.deepEqual(
    d.statements.map((s) => s.args),
    [["2026-12-01", "0.11.0", "addon", 7]],
  );
  for (const s of d.statements) {
    assert.match(s.sql, /^INSERT INTO daily \(day, version, edition, count\) VALUES \(\?1, \?2, \?3, \?4\) /);
    assert.equal(s.args.length, 4);
    assert.match(s.args[0], /^\d{4}-\d{2}-\d{2}$/);
    assert.ok(Number.isInteger(s.args[3]) && s.args[3] > 0, JSON.stringify(s.args));
    for (const a of s.args) assert.ok(!String(a).includes("DROP") && !String(a).includes("\n"));
  }
  // only the analytics SQL endpoint, the token only in the header, never in the body
  for (const { url, init } of calls) {
    assert.equal(new URL(url).host, "api.cloudflare.com");
    assert.match(new URL(url).pathname, /^\/client\/v4\/accounts\/acc\/analytics_engine\/sql$/);
    assert.ok(!String(init.body).includes("tok"));
    assert.match(String(init.body), /^SELECT blob1 AS version, blob2 AS edition, SUM\(_sample_interval \* double1\)/);
  }
});

test("roll-up keeps only versions and editions the Worker can write (releases.txt or other)", async () => {
  // fixed in #3 (review): an IP-shaped "version", an unknown edition or a day outside
  // the window from the API never reach D1
  const day = "2026-12-01";
  const fetchImpl = async () =>
    new Response(
      JSON.stringify({
        data: [
          { day, version: IP, edition: "addon", count: 1 },
          { day, version: "0.11.0", edition: "desktop", count: 1 },
          { day: "2027-01-01", version: "0.11.0", edition: "addon", count: 1 },
          { day: "1999-01-01", version: "0.11.0", edition: "addon", count: 1 },
        ],
      }),
      { status: 200 },
    );
  const d = db();
  await rollup({ CF_ACCOUNT_ID: "a", WAE_API_TOKEN: "t", DB: d }, new Date(Date.UTC(2026, 11, 2, 0, 15)), fetchImpl);
  assert.deepEqual(d.statements, []);
});

test("roll-up refuses a malformed API answer instead of writing anything", async () => {
  for (const body of ['{"data": {"version": "0.11.0"}}', "not json", '{"data": "x"}']) {
    const d = db();
    const fetchImpl = async () => new Response(body, { status: 200 });
    await assert.rejects(rollup({ CF_ACCOUNT_ID: "a", WAE_API_TOKEN: "t", DB: d }, new Date(), fetchImpl), body);
    assert.deepEqual(d.statements, [], body);
  }
});

test("scheduled() uses only the cron time, never anything else", async () => {
  const seen = [];
  const e = {
    CF_ACCOUNT_ID: "a",
    WAE_API_TOKEN: "t",
    DB: db(),
  };
  const original = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    seen.push(...[...String(init.body).matchAll(/'(\d{4}-\d{2}-\d{2}) 00:00:00'/g)].map((m) => m[1]));
    return new Response('{"data": []}', { status: 200 });
  };
  try {
    const waits = [];
    await worker.scheduled({ scheduledTime: Date.UTC(2026, 0, 1, 0, 15) }, e, { waitUntil: (p) => waits.push(p) });
    await Promise.all(waits);
  } finally {
    globalThis.fetch = original;
  }
  // one query for the 30 complete UTC days before the cron day, today excluded
  assert.deepEqual(seen, ["2025-12-02", "2026-01-01"]);
});

// --- logs and config ------------------------------------------------------------------

test("wrangler.jsonc keeps logs, tails, previews and extra bindings off", () => {
  const w = JSON.parse(readFileSync("wrangler.jsonc", "utf8").replace(/^\s*\/\/.*$/gm, ""));
  assert.equal(w.observability?.enabled, false);
  assert.equal(w.observability?.logs?.enabled, false);
  assert.equal(w.observability?.logs?.invocation_logs, false);
  assert.equal(w.logpush, false);
  assert.equal(w.workers_dev, false);
  assert.equal(w.preview_urls, false);
  for (const key of ["tail_consumers", "kv_namespaces", "r2_buckets", "queues", "durable_objects", "services", "vars", "send_email"]) {
    assert.equal(w[key], undefined, key);
  }
  assert.deepEqual(w.analytics_engine_datasets, [{ binding: "NEWS_COUNTS", dataset: "xomtra_news" }]);
  assert.deepEqual(w.routes, [{ pattern: "news.xomtra.com", custom_domain: true }]);
  // the rate limit the ADR asked for (10 per 10 min) cannot be set; 60 s is the documented deviation
  assert.deepEqual(w.ratelimits?.[0]?.simple, { limit: 10, period: 60 });
});

test("D1 schema holds only daily(day, version, edition, count)", () => {
  const sql = readFileSync("migrations/0001_daily.sql", "utf8").replace(/--.*$/gm, "");
  assert.equal((sql.match(/CREATE\s+TABLE/gi) ?? []).length, 1);
  const cols = sql.match(/CREATE TABLE daily \(([\s\S]*)\)/)[1];
  const names = cols
    .split("\n")
    .map((l) => l.trim().split(/\s+/)[0])
    .filter((n) => n && n !== "PRIMARY" && n !== ")");
  assert.deepEqual(names, ["day", "version", "edition", "count"]);
});

// --- the static privacy check really catches what it promises --------------------------

function runCheck(mutate) {
  const dir = mkdtempSync(join(tmpdir(), "xomtra-news-check-"));
  cpSync("src", join(dir, "src"), { recursive: true });
  cpSync("wrangler.jsonc", join(dir, "wrangler.jsonc"));
  mutate(dir);
  try {
    execFileSync(process.execPath, [join(process.cwd(), "scripts/check-worker.js")], { cwd: dir, stdio: "pipe" });
    return true;
  } catch {
    return false;
  }
}

function patchIndex(find, replace) {
  return (dir) => {
    const p = join(dir, "src/index.js");
    const text = readFileSync(p, "utf8");
    assert.ok(text.includes(find), find);
    writeFileSync(p, text.replace(find, replace));
  };
}

const ANCHOR = "  if (url.pathname === FEED) {";

test("privacy check passes on the code as it is", () => {
  assert.equal(runCheck(() => {}), true);
});

test("privacy check refuses logging, the cf object, a second IP use, a second data point", () => {
  for (const [name, mutate] of [
    ["console.log", patchIndex(ANCHOR, `  console.log(request.url);\n${ANCHOR}`)],
    ["request.cf", patchIndex(ANCHOR, `  const c = request.cf;\n${ANCHOR}`)],
    ['request["cf"]', patchIndex(ANCHOR, `  const c = request["cf"];\n${ANCHOR}`)],
    ["X-Forwarded-For", patchIndex(ANCHOR, `  const f = request.headers.get("x-forwarded-for");\n${ANCHOR}`)],
    ["second IP use", patchIndex(ANCHOR, `  const i = request.headers.get("CF-Connecting-IP");\n${ANCHOR}`)],
    ["extra data point", patchIndex(ANCHOR, `  env.NEWS_COUNTS.writeDataPoint({ blobs: ["x"] });\n${ANCHOR}`)],
    ["logs on", (dir) => {
      const p = join(dir, "wrangler.jsonc");
      writeFileSync(p, readFileSync(p, "utf8").replace('"observability": { "enabled": false', '"observability": { "enabled": true'));
    }],
    ["tail consumer", (dir) => {
      const p = join(dir, "wrangler.jsonc");
      writeFileSync(p, readFileSync(p, "utf8").replace('"logpush": false,', '"logpush": false, "tail_consumers": [{ "service": "t" }],'));
    }],
  ]) {
    assert.equal(runCheck(mutate), false, name);
  }
});

test("privacy check refuses console with bracket notation (fixed in #3)", () => {
  assert.equal(runCheck(patchIndex(ANCHOR, `  console["log"](request.url);\n${ANCHOR}`)), false);
});

test("privacy check refuses copying all request headers into anything (fixed in #3)", () => {
  assert.equal(runCheck(patchIndex(ANCHOR, `  const all = Object.fromEntries(request.headers);\n${ANCHOR}`)), false);
});

test("privacy check refuses an outgoing fetch from the request path (fixed in #3)", () => {
  assert.equal(runCheck(patchIndex(ANCHOR, `  await fetch("https://example.com/" + request.url);\n${ANCHOR}`)), false);
});

test("privacy check refuses a data point built from anything but countable() (fixed in #3)", () => {
  // the one allowed call stays, but another header sneaks in through point.version
  assert.equal(
    runCheck(patchIndex("const point = countable(request);", 'const point = { ...countable(request), version: request.headers.get("accept-language") };')),
    false,
  );
});
