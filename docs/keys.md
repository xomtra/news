# Signing keys: runbook

The news file is signed offline by the maintainer with minisign (Ed25519, ADR 075 §3,
§4). CI, GitHub and Cloudflare never hold a private key, so none of them can forge a
file. This runbook belongs to the continuity runbook (ADR 103 point 8).

| Key | Use | Where the private key lives |
|---|---|---|
| `k1` | signs every file | the maintainer's computer, `~/.minisign/xomtra-news-k1.key`, encrypted with a password kept in the Keychain; outside the repository and outside synced folders |
| `k2` | backup: rotation and revoking `k1` only | offline: encrypted on a USB stick in a safe, the password on paper; never used otherwise |

## 1. Create the keys (once)

```sh
brew install minisign
mkdir -p ~/.minisign && chmod 700 ~/.minisign
minisign -G -p k1.pub -s ~/.minisign/xomtra-news-k1.key -c "xomtra news k1"
minisign -G -p k2.pub -s /Volumes/<usb>/xomtra-news-k2.key -c "xomtra news k2"
security add-generic-password -a "$USER" -s xomtra-news-k1 -w   # asks for the k1 password
```

Then copy `k2`'s key file a second time to another offline medium. The private files
never go into a repository, a cloud folder or a chat.

## 2. Pin the public keys

The second line of `k1.pub` and `k2.pub` goes into two places, in this order:

1. xomtra: `PINNED_KEYS` in `packages/hacore/src/hacore/news/keys.py` (a release of
   xomtra is what makes the key trusted).
2. This repository: `keys/k1.pub`, `keys/k2.pub` (the whole files).

CI compares both and refuses a mismatch.

## 3. Sign (at least once a week)

A file is valid for 14 days; without a new one the admin shows "news are not
current". Sign weekly even when nothing changed (only `seq` grows). The daily CI run
fails 4 days before expiry as a reminder.

The repository is public, so a news commit carries only the project identity, never
a personal name or the host name of the signing machine. Set it once in this clone;
`news-sign` refuses to sign with any other identity:

```sh
git config user.name "xomtra"
git config user.email "dev@xomtra.com"
```

When merging, delete any `Co-authored-by:` line from the squash commit message.

```sh
git switch main && git pull
git switch -c news-<date>
# edit news/ or releases.txt if needed
python3 scripts/news-sign --keychain xomtra-news-k1
git add public/v1 news releases.txt && git commit -m "News: seq <n>"
git push -u origin news-<date>
```

Do not open the pull request yourself. The maintainer is the only code owner and
cannot approve their own pull request, and the ruleset needs the most recent push
approved by someone other than its author. The `xomtra-bot` account therefore
creates its own branch at the same signed commit (after checking the commit
identity) and opens the pull request; the maintainer approves it.

CI verifies the signature, the rules and that `seq` grows, and uploads a preview
(artifact `news-preview`). Merge with Squash and merge, without `Co-authored-by:`
lines, then approve the `production` deployment and check
`curl -sI https://news.xomtra.com/v1/feed.json` returns 200. Delete the
`news-<date>` branch.

Once a week also check that the daily roll-up runs (its logs are off). Run it outside
this clone: inside it, wrangler reads `wrangler.jsonc`, whose D1 id is only a
placeholder that the deploy workflow replaces, and fails with code 7404.

```sh
cd ~ && npx wrangler d1 execute xomtra-news --remote --command "SELECT max(day) FROM daily"
```

It must show yesterday. A gap is caught up by the next run for up to 30 days. An empty
table usually means the Worker secrets are missing (docs/worker.md, one-time setup,
step 2). Afterwards run `npx wrangler logout`: the login token of wrangler can turn
logs back on or run `wrangler tail` (docs/worker.md, Logs).

## 4. `k1` lost or leaked

Until revoked, whoever holds `k1` can show admins their own text (plain text, links
only to the allowlist) and nothing more: no prompt, no data, no permissions.

1. Fetch `k2` from the safe. Write a `security` news item about the revocation.
2. `python3 scripts/news-sign --key k2 --revoke-k1 --seckey /Volumes/<usb>/xomtra-news-k2.key`
   (installations store the revocation of `k1` for good).
3. Merge and deploy as above. Create a new key pair, pin it in xomtra in place of
   `k1`, release xomtra, and publish a GitHub security advisory.
4. Until that release, sign with `k2` only. `news-sign` keeps `revoked_keys` in every
   later file by itself, and CI refuses a file that drops it or is signed by `k1`.
   Outside this case CI warns whenever `k2` signs: the backup key is not for weekly use.

## 5. `k2` lost

Create a new `k2`, pin it in xomtra and here, and release xomtra. Files signed by
`k1` stay valid meanwhile.
