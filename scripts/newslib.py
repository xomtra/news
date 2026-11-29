"""Sources, build and checks of the news file (ADR 075 §2, §3, §5).

Shared by news-build, news-verify (CI and local) and news-sign (maintainer); the checks
of the signed file are in newscheck.py. Python 3.9+ and the standard library only, so
it runs on a stock macOS. The rules mirror the client
in xomtra (packages/hacore/src/hacore/news/feed.py); CI is stricter: a bad item fails
the whole file here, the client would only drop the item.
"""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NEWS = ROOT / "news"
FEED = ROOT / "public" / "v1" / "feed.json"
SIGNATURE = ROOT / "public" / "v1" / "feed.json.minisig"
KEYS = ROOT / "keys"
RELEASES = ROOT / "releases.txt"

MAX_FEED_BYTES = 128 * 1024
MAX_ITEMS = 30
MAX_TITLE = 120
MAX_BODY = 4000
MAX_LIFETIME = timedelta(days=14)
MAX_CLOCK_SKEW = timedelta(minutes=5)
LANGUAGES = ("en", "cs", "de", "pl", "nl")
SEVERITIES = ("info", "update", "security")
EDITIONS = ("addon", "compose", "compose-light")
KEY_NAMES = ("k1", "k2")

FEED_FIELDS = {"type", "schema", "seq", "issued", "expires", "latest", "items"}
ITEM_FIELDS = {"id", "severity", "editions", "versions", "published", "expires", "title", "body_md"}
META_FIELDS = {"title", "severity", "editions", "versions", "published", "expires"}
TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
ID = re.compile(r"[a-z0-9-]{1,64}")
SEMVER = r"(?:0|[1-9]\d{0,5})\.(?:0|[1-9]\d{0,5})\.(?:0|[1-9]\d{0,5})(?:-[0-9A-Za-z.]{1,32})?"
VERSION = re.compile(SEMVER)
RANGE = re.compile(rf"(?:>=|<=|>|<|=)?{SEMVER}(?:,(?:>=|<=|>|<|=)?{SEMVER}){{0,3}}")
COMMENT = re.compile(r"xomtra-news-v1 seq=([1-9]\d{0,15})(?: [ -~]{0,200})?")
FORBIDDEN = {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"}
# Links the admin turns into <a> (ADR 075 §5); every other link stays plain text. No dot
# segment and no %2e anywhere: a browser resolves github.com/xomtra/../x to github.com/x.
ALLOWED_LINK = re.compile(
    r"https://(?:xomtra\.com|www\.home-assistant\.io|github\.com/xomtra)(?!\S*(?:/\.|%2[eE]))"
    r"(?:/[A-Za-z0-9._~%/#?=&+-]*)?"
)
LINK = re.compile(r"\]\(([^)\s]*)\)|(?<![(\w])(https?://[^\s)<>\]]+)")
HTML_TAG = re.compile(r"<[A-Za-z!/?]")
IMAGE = re.compile(r"!\[")
TABLE = re.compile(r"^\s*\|.*\|\s*$", re.MULTILINE)


class NewsError(ValueError):
    """A rule is broken; the message names the rule and the place."""


def utc(value: str) -> datetime:
    if not TIME.fullmatch(value):
        raise NewsError(f"time {value!r} is not YYYY-MM-DDTHH:MM:SSZ")
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def check_text(text: str, limit: int, where: str, *, single_line: bool) -> None:
    if not text.strip() or len(text) > limit:
        raise NewsError(f"{where}: empty or longer than {limit} characters")
    if single_line and ("\n" in text or "\t" in text):
        raise NewsError(f"{where}: must be one line")
    for c in text:
        if unicodedata.category(c) in FORBIDDEN and c not in "\n\t":
            raise NewsError(f"{where}: control or invisible character U+{ord(c):04X}")


def check_markdown(body: str, where: str) -> list[str]:
    """Errors for what ADR 075 §5 forbids; returns warnings for links shown as text."""
    if HTML_TAG.search(body):
        raise NewsError(f"{where}: raw HTML or an autolink is not allowed")
    if IMAGE.search(body):
        raise NewsError(f"{where}: images are not allowed")
    if TABLE.search(body):
        raise NewsError(f"{where}: tables are not allowed")
    warnings = []
    for match in LINK.finditer(body):
        url = match.group(1) or match.group(2)
        if not ALLOWED_LINK.fullmatch(url):
            warnings.append(f"{where}: link {url!r} is not on the allowlist, shown as text")
    return warnings


# --- sources -------------------------------------------------------------------------


def _source(path: Path) -> tuple[dict[str, str], str]:
    text = path.read_text(encoding="utf-8")
    if "\r" in text:
        raise NewsError(f"{path}: use LF line endings")
    head, sep, body = text.partition("\n---\n")
    if not sep:
        raise NewsError(f"{path}: header must end with a line ---")
    meta: dict[str, str] = {}
    for line in head.split("\n"):
        key, colon, value = line.partition(":")
        if not colon or key in meta or key not in META_FIELDS:
            raise NewsError(f"{path}: header line {line!r}")
        meta[key] = value.strip()
    return meta, body.strip("\n")


def load_item(folder: Path) -> tuple[dict, list[str]]:
    if not ID.fullmatch(folder.name):
        raise NewsError(f"{folder}: id must match [a-z0-9-]{{1,64}}")
    files = {p.stem: p for p in folder.iterdir()}
    unknown = set(files) - set(LANGUAGES) or {p.name for p in files.values() if p.suffix != ".md"}
    if unknown or "en" not in files:
        raise NewsError(f"{folder}: only <lang>.md for {', '.join(LANGUAGES)}, en required")
    meta, _ = _source(files["en"])
    if set(meta) != META_FIELDS:
        raise NewsError(f"{files['en']}: en.md needs {', '.join(sorted(META_FIELDS))}")
    editions = [e.strip() for e in meta["editions"].split(",")]
    if not editions or any(e not in EDITIONS for e in editions) or len(set(editions)) != len(editions):
        raise NewsError(f"{folder}: editions from {', '.join(EDITIONS)}")
    if meta["severity"] not in SEVERITIES:
        raise NewsError(f"{folder}: severity from {', '.join(SEVERITIES)}")
    if not RANGE.fullmatch(meta["versions"]):
        raise NewsError(f"{folder}: versions must be SemVer ranges like >=0.10.0,<0.12.1")
    if utc(meta["expires"]) <= utc(meta["published"]):
        raise NewsError(f"{folder}: expires before published")
    title: dict[str, str] = {}
    body: dict[str, str] = {}
    warnings: list[str] = []
    for lang in LANGUAGES:
        if lang not in files:
            continue
        m, text = _source(files[lang])
        if lang != "en" and set(m) != {"title"}:
            raise NewsError(f"{files[lang]}: only title: in a translation (the rest is in en.md)")
        where = f"{folder.name}/{lang}"
        check_text(m["title"], MAX_TITLE, f"{where} title", single_line=True)
        check_text(text, MAX_BODY, f"{where} body", single_line=False)
        warnings += check_markdown(text, where)
        title[lang], body[lang] = m["title"], text
    item = {
        "id": folder.name,
        "severity": meta["severity"],
        "editions": editions,
        "versions": meta["versions"],
        "published": stamp(utc(meta["published"])),
        "expires": stamp(utc(meta["expires"])),
        "title": title,
        "body_md": body,
    }
    return item, warnings


def releases() -> list[str]:
    out = []
    for line in RELEASES.read_text(encoding="utf-8").split("\n"):
        version = line.split("#", 1)[0].strip()
        if version:
            if not VERSION.fullmatch(version):
                raise NewsError(f"releases.txt: {version!r} is not SemVer")
            out.append(version)
    return out


def _semver_key(version: str) -> tuple:
    core, _, pre = version.partition("-")
    parts = [int(p) for p in core.split(".")]
    # A pre-release sorts before its release; identifiers compare numerically if digits.
    tail = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in pre.split(".")) if pre else ()
    return (*parts, 0 if pre else 1, tail)


