# xomtra news

The news channel of [xomtra](https://github.com/xomtra/xomtra): one signed file that
every installation downloads once a day, and the Cloudflare Worker `xomtra-news` that
serves it at `https://news.xomtra.com/v1/feed.json` (design: ADR 075).

- **Signed offline.** The maintainer builds and signs `feed.json` with
  [minisign](https://jedisct1.github.io/minisign/) on their own computer. The public
  keys are pinned in the xomtra image, so neither this repository, GitHub, CI nor
  Cloudflare can forge a file. CI only verifies.
- **Text only.** News are Markdown without HTML or images. xomtra shows them to the
  admin as escaped plain text and never passes them to the model or to MCP.
- **Counted without an ID.** An installation marks one download a day with
  `X-Xomtra-Count: 1`, at a new random time each day, and sends only its version and
  edition in `User-Agent`. The Worker adds one data point (version, edition) to
  Workers Analytics Engine and once a day sums the previous day into D1
  (`daily(day, version, edition, count)`). No IP address, cookie, header or log is kept.
- **Opt-out** in xomtra: `XOMTRA_NEWS=false` turns the channel off,
  `XOMTRA_NEWS_COUNT=false` only the count.

## Layout

| Path | What |
|---|---|
| `news/<id>/<lang>.md` | Sources: one folder per news item, one file per language (`en` required) |
| `releases.txt` | Released versions of xomtra: counting buckets and `latest` in the file |
| `public/v1/feed.json`, `feed.json.minisig` | The signed file and its signature (committed by the maintainer) |
| `keys/` | Pinned public keys `k1.pub`, `k2.pub` |
| `src/` | The Worker |
| `migrations/` | D1 schema |
| `scripts/` | `news-build`, `news-verify` (CI and local), `news-sign` (maintainer only) |
| `docs/` | Runbooks: [keys](docs/keys.md), [Worker and deployment](docs/worker.md) |

## License

Apache License 2.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE). Contributions need
the xomtra CLA. Security reports: [SECURITY.md](SECURITY.md).
