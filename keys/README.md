# Pinned public keys

`k1.pub` (signs every file) and `k2.pub` (offline backup, only for rotation and for
revoking `k1`) are the `minisign -G` public key files of the news channel (ADR 075 §3,
§4). They must be the same keys as `PINNED_KEYS` in xomtra
(`packages/hacore/src/hacore/news/keys.py`); CI compares them.

Until the maintainer generates the keys, this folder holds no `.pub` file and CI
refuses every signed file. The private keys never enter this repository: see
[docs/keys.md](../docs/keys.md).
