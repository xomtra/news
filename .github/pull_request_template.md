## Summary

<!-- What changes and why, in a few sentences. Link the ADR or issue. -->

Label: <!-- one of: news (content only), infra, security -->

## Definition of done

- [ ] ADR status updated (when this implements or changes an ADR), or not applicable
- [ ] Tests; for a security change also negative tests (the forbidden case is refused)
- [ ] A new or changed news file is signed offline and `scripts/news-verify` passes, or not applicable
- [ ] Affected docs updated (README, docs/)
- [ ] Smaller than about 400 changed lines without tests, or the reason it is not

## Security impact

<!-- "No" and why, or "Yes" and what changes for keys, signatures, what the Worker
receives or stores, logs or deployment. "Yes" needs the label `security`. -->

### Security checklist (the maintainer reviews it before merge for label `security`)

- [ ] 1. A missing or invalid signature, key or header ends in a refusal (fail-closed).
- [ ] 2. No private key, password or signing step is reachable from CI or a workflow.
- [ ] 3. No secret was added to the Worker or a workflow that does not need it.
- [ ] 4. The Worker stores and logs nothing that identifies an installation (no IP, `cf`, headers, `console.*`).
- [ ] 5. There is a negative test (a forbidden case is refused).
- [ ] 6. Deployment still needs the `production` environment approval.
- [ ] 7. The change is described in docs/ (keys.md, worker.md).

## Tests

<!-- What ran, and what could not run here. -->
