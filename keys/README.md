# Pinned public keys

`k1.pub` (signs every file) and `k2.pub` (offline backup, only for rotation and for
revoking `k1`) are the `minisign -G` public key files of the news channel (ADR 075 §3,
§4). They must be the same keys as `PINNED_KEYS` in xomtra
(`packages/hacore/src/hacore/news/keys.py`); CI compares them.

Key ids: `k1` 4F3075F354B0C5DF, `k2` 3B5D355BD8B3F471 (pinned 2026-11-29). Merge a
change here only after the same keys are on `main` of xomtra, or CI refuses it.
The private keys never enter this repository: see
[docs/keys.md](../docs/keys.md).
