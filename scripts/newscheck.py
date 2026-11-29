"""Checks of the signed news file (ADR 075 §3, §5): pinned keys, minisign signature,
trusted comment, strict JSON and the client's rules, content equal to the sources, and
the preview as the admin shows it.

Signatures are checked with the minisign binary, not with our own code.
"""

from __future__ import annotations

import ast
import base64
import html
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path

import newslib as n
from newslib import NewsError

# --- keys and signatures -------------------------------------------------------------


def public_key(path: Path) -> tuple[bytes, str]:
    """(key id, base64 line) of a `minisign -G` public key file."""
    lines = path.read_text(encoding="ascii").strip().split("\n")
    if len(lines) != 2 or not lines[0].startswith("untrusted comment: "):
        raise NewsError(f"{path}: not a minisign public key file")
    raw = base64.b64decode(lines[1], validate=True)
    if len(raw) != 42 or raw[:2] != b"Ed":
        raise NewsError(f"{path}: not an Ed25519 minisign public key")
    return raw[2:10], lines[1]


def pinned_keys() -> dict[str, tuple[bytes, str]]:
    return {k: public_key(n.KEYS / f"{k}.pub") for k in n.KEY_NAMES if (n.KEYS / f"{k}.pub").exists()}


def client_keys(keys_py: Path) -> dict[str, str]:
    """PINNED_KEYS of the xomtra client (keys.py); missing file = no keys."""
    if not keys_py.exists():
        return {}
    for node in ast.parse(keys_py.read_text(encoding="utf-8")).body:
        target = getattr(node, "target", None) or (getattr(node, "targets", None) or [None])[0]
        if getattr(target, "id", None) == "PINNED_KEYS":
            expr = node.value
            # The client wraps the literal read-only: MappingProxyType({...}).
            if (
                isinstance(expr, ast.Call)
                and getattr(expr.func, "id", None) == "MappingProxyType"
                and len(expr.args) == 1
                and not expr.keywords
            ):
                expr = expr.args[0]
            if not isinstance(expr, ast.Dict):
                break
            try:
                value = ast.literal_eval(expr)
            except ValueError as exc:
                raise NewsError(f"{keys_py}: PINNED_KEYS is not a literal dict") from exc
            if not all(isinstance(k, str) and isinstance(v, str) for k, v in value.items()):
                break
            return value
    raise NewsError(f"{keys_py}: no PINNED_KEYS dict")


def signature_info(signature: bytes) -> tuple[bytes, str]:
    """(key id, trusted comment) of a prehashed minisign signature; refuses the legacy
    format, as the client does."""
    try:
        lines = signature.decode("ascii").rstrip("\n").split("\n")
        raw = base64.b64decode(lines[1], validate=True) if len(lines) == 4 else b""
    except (UnicodeDecodeError, ValueError) as exc:  # binascii.Error is a ValueError
        raise NewsError("signature: not a minisign signature file") from exc
    if len(lines) != 4 or not lines[2].startswith("trusted comment: "):
        raise NewsError("signature: not a minisign signature file")
    if len(raw) != 74 or raw[:2] != b"ED":
        raise NewsError("signature: not a prehashed (ED) minisign signature")
    return raw[2:10], lines[2][len("trusted comment: ") :]


