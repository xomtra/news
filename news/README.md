# News sources

One folder per news item, named by its id (`[a-z0-9-]{1,64}`, for example
`2026-12-security-0-12-1`). Inside, one Markdown file per language: `en.md` is
required, `cs.md`, `de.md` (du), `pl.md`, `nl.md` are optional. A missing language is
shown in English.

`en.md` carries the metadata, a translation only its title:

```
title: Security update 0.12.1
severity: security
editions: addon, compose
versions: >=0.10.0,<0.12.1
published: 2026-12-01T08:00:00Z
expires: 2027-01-01T00:00:00Z
---
Version 0.12.1 fixes … Update the add-on in Home Assistant or pull the new images.

Details: https://github.com/xomtra/xomtra/security/advisories
```

- The header is `key: value` lines, not YAML. Unknown keys are an error.
- `severity`: `info`, `update` or `security` (only `security` raises a Home Assistant
  notification in the add-on). `editions`: `addon`, `compose`, `compose-light`.
  `versions`: SemVer ranges such as `>=0.10.0,<0.12.1`. Times in UTC with `Z`.
- `title`: one line, at most 120 characters. Body: at most 4,000 characters.
- Markdown subset (ADR 075 §5): paragraphs, `###`/`####` headings, bold, italics,
  lists, quotes, code. **No** HTML, images or tables (the build refuses them). The
  admin shows the text escaped as plain text; only `https://` links to `xomtra.com`,
  `github.com/xomtra/…` and `www.home-assistant.io` become clickable, any other link
  stays text (the build warns).
- At most 30 items: delete old folders once they expire.

`releases.txt` in the repository root lists the released versions; the build takes
`latest` (stable, and beta when newer) from it.

Check before signing: `python3 scripts/news-build --seq 1 | python3 -m json.tool`.
