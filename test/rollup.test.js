import assert from "node:assert/strict";
import { test } from "node:test";
import { DAYS_BACK, accepted, query, rollup, utcDay } from "../src/rollup.js";

function db() {
  const rows = [];
  return {
    rows,
    batches: 0,
    prepare(sql) {
      return { bind: (...args) => ({ sql, args }) };
    },
    async batch(statements) {
      this.batches++;
      for (const s of statements) rows.push(s.args);
    },
  };
}

const NOW = new Date(Date.UTC(2026, 11, 1, 0, 15));

test("utcDay counts back in UTC across month ends", () => {
  assert.equal(utcDay(NOW, 1), "2026-11-30");
  assert.equal(utcDay(NOW, 3), "2026-11-28");
});

test("query refuses anything but dates and groups by day", () => {
  assert.throws(() => query("2026-11-30' OR 1=1 --", "2026-12-01"));
  assert.throws(() => query("2026-11-01", "x"));
  const sql = query("2026-11-01", "2026-12-01");
  assert.match(sql, /^SELECT blob1 AS version, blob2 AS edition, SUM\(_sample_interval \* double1\) AS count, /);
  assert.match(sql, /FROM xomtra_news WHERE timestamp >= toDateTime\('2026-11-01 00:00:00'\) AND timestamp < toDateTime\('2026-12-01 00:00:00'\)/);
  assert.match(sql, /GROUP BY day, version, edition FORMAT JSON$/);
});

test("one query covers the last 30 complete days, without today", async () => {
  const calls = [];
  const fetchImpl = async (url, init) => {
    calls.push({ url, init });
    return new Response(JSON.stringify({ data: [] }), { status: 200 });
  };
  await rollup({ CF_ACCOUNT_ID: "acc", WAE_API_TOKEN: "tok", DB: db() }, NOW, fetchImpl);
  assert.equal(calls.length, 1);
  assert.equal(DAYS_BACK, 30);
  assert.match(calls[0].init.body, /toDateTime\('2026-11-01 00:00:00'\) AND timestamp < toDateTime\('2026-12-01 00:00:00'\)/);
  assert.equal(calls[0].url, "https://api.cloudflare.com/client/v4/accounts/acc/analytics_engine/sql");
  assert.equal(calls[0].init.headers.Authorization, "Bearer tok");
});

test("keeps only rows the Worker could write, rounded, inside the window", async () => {
  const data = [
    { day: "2026-11-30 00:00:00", version: "0.11.0", edition: "addon", count: 41.6 },
    { day: "2026-11-04 00:00:00", version: "other", edition: "compose", count: "3" },
    { day: "2026-11-30 00:00:00", version: "203.0.113.7", edition: "addon", count: 1 },
    { day: "2026-11-30 00:00:00", version: "0.11.0", edition: "desktop", count: 1 },
    { day: "2026-11-30 00:00:00", version: "0.11.0", edition: "compose", count: 0 },
    { day: "2026-12-01 00:00:00", version: "0.11.0", edition: "addon", count: 5 },
    { day: "2026-10-01 00:00:00", version: "0.11.0", edition: "addon", count: 5 },
    { version: "0.11.0", edition: "addon", count: 5 },
  ];
  const fetchImpl = async () => new Response(JSON.stringify({ data }), { status: 200 });
  const d = db();
  await rollup({ CF_ACCOUNT_ID: "acc", WAE_API_TOKEN: "tok", DB: d }, NOW, fetchImpl);
  assert.deepEqual(d.rows, [
    ["2026-11-30", "0.11.0", "addon", 42],
    ["2026-11-04", "other", "compose", 3],
  ]);
});

test("large answers go to D1 in batches", async () => {
  const known = new Set(Array.from({ length: 30 }, (_, i) => `0.${i}.0`));
  const days = new Set(Array.from({ length: 30 }, (_, i) => utcDay(NOW, i + 1)));
  const data = [...days].flatMap((day) => [...known].map((version) => ({ day, version, edition: "addon", count: 1 })));
  assert.equal(accepted(data, days, known).length, 900);
});

test("an API error stops the roll-up (the next cron retries)", async () => {
  const fetchImpl = async () => new Response("no", { status: 403 });
  await assert.rejects(rollup({ CF_ACCOUNT_ID: "a", WAE_API_TOKEN: "t", DB: db() }, NOW, fetchImpl), /analytics engine 403/);
});

test("a malformed answer writes nothing", async () => {
  const fetchImpl = async () => new Response('{"data": {"version": "0.11.0"}}', { status: 200 });
  const d = db();
  await assert.rejects(rollup({ CF_ACCOUNT_ID: "a", WAE_API_TOKEN: "t", DB: d }, NOW, fetchImpl), /no data list/);
  assert.deepEqual(d.rows, []);
});

test("not configured refuses", async () => {
  await assert.rejects(rollup({}, NOW, async () => new Response("{}")), /not configured/);
});
