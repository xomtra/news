# Security policy

## Reporting a vulnerability

Please **do not** open a public issue. Use GitHub's
[private vulnerability reporting](https://github.com/xomtra/news/security/advisories/new)
or write to support@xomtra.com. We aim to acknowledge reports within 7 days.

## What this repository guards

The news file that every xomtra installation downloads once a day. Its authenticity
does not rest on this repository, GitHub, CI or Cloudflare: each file is signed offline
by the maintainer with a key whose public half is pinned in the xomtra image. CI only
verifies signatures, it holds no private key. A change that would let CI, a workflow or
a pull request sign a file is a vulnerability.

The Worker must not keep anything that identifies an installation: no IP address, no
`cf` object, no headers, no logs. The client IP only keys the in-memory rate limit,
and that limit only decides whether a download is counted, never whether it is served.
A change that stores or logs any of these is a vulnerability too.

## Supply chain

- GitHub Actions are pinned to commit SHAs; dependencies are updated by Renovate.
- npm packages are installed without their install scripts (`npm ci --ignore-scripts`),
  in CI and in the job that holds the Cloudflare token.
- Deployment runs only from `main`, through the GitHub Actions environment
  `production`, which needs the maintainer's approval.
