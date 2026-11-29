import assert from "node:assert/strict";
import { test } from "node:test";
import worker, { countable, handleFetch, releases, UA } from "../src/index.js";

const FEED_BYTES = new TextEncoder().encode('{"type":"xomtra-news"}\n');
const SIG_BYTES = new TextEncoder().encode("untrusted comment: x\nRWQ\n");

function env({ published = true, limit = true } = {}) {
  const points = [];
  const assetRequests = [];
  return {
    points,
    assetRequests,
    NEWS_COUNTS: { writeDataPoint: (p) => points.push(p) },
    RATE_LIMITER: { limit: async () => ({ success: limit }) },
    ASSETS: {
      fetch: async (req) => {
        assetRequests.push(req);
        const path = new URL(req.url).pathname;
        const body = path === "/v1/feed.json" ? FEED_BYTES : SIG_BYTES;
        return published
          ? new Response(body, { headers: { ETag: '"abc"', "Last-Modified": "x", "Set-Cookie": "a=b" } })
          : new Response("", { status: 404 });
      },
    },
  };
}

const UA_OK = "xomtra/0.11.0 (addon)";
function req(path = "/v1/feed.json", headers = {}, method = "GET") {
  return new Request(`https://news.xomtra.com${path}`, { method, headers });
}

test("serves the feed byte for byte with only our headers", async () => {
  const e = env();
  const res = await handleFetch(req("/v1/feed.json", { "User-Agent": UA_OK, "If-None-Match": '"abc"' }), e);
  assert.equal(res.status, 200);
  assert.deepEqual(new Uint8Array(await res.arrayBuffer()), FEED_BYTES);
  assert.equal(res.headers.get("Content-Type"), "application/json; charset=utf-8");
  for (const h of ["ETag", "Last-Modified", "Set-Cookie"]) assert.equal(res.headers.get(h), null, h);
  assert.equal(res.headers.get("Cache-Control"), "no-store");
  // the asset fetch carries none of the client's headers
  assert.equal([...e.assetRequests[0].headers].length, 0);
});

test("serves the signature", async () => {
  const res = await handleFetch(req("/v1/feed.json.minisig"), env());
  assert.equal(res.status, 200);
  assert.equal(res.headers.get("Content-Type"), "text/plain; charset=utf-8");
});

test("counts exactly one point with version and edition only", async () => {
  const e = env();
  const res = await handleFetch(
    req("/v1/feed.json", { "User-Agent": UA_OK, "X-Xomtra-Count": "1", "CF-Connecting-IP": "203.0.113.7" }),
    e,
  );
  assert.equal(res.status, 200);
  assert.deepEqual(e.points, [{ blobs: ["0.11.0", "addon"], doubles: [1] }]);
});

test("unknown version is counted as other", async () => {
  const e = env();
  await handleFetch(req("/v1/feed.json", { "User-Agent": "xomtra/9.9.9 (compose)", "X-Xomtra-Count": "1" }), e);
  assert.deepEqual(e.points, [{ blobs: ["other", "compose"], doubles: [1] }]);
});

test("does not count without the mark, with a bad UA, on HEAD, on the signature", async () => {
  const cases = [
    req("/v1/feed.json", { "User-Agent": UA_OK }),
    req("/v1/feed.json", { "User-Agent": UA_OK, "X-Xomtra-Count": "true" }),
    req("/v1/feed.json", { "User-Agent": UA_OK, "X-Xomtra-Count": "2" }),
    req("/v1/feed.json", { "User-Agent": "curl/8.0", "X-Xomtra-Count": "1" }),
    req("/v1/feed.json", { "User-Agent": "xomtra/0.11.0 (addon) extra", "X-Xomtra-Count": "1" }),
    req("/v1/feed.json", { "User-Agent": "xomtra/0.11 (addon)", "X-Xomtra-Count": "1" }),
    req("/v1/feed.json", { "User-Agent": "xomtra/0.11.0 (other)", "X-Xomtra-Count": "1" }),
    req("/v1/feed.json", { "User-Agent": UA_OK, "X-Xomtra-Count": "1" }, "HEAD"),
    req("/v1/feed.json.minisig", { "User-Agent": UA_OK, "X-Xomtra-Count": "1" }),
  ];
  for (const r of cases) {
    const e = env();
    await handleFetch(r, e);
    assert.deepEqual(e.points, [], `${r.method} ${r.url} ${r.headers.get("User-Agent")}`);
  }
});

