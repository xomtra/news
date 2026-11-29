import assert from "node:assert/strict";
import { test } from "node:test";
import { DAYS_BACK, query, rollup, utcDay } from "../src/rollup.js";

function db() {
  const rows = [];
  return {
    rows,
    prepare(sql) {
      return { bind: (...args) => ({ sql, args }) };
    },
    async batch(statements) {
      for (const s of statements) rows.push(s.args);
    },
  };
}

test("utcDay counts back in UTC across month ends", () => {
  const now = new Date(Date.UTC(2026, 11, 1, 0, 15));
  assert.equal(utcDay(now, 1), "2026-11-30");
  assert.equal(utcDay(now, 3), "2026-11-28");
});

test("query refuses anything but a date", () => {
  assert.throws(() => query("2026-11-30' OR 1=1 --"));
  assert.match(query("2026-11-30"), /FROM xomtra_news WHERE timestamp >= toDateTime\('2026-11-30 00:00:00'\)/);
});

test("rolls up the previous days into D1 with the sample interval", async () => {
  const calls = [];
  const fetchImpl = async (url, init) => {
    calls.push({ url, init });
    const day = init.body.match(/'(\d{4}-\d{2}-\d{2})/)[1];
    const data =
      day === "2026-11-30"
        ? [
            { version: "0.11.0", edition: "addon", count: 41.6 },
            { version: "other", edition: "compose", count: "3" },
            { version: "bad version'", edition: "addon", count: 1 },
            { version: "0.11.0", edition: "compose", count: 0 },
          ]
        : [];
    return new Response(JSON.stringify({ data }), { status: 200 });
  };
  const d = db();
  await rollup({ CF_ACCOUNT_ID: "acc", WAE_API_TOKEN: "tok", DB: d }, new Date(Date.UTC(2026, 11, 1, 0, 15)), fetchImpl);
  assert.equal(calls.length, DAYS_BACK);
  assert.equal(calls[0].url, "https://api.cloudflare.com/client/v4/accounts/acc/analytics_engine/sql");
  assert.equal(calls[0].init.headers.Authorization, "Bearer tok");
  assert.deepEqual(d.rows, [
    ["2026-11-30", "0.11.0", "addon", 42],
    ["2026-11-30", "other", "compose", 3],
  ]);
});

test("an API error stops the roll-up (the next cron retries)", async () => {
  const fetchImpl = async () => new Response("no", { status: 403 });
  await assert.rejects(
    rollup({ CF_ACCOUNT_ID: "a", WAE_API_TOKEN: "t", DB: db() }, new Date(), fetchImpl),
    /analytics engine 403/,
  );
});

test("not configured refuses", async () => {
  await assert.rejects(rollup({}, new Date(), async () => new Response("{}")), /not configured/);
});