def verify_signature(data_path: Path, sig_path: Path, keys: dict[str, tuple[bytes, str]]) -> tuple[str, str]:
    """Verify with the minisign binary; returns (key name, trusted comment)."""
    key_id, comment = signature_info(sig_path.read_bytes())
    names = [k for k, (kid, _) in keys.items() if kid == key_id]
    if not names:
        raise NewsError("signature: signed by a key that is not pinned in keys/")
    line = keys[names[0]][1]
    result = subprocess.run(
        ["minisign", "-V", "-H", "-q", "-P", line, "-m", str(data_path), "-x", str(sig_path)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise NewsError(f"signature: minisign refused it ({result.stderr.strip()})")
    return names[0], comment


# --- the signed file -----------------------------------------------------------------


def _no_duplicates(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise NewsError(f"duplicate key {key!r} in JSON")
        out[key] = value
    return out


def _no_constant(name):
    raise NewsError(f"JSON constant {name} is not allowed")


def parse(data: bytes) -> dict:
    if len(data) > n.MAX_FEED_BYTES:
        raise NewsError(f"file is {len(data)} bytes, limit {n.MAX_FEED_BYTES}")
    try:
        doc = json.loads(data.decode("utf-8"), object_pairs_hook=_no_duplicates, parse_constant=_no_constant)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise NewsError(f"not strict UTF-8 JSON: {exc}") from exc
    if not isinstance(doc, dict):
        raise NewsError("not a JSON object")
    return doc


def check_feed(doc: dict, key_name: str, comment: str, now: datetime) -> None:
    """The client's rules for the whole file, strict on every item."""
    match = n.COMMENT.fullmatch(comment)
    if not match:
        raise NewsError("trusted comment does not start with xomtra-news-v1 seq=<seq>")
    if doc.get("type") != "xomtra-news" or type(doc.get("schema")) is not int or doc["schema"] != 1:
        raise NewsError("type must be xomtra-news and schema 1")
    if set(doc) - n.FEED_FIELDS - {"revoked_keys"} or not n.FEED_FIELDS - {"latest"} <= set(doc):
        raise NewsError("feed fields")
    if type(doc["seq"]) is not int or doc["seq"] != int(match.group(1)):
        raise NewsError("seq differs from the trusted comment")
    issued, expires = n.utc(doc["issued"]), n.utc(doc["expires"])
    if issued > now + n.MAX_CLOCK_SKEW:
        raise NewsError("issued in the future")
    if expires <= issued or expires - issued > n.MAX_LIFETIME:
        raise NewsError("lifetime over 14 days")
    if expires <= now:
        raise NewsError(f"expired at {doc['expires']}: sign a new file (docs/keys.md)")
    revoked = doc.get("revoked_keys", [])
    if revoked and (key_name != "k2" or revoked != ["k1"]):
        raise NewsError("only k2 may revoke, and only k1")
    latest_ = doc.get("latest", {})
    if not isinstance(latest_, dict) or not set(latest_) <= {"stable", "beta"}:
        raise NewsError("latest")
    if not all(isinstance(v, str) and n.VERSION.fullmatch(v) for v in latest_.values()):
        raise NewsError("latest")
    items = doc["items"]
    if not isinstance(items, list) or len(items) > n.MAX_ITEMS:
        raise NewsError("items")
    ids = set()
    for item in items:
        if not isinstance(item, dict) or set(item) != n.ITEM_FIELDS:
            raise NewsError("item fields")
        if item["id"] in ids:
            raise NewsError(f"duplicate item id {item['id']}")
        ids.add(item["id"])


def compare_with_sources(doc: dict) -> list[str]:
    """The signed file must say exactly what news/ and releases.txt say."""
    content, warnings = n.build_content()
    for field in ("latest", "items"):
        if doc.get(field, {} if field == "latest" else []) != content[field]:
            raise NewsError(f"{field} in the signed file differs from the sources: sign again")
    return warnings


# --- preview -------------------------------------------------------------------------


def render_text(body: str) -> str:
    """What the admin shows (ADR 075 §5): all escaped, then allowlisted links as <a>."""
    escaped = html.escape(body, quote=True)

    def link(match: re.Match) -> str:
        url = html.unescape(match.group(0))
        if not n.ALLOWED_LINK.fullmatch(url):
            return match.group(0)
        safe = html.escape(url, quote=True)
        return f'<a href="{safe}" rel="noopener noreferrer nofollow" target="_blank">{safe}</a>'

    return re.sub(r"https://[^\s)<>\]&\"']+", link, escaped)


def preview(doc: dict) -> str:
    parts = [
        "<!doctype html><meta charset=utf-8><title>xomtra news preview</title>",
        "<meta http-equiv=Content-Security-Policy content=\"default-src 'none'; style-src 'unsafe-inline'\">",
        "<style>body{font:15px system-ui;max-width:46rem;margin:2rem auto;padding:0 1rem}"
        "pre{white-space:pre-wrap;font:inherit;background:#f4f4f4;padding:.75rem}</style>",
        f"<h1>seq {doc['seq']}, issued {html.escape(doc['issued'])}, expires {html.escape(doc['expires'])}</h1>",
        f"<p>latest: {html.escape(json.dumps(doc.get('latest', {})))}</p>",
    ]
    for item in doc["items"]:
        meta = f"{item['severity']} · {', '.join(item['editions'])} · {item['versions']} · {item['published']} → {item['expires']}"
        parts.append(f"<h2>{html.escape(item['id'])}</h2><p>{html.escape(meta)}</p>")
        for lang, title in item["title"].items():
            parts.append(
                f"<h3>[{lang}] {html.escape(title)}</h3><pre>{render_text(item['body_md'][lang])}</pre>"
            )
    return "\n".join(parts) + "\n"
