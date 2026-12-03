# PR previews

- Eligible open pull requests (PRs): automatic full-stack preview environments
- Eligibility: ready for review, same repository, human author with write access; no forks or bots
- PR comment: preview URLs, build revisions, component status and readiness checks

| Event | Preview |
| --- | --- |
| Open or mark ready | Create automatically |
| Push updates | Rebuild branch HEAD; retain database, NATS data and domains |
| Return to draft | Retain resources; pause updates |
| Close or merge | Stop app access, then clean up owned resources |

- No first-deployment approval, capacity cap or idle expiry
- Default URLs: `pr-123.cashus.online`, `api-pr-123.cashus.online`
- Requested revision ≠ verified deployed revision; unknown migration completion stays unknown

## Access locally

- [Local access, manual commands and recovery](preview-local-access.md)

## Risks

- Public previews: app authentication only; copied production data. Keep production cookies off preview hosts; expire old parent-domain cookies
- Shared database credentials: possible live production reads/writes; distinct preview hosts do not isolate credentials
- Mail recipients stay unchanged; test keys do not prove delivery isolation
- Shared test services: cross-preview asset changes and shared charges; storage credentials must not allow production writes
- Dokploy cleanup: successful destroy does not prove complete Docker resource removal