def latest(versions: list[str]) -> dict[str, str]:
    stable = [v for v in versions if "-" not in v]
    out = {}
    if stable:
        out["stable"] = max(stable, key=_semver_key)
    beta = [v for v in versions if "-" in v]
    if beta:
        top = max(beta, key=_semver_key)
        if "stable" not in out or _semver_key(top) > _semver_key(out["stable"]):
            out["beta"] = top
    return out


def build_content() -> tuple[dict, list[str]]:
    """Everything of the file that comes from the sources: latest and items."""
    items, warnings = [], []
    if NEWS.is_dir():
        for folder in sorted(p for p in NEWS.iterdir() if p.is_dir()):
            item, w = load_item(folder)
            items.append(item)
            warnings += w
    if len(items) > MAX_ITEMS:
        raise NewsError(f"more than {MAX_ITEMS} items: delete old ones from news/")
    items.sort(key=lambda i: (i["published"], i["id"]), reverse=True)
    return {"latest": latest(releases()), "items": items}, warnings


def build_feed(seq: int, issued: datetime, revoke_k1: bool = False) -> bytes:
    content, _ = build_content()
    doc = {
        "type": "xomtra-news",
        "schema": 1,
        "seq": seq,
        "issued": stamp(issued),
        "expires": stamp(issued + MAX_LIFETIME),
        **content,
    }
    if revoke_k1:
        doc["revoked_keys"] = ["k1"]
    data = (json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    if len(data) > MAX_FEED_BYTES:
        raise NewsError(f"file is {len(data)} bytes, limit {MAX_FEED_BYTES}")
    return data
