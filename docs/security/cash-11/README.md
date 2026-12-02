# CASH-11 dependency refresh

Issue: https://youtrack.rleonb.com/issue/CASH-11

## Scope and evidence

`snapshot.json` fixes the starting list at ten open dependency PRs and default
revision `699ac96e984b78f684398c93c9259d5955fa88a3`. No frontend dependency PR
was open. No later PR enters this refresh. Closed, unmerged #43 stays untouched.
`source-checks.json` records checks for the pinned source heads. These results
are baseline evidence, not verification of the combined branch.

Latest completed default-branch backend workflow at the snapshot:
https://github.com/itsLeonB/cashus/actions/runs/46412090826
(revision `6e2693ac388c174de51d42df9f76cc6f8fa4a075`). Vulnerability Check
and all four Image Scan jobs failed. Test, Lint, Build, OpenAPI drift, Security
Scan, and CodeQL passed. The later default-branch changes only ran frontend CI.
Latest frontend run:
https://github.com/itsLeonB/cashus/actions/runs/46853621320 (success).

## Source checklist

The combined PR must link back to each source below. Close a source only after
the combined PR opens and its intended change is present; add the combined link
to the source before closure. Check for head changes before closing.

| Source | Intended version change | Integration |
| --- | --- | --- |
| [#45](https://github.com/itsLeonB/cashus/pull/45) | autoexport 0.69.0 → 0.71.0 | Pending backend report |
| [#46](https://github.com/itsLeonB/cashus/pull/46) | CodeQL action v3 → v4 | `f6df3e3`: all five uses |
| [#47](https://github.com/itsLeonB/cashus/pull/47) | Vision 2.14.0 → 2.15.0 | Pending backend report |
| [#48](https://github.com/itsLeonB/cashus/pull/48) | OTel trace 1.45.0 → 1.46.0 | Pending backend report |
| [#49](https://github.com/itsLeonB/cashus/pull/49) | OTel 1.45.0 → 1.46.0 | Pending backend report |
| [#50](https://github.com/itsLeonB/cashus/pull/50) | GORM postgres 1.6.0 → 1.6.2 | Pending backend report |
| [#62](https://github.com/itsLeonB/cashus/pull/62) | github-script v8 → v9 | `f6df3e3` |
| [#63](https://github.com/itsLeonB/cashus/pull/63) | Neon create-branch v5 → v6 | `f6df3e3`, with compatibility fixes |
| [#77](https://github.com/itsLeonB/cashus/pull/77) | Collector 0.159.0 → 0.165.0 | Pending backend report |
| [#78](https://github.com/itsLeonB/cashus/pull/78) | Go image 1.26.7 → 1.27.4 | Pending backend report |

## Root compatibility changes

- Neon v6 renames `parent` to `parent_branch`, `username` to `role`, and the
  consumed host output to `db_host`. Updated both the action inputs and Railway
  credential wiring. The password output stays unchanged. Verified against
  `neondatabase/create-branch-action/action.yml` at `v6` and the v6.0.0 notes.
- github-script v9 removes CommonJS access to `@actions/github` and injects
  `getOctokit`. The existing script uses `github.rest` and declares neither a
  CommonJS import nor `getOctokit`; no script change is needed.
- The workflows use GitHub-hosted `ubuntu-latest`, which supports Node 24 for
  the upgraded actions. No custom CodeQL bundle is pinned.

Root checks: `git diff --check` passed. A Python/PyYAML assertion check parsed
all workflow YAML, checked every Neon input and consumed output against the
upstream v6 action definition, checked github-script v9 compatibility, checked
all five CodeQL references, and checked skill frontmatter and required steps.
It passed. These static checks do not prove live preview provisioning works.

## Blocking alert access

`gh api 'repos/itsLeonB/cashus/dependabot/alerts?state=open&per_page=100'`
returned HTTP 403: "Dependabot alerts are disabled for this repository."
The response also reports a missing `admin:repo_hook` scope. A separate read,
`gh api repos/itsLeonB/cashus/vulnerability-alerts`, returns HTTP 404 with
"Vulnerability alerts are disabled." The repository API also shows
`dependabot_security_updates.status: disabled`. No settings were changed.
No alert was dismissed.

Current alert coverage remains **unknown**, not zero. A human must provide
working read access to current alerts or decide how to restore that access.
Until alert evidence and combined-revision scans are available, this work is
**blocked**, not ready to merge. Changes to Dependabot settings remain out of scope.

## Other existing security findings

The current code-scanning API lists 50 Trivy dependency findings (47 HIGH,
3 CRITICAL), plus two gosec findings whose top-level numeric security severity
is absent. Inspection of each rule's help and tags resolves both to HIGH:

- [G115 / #65](https://github.com/itsLeonB/cashus/security/code-scanning/65):
  signed-to-unsigned timeout conversion in `backend/internal/adapters/job/migrate/migrate.go:36`.
- [G118 / #13](https://github.com/itsLeonB/cashus/security/code-scanning/13):
  goroutine context in `backend/internal/adapters/core/service/queue/nats_client.go:71`.

Both instances refer to the latest completed main backend run's revision.
They are application-code findings, not dependency updates. The existing gosec
job reports success even with findings because it uses `|| true`; a green job
is not proof of zero findings. They require a human scope decision before a
ready handoff. This task neither repairs unrelated code nor changes scan policy.