test("does not count when the file is not published", async () => {
  const e = env({ published: false });
  const res = await handleFetch(req("/v1/feed.json", { "User-Agent": UA_OK, "X-Xomtra-Count": "1" }), e);
  assert.equal(res.status, 503);
  assert.deepEqual(e.points, []);
});

test("over the rate limit the file is served with 200 but not counted", async () => {
  const e = env({ limit: false });
  const res = await handleFetch(
    req("/v1/feed.json", { "User-Agent": UA_OK, "X-Xomtra-Count": "1", "CF-Connecting-IP": "203.0.113.7" }),
    e,
  );
  assert.equal(res.status, 200);
  assert.ok((await res.arrayBuffer()).byteLength > 0);
  assert.deepEqual(e.points, []);
});

test("the limiter sees only requests that would be counted", async () => {
  const keys = [];
  const e = env();
  e.RATE_LIMITER = { limit: async ({ key }) => (keys.push(key), { success: true }) };
  const ip = { "CF-Connecting-IP": "203.0.113.7" };
  await handleFetch(req("/v1/feed.json", { "User-Agent": UA_OK, ...ip }), e);
  await handleFetch(req("/v1/feed.json.minisig", { "User-Agent": UA_OK, "X-Xomtra-Count": "1", ...ip }), e);
  assert.deepEqual(keys, []);
  await handleFetch(req("/v1/feed.json", { "User-Agent": UA_OK, "X-Xomtra-Count": "1", ...ip }), e);
  assert.deepEqual(keys, ["203.0.113.7"]);
  assert.equal(e.points.length, 1);
});

test("other paths, query strings and methods are refused", async () => {
  for (const [path, method, status] of [
    ["/", "GET", 404],
    ["/v1/", "GET", 404],
    ["/v1/feed.json?id=1", "GET", 404],
    ["/v1/../v1/feed.json.bak", "GET", 404],
    ["/v1/feed.json", "POST", 405],
    ["/v1/feed.json", "PUT", 405],
  ]) {
    const e = env();
    const res = await handleFetch(req(path, { "X-Xomtra-Count": "1", "User-Agent": UA_OK }, method), e);
    assert.equal(res.status, status, `${method} ${path}`);
    assert.deepEqual(e.points, []);
  }
});

test("a failing analytics binding does not break the download", async () => {
  const e = env();
  e.NEWS_COUNTS.writeDataPoint = () => {
    throw new Error("down");
  };
  const res = await handleFetch(req("/v1/feed.json", { "User-Agent": UA_OK, "X-Xomtra-Count": "1" }), e);
  assert.equal(res.status, 200);
});

test("UA regex is the one of ADR 075 §8", () => {
  assert.equal(
    UA.source,
    String.raw`^xomtra\/(\d+\.\d+\.\d+(?:-[0-9A-Za-z.]+)?) \((addon|compose|compose-light)\)$`,
  );
  assert.ok(countable(req("/v1/feed.json", { "User-Agent": "xomtra/0.12.0-rc.1 (compose-light)", "X-Xomtra-Count": "1" })));
  assert.equal(countable(req("/v1/feed.json", { "User-Agent": "x".repeat(200), "X-Xomtra-Count": "1" })), null);
});

test("releases.txt ignores comments and blank lines", () => {
  assert.deepEqual([...releases("# c\n0.1.0\n\n0.2.0 # note\n")], ["0.1.0", "0.2.0"]);
});

test("scheduled hands the roll-up to waitUntil", async () => {
  const waited = [];
  await worker.scheduled({ scheduledTime: Date.UTC(2026, 11, 2, 0, 15) }, {}, { waitUntil: (p) => waited.push(p.catch(() => "refused")) });
  assert.equal(await waited[0], "refused"); // not configured: refuses instead of guessing
});
