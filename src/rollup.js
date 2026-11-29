// @ts-check
// Daily roll-up (ADR 075 §8): Analytics Engine keeps data for three months, D1 keeps
// the daily sums for good. The cron at 00:15 UTC sums the last DAYS_BACK complete UTC
// days per day, version and edition in one query and upserts them, so the roll-up
// catches up after up to a month of failed runs (logs are off, nobody would see them).
//
// D1 holds nothing else than daily(day, version, edition, count), and only versions
// and editions the Worker itself can write (releases.txt or "other", the edition enum).
import { EDITIONS, KNOWN } from "./releases.js";

export const DATASET = "xomtra_news";
export const DAYS_BACK = 30;
const BATCH = 100;
const DAY = /^\d{4}-\d{2}-\d{2}$/;

/** The UTC day `offset` days before `now`, as YYYY-MM-DD. */
export function utcDay(now, offset) {
  const day = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate()));
  day.setUTCDate(day.getUTCDate() - offset);
  return day.toISOString().slice(0, 10);
}

/** SQL for the UTC days [from, to). Both come from utcDay, never from a caller's input. */
export function query(from, to) {
  if (!DAY.test(from) || !DAY.test(to)) throw new Error("bad day");
  return (
    `SELECT blob1 AS version, blob2 AS edition, SUM(_sample_interval * double1) AS count, ` +
    `toStartOfInterval(timestamp, INTERVAL '1' DAY) AS day ` +
    `FROM ${DATASET} ` +
    `WHERE timestamp >= toDateTime('${from} 00:00:00') ` +
    `AND timestamp < toDateTime('${to} 00:00:00') ` +
    `GROUP BY day, version, edition FORMAT JSON`
  );
}

/** Rows the Worker could have written, inside the window; anything else is dropped. */
export function accepted(data, days, known = KNOWN) {
  if (!Array.isArray(data)) throw new Error("analytics engine answer has no data list");
  const out = [];
  for (const row of data) {
    const day = String(row?.day ?? "").slice(0, 10);
    const version = String(row?.version);
    const edition = String(row?.edition);
    const count = Math.round(Number(row?.count));
    if (!days.has(day) || !(known.has(version) || version === "other")) continue;
    if (!EDITIONS.has(edition) || !Number.isSafeInteger(count) || count <= 0) continue;
    out.push({ day, version, edition, count });
  }
  return out;
}

export async function rollup(env, now, fetchImpl = fetch) {
  if (!env.CF_ACCOUNT_ID || !env.WAE_API_TOKEN || !env.DB) throw new Error("rollup not configured");
  const from = utcDay(now, DAYS_BACK);
  const to = utcDay(now, 0); // today is not complete yet
  const days = new Set(Array.from({ length: DAYS_BACK }, (_, i) => utcDay(now, i + 1)));
  const response = await fetchImpl(
    `https://api.cloudflare.com/client/v4/accounts/${env.CF_ACCOUNT_ID}/analytics_engine/sql`,
    { method: "POST", headers: { Authorization: `Bearer ${env.WAE_API_TOKEN}` }, body: query(from, to) },
  );
  if (!response.ok) throw new Error(`analytics engine ${response.status}`);
  const rows = accepted((await response.json()).data, days);
  if (!rows.length) return;
  const insert = env.DB.prepare(
    "INSERT INTO daily (day, version, edition, count) VALUES (?1, ?2, ?3, ?4) " +
      "ON CONFLICT (day, version, edition) DO UPDATE SET count = excluded.count",
  );
  for (let i = 0; i < rows.length; i += BATCH) {
    const chunk = rows.slice(i, i + BATCH);
    await env.DB.batch(chunk.map((r) => insert.bind(r.day, r.version, r.edition, r.count)));
  }
}
