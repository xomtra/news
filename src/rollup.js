// @ts-check
// Daily roll-up (ADR 075 §8): Analytics Engine keeps data for three months, D1 keeps
// the daily sums for good. The cron at 00:15 UTC sums the previous days per version and
// edition and upserts them, so a missed run is caught up by the next one.
//
// D1 holds nothing else than daily(day, version, edition, count).

export const DATASET = "xomtra_news";
export const DAYS_BACK = 3;
const SAFE = /^[0-9A-Za-z.+-]{1,40}$/;

/** The UTC day `offset` days before `now`, as YYYY-MM-DD. */
export function utcDay(now, offset) {
  const day = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate()));
  day.setUTCDate(day.getUTCDate() - offset);
  return day.toISOString().slice(0, 10);
}

/** SQL for one UTC day. `day` is produced by utcDay, never by a caller's input. */
export function query(day) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) throw new Error("bad day");
  return (
    `SELECT blob1 AS version, blob2 AS edition, SUM(_sample_interval * double1) AS count ` +
    `FROM ${DATASET} ` +
    `WHERE timestamp >= toDateTime('${day} 00:00:00') ` +
    `AND timestamp < toDateTime('${day} 00:00:00') + INTERVAL '1' DAY ` +
    `GROUP BY version, edition FORMAT JSON`
  );
}

async function sums(env, day, fetchImpl) {
  const response = await fetchImpl(
    `https://api.cloudflare.com/client/v4/accounts/${env.CF_ACCOUNT_ID}/analytics_engine/sql`,
    { method: "POST", headers: { Authorization: `Bearer ${env.WAE_API_TOKEN}` }, body: query(day) },
  );
  if (!response.ok) throw new Error(`analytics engine ${response.status}`);
  const { data } = await response.json();
  return (data ?? [])
    .map((row) => ({
      version: String(row.version),
      edition: String(row.edition),
      count: Math.round(Number(row.count)),
    }))
    .filter((r) => SAFE.test(r.version) && SAFE.test(r.edition) && r.count > 0);
}

export async function rollup(env, now, fetchImpl = fetch) {
  if (!env.CF_ACCOUNT_ID || !env.WAE_API_TOKEN || !env.DB) throw new Error("rollup not configured");
  for (let offset = DAYS_BACK; offset >= 1; offset--) {
    const day = utcDay(now, offset);
    const rows = await sums(env, day, fetchImpl);
    if (!rows.length) continue;
    const insert = env.DB.prepare(
      "INSERT INTO daily (day, version, edition, count) VALUES (?1, ?2, ?3, ?4) " +
        "ON CONFLICT (day, version, edition) DO UPDATE SET count = excluded.count",
    );
    await env.DB.batch(rows.map((r) => insert.bind(day, r.version, r.edition, r.count)));
  }
}
