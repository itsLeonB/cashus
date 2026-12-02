---
name: security-dependency-refresh
description: "Combine open dependency PRs and fix current HIGH/CRITICAL vulnerabilities in one verified PR for human review."
---

# Security dependency refresh

Deliver one traceable dependency-update PR for a human to approve and merge.
Use the repository's agent guidance, package tools, checks, and existing security scans.

## 1. Freeze the scope

Record a timestamp, repository, default branch and its revision, and **all** open
dependency PRs with their URLs, titles, and exact head revisions. Check the full
paginated list, including PRs from authors other than dependency bots.
Include routine, lower-severity, major-version, and Go-version updates.
Use this fixed list for the whole run; later PRs belong to a later refresh.
Leave closed and unrelated PRs untouched.

Read the source diffs and release notes. Map affected components, dependency
manifests, lockfiles, image references, callers, and CI configuration.
Keep the source-PR checklist and finding-to-fix record in local task notes;
publish the evidence in the combined PR, outside the committed file tree.

**Done:** every starting dependency PR has a pinned revision and an affected-file list.

## 2. Establish the findings

Read current open Dependabot alerts and the repository's existing CI security
coverage as **separate sources**. Record alert IDs, advisory/CVE IDs, severity,
affected versions, and available fixes. For CI, inspect the latest completed
default-branch run of each applicable workflow and the latest checks for each
pinned source head. Read logs and scan artifacts, not just green check labels.
Use older logs only to trace unresolved findings.

Add fixes needed for current HIGH/CRITICAL findings even when no source PR exists.
LOW/MODERATE findings alone add no work beyond the starting PRs.
Investigate missing results, unknown severity, and access errors. Record the exact
failed operation and needed access; an unavailable alert list is not an empty list.

**Done:** each current HIGH/CRITICAL finding has a fix plan or an explicit blocker,
and each existing scan has a recorded baseline revision and result.

## 3. Build the combined update

Use a feature branch under the repository's branch rules. Keep separate commits
for source updates or related groups, extra security fixes, and compatibility fixes.
Link each source PR to its commit or explain how a newer combined version includes
its intended change. Resolve overlapping updates as one coherent dependency set.

Use the package manager to update manifests and lockfiles. Resolve Go module
conflicts with Go tools, including `go mod tidy`, and verify module checksums with
`go mod verify`. Keep compiler versions, CI setup, and build images compatible.
Check upstream breaking changes and fix affected callers and tests. If a
dependency breaks, check upstream releases and source for a fix. Use an upstream
fix when available. If none exists, stop and report the dependency, broken call,
checked upstream revisions, and unmet requirement. A local monkeypatch or
compatibility adapter is not an acceptable substitute for an upstream fix.
Use a failing test first for changed application behavior where a test seam exists.

Record old and new versions, breaking changes, and each finding's fix.
Keep scan coverage, failure thresholds, alert state, and Dependabot settings intact.
This workflow adds no scanners and performs no unrelated repairs.

**Done:** all frozen source intents and all safe HIGH/CRITICAL fixes appear in
traceable commits, with required compatibility changes.

## 4. Verify the combined revision

Run the documented component checks against the combined changes. Run focused
tests and typechecking during fixes, then the full applicable suite at the end.
Rerun all applicable existing vulnerability scans, including container scans for
every image already covered. A source PR's old result does not verify this branch.

Record commands or CI run links, checked revision, scanner result, and remaining
findings in the finding-to-fix record. Where default-branch alerts cannot clear
until merge, provide proposed-revision scan evidence for every affected dependency
and advisory. Verify zero HIGH/CRITICAL findings across both alert remediation
and existing CI vulnerability coverage. Resolve unknown severities before claiming
this result.

Fix failures caused by the updates. If no safe security fix exists, mark the task
**blocked**. For unrelated failures, record evidence and get a human decision
before claiming readiness; that decision cannot waive the zero-HIGH/CRITICAL bar.
Missing access or scan evidence also blocks readiness. Preserve partial work and
name the exact unmet check rather than claiming completion.

**Done:** the combined revision passes required checks and has evidence of zero
remaining HIGH/CRITICAL findings, or the handoff clearly states its blockers.

## 5. Open the PR and hand off

Use the `/pr` skill to write the combined PR body before opening the PR. Include
the source checklist, pinned snapshot, version changes, breaking-change notes,
finding-to-fix record, and verification evidence in its template or linked PR
comments. Use draft status while blockers remain. Run the repository's required review process and
fix accepted findings; rerun affected checks after fixes.

After the combined PR opens, confirm that its commits include each source PR's
intended changes at the pinned revision. Close **only** those superseded source
PRs, with a comment linking to the combined PR. Link back to every source PR from
the combined PR and record closure status. If a source head changed after the
snapshot, inspect it before closing; keep it open if its new changes are absent.

Hand off the combined PR URL, verified head revision, check and review states,
and any blockers with one concrete next action. Mark ready only after the
verification criterion passes. The human approves and merges; this workflow
ends at delivery, not at merge.

**Done:** source closure is traceable in both directions, unrelated PRs remain
open, and the human has either a verified PR or an explicit blocked handoff.
