# Worker `xomtra-news`

What the Worker does (ADR 075 §7, §8) and how it is set up once. Deployment itself is
described in the section at the end and runs only through GitHub Actions.

## Requests

| Request | Answer |
|---|---|
| `GET`/`HEAD /v1/feed.json` | the signed file, byte for byte, `application/json` |
| `GET`/`HEAD /v1/feed.json.minisig` | its signature, `text/plain` |
| any other path, any query string | 404 |
| other methods | 405 |
| file not published yet | 503 |

Responses carry only the Worker's own headers (`Cache-Control: no-store`, `nosniff`, a
`default-src 'none'` CSP): no `ETag`, `Last-Modified` or cookie, so the client has no
state to send back.

## Counting

A download is counted only when all of these hold: method `GET`, path
`/v1/feed.json`, header `X-Xomtra-Count: 1`, `User-Agent` matching

```
^xomtra/\d+\.\d+\.\d+(-[0-9A-Za-z.]+)? \((addon|compose|compose-light)\)$
```

the file is served with 200 and the IP has made at most 10 such requests in the last
minute (over the limit the file is still served, just not counted). A version missing
from `releases.txt` is counted as `other`. The Worker then writes one data point to
Workers Analytics Engine (dataset `xomtra_news`): blob 1 version, blob 2 edition,
double 1 = `1`. Nothing else: no IP address, ASN, country, colo, other headers or the
`cf` object. CI enforces this with `npm run check` (no `console`, request headers only
the three above one by one, no outgoing `fetch` on the request path, the data point
only from `countable()`).

The cron at 00:15 UTC sums the last 30 complete UTC days per day, version and edition
in one query (`SUM(_sample_interval * double1)`) and upserts them into the D1 table
`daily(day, version, edition, count)`, kept for good. Rows with a version outside
`releases.txt`/`other` or an unknown edition are dropped, so D1 holds only what the
Worker can write. Failed runs are invisible (logs are off) but are caught up for up to
30 days; the weekly signing routine checks `SELECT max(day) FROM daily` (docs/keys.md).
Small cells (count < 5) are merged into `other` before anything is published.

The number is an estimate of daily subscribers, not a measurement: installations with
the channel or the count turned off, or without internet, are missing, and anyone can
send the header. The rate limit (in memory per Cloudflare location, keyed by IP,
nothing stored) and the UA check only make inflating it harder.

## Logs

Workers Logs, traces and Logpush are off in `wrangler.jsonc`, there are no tail
consumers and the code has no `console`. Cloudflare still sees the IP address to
deliver the response, and zone security events (WAF, rate limiting) may show it; the
privacy page says so. Whoever holds a token with Workers Scripts edit could still run
`wrangler tail` (a live stream of requests) or turn logs back on: that token exists
only in the `production` environment, which needs the maintainer's approval.

## One-time setup (maintainer)

1. Cloudflare: create the D1 database `xomtra-news` and note its ID. Enable Analytics
   Engine for the account once (Workers & Pages → Analytics Engine → Enable), or
   `wrangler deploy` fails with code 10089; the dataset itself is created by the first
   data point.
2. Create an API token with **Account Analytics: Read** only and set the Worker secrets
   (after the first deployment, from any directory):
   `npx wrangler secret put CF_ACCOUNT_ID --name xomtra-news` and
   `npx wrangler secret put WAE_API_TOKEN --name xomtra-news`.
   Check with `npx wrangler secret list --name xomtra-news`: both names must be listed.
   Without them the daily roll-up fails silently and `daily` stays empty; data in
   Analytics Engine is not lost and the next run catches up for up to 30 days.
3. The custom domain `news.xomtra.com` is created by the first deployment (`routes`
   with `custom_domain: true`); the zone `xomtra.com` must be in the same account.

## Deployment

`.github/workflows/deploy.yml` deploys after every merge to `main` that changes the
Worker, the signed file or `releases.txt`, and on manual dispatch. It verifies the
signed file again, runs the tests and the privacy check, applies D1 migrations and
runs `wrangler deploy`.

Repository settings (maintainer, once):

- Environment `production`: required reviewer the maintainer, deployment branches
  `main` only, self-review allowed.
- Its secrets `CLOUDFLARE_API_TOKEN` (Workers Scripts, Workers Routes and D1 edit,
  this account and zone only) and `CLOUDFLARE_ACCOUNT_ID`, its variable
  `D1_DATABASE_ID`. Nothing else in the repository has Cloudflare credentials.
  Give the token an expiry date (one year at most) and renew it before then.
- Ruleset `protect-main` on `main`: pull request with 1 approval, Code Owners,
  approval of the most recent push, squash merge only, no force push or deletion, and
  the required status checks `worker` (workflow CI) and `verify` (workflow News), both
  from GitHub Actions. No other checks: the upgrade checks of xomtra do not exist here.
  A pull request reports only the checks of the workflows it contains (#2 none, #11
  no `verify`), so `worker` is required since #11 and `verify` once #4 is on `main`.

The Cloudflare token is the only thing that could bring back logs, run `wrangler tail`
or deploy other Worker code. The required reviewer and "`main` only" on `production`
therefore protect the privacy promise of ADR 075 §8, not only the integrity of the file.
