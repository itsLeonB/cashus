# Cashus Monorepo

Two independently-developed apps living in one repo:

- `frontend/` — React/Vite SPA. See `frontend/CLAUDE.md` for stack, structure, and conventions.
- `backend/` — Go API (Gin + GORM). See `backend/CLAUDE.md` for stack, structure, and conventions. Before adding a command, read its command-startup examples and inspect the existing owning adapter.

## Dispatch policy: when to delegate, when to act directly

The root session may edit files inside `frontend/` or `backend/` directly for a **small, single-component change** — one that stays within one file or one layer, adds no new dependency, and touches no migration or API-contract shape. Dispatch to the matching subagent for everything else:

- Anything touching both `frontend/` and `backend/` → cross-cutting recipe below.
- A **large** single-component change (crosses layers, adds a dependency, touches a migration, or is otherwise a big chunk of work) → dispatch the matching subagent (`backend-agent` / `frontend-agent`).
- **Mid-task reclassification**: if a change you started directly turns out to cross the small-change line, stop and dispatch to the matching subagent instead of continuing solo — hand it a short written summary of what you've found/done so far in the dispatch prompt, since the subagent starts cold and can't see your work.

Root-level changes (this file, root `Makefile`, `.github/`, `README.md`, root `scripts/`) are always direct — they aren't owned by either component agent.

A dispatched subagent's first action is to read its own component's `CLAUDE.md` in full, then work exclusively within its one directory. See `.claude/agents/backend-agent.md` / `.claude/agents/frontend-agent.md` for the exact scoping instructions — there is no directory-sandboxing mechanism in this harness, so scoping is prompt-enforced, not structurally guaranteed.

### Acting directly on a small change

- Read the component's own `CLAUDE.md` in full first, same as a subagent would.
- Before code work, read [the shared code-tool guide](docs/agents/code-tools.md). It covers semantic tools, dependency checks, and fallbacks when a tool is unavailable.
- Bash: `cd backend && <command>` / `cd frontend && <command>` — don't assume shell cwd, same as the subagents.
- Serena/Read/Edit/Grep paths stay prefixed with `backend/` or `frontend/`, same self-enforcement the subagents use.
- Run the verification commands in the component's `CLAUDE.md` before completion. Report failures and skips explicitly.
- Skip the dedicated post-implementation review dispatch by default — see the escape hatch under Post-implementation review below.

## Large single-component task

Dispatch the one matching agent. No worktree isolation needed unless you're also running something else in parallel against the same files.

## Cross-cutting feature (touches both frontend/ and backend/)

Diverging API assumptions between two independently-working agents is the main failure mode here. Prevent it with a contract-first, then-parallel-worktree-dispatch recipe:

1. **Design the API contract yourself, first, as a concrete written artifact** — exact endpoint routes, HTTP methods, request body shape, response body shape, status codes. Do this before dispatching anyone. This is the one piece of cross-cutting design the orchestrator owns directly rather than delegating. Before drafting, inspect both sides of the boundary and their callers using the shared code-tool guide. Use Graphify when available; otherwise inspect current symbols and references.
2. **Dispatch both agents in parallel** through the runtime's available subagent tool, with one backend task and one frontend task. Give both the *identical* contract text, plus each one's own part of the feature. Follow the runtime's model, approval, and completion rules.
3. **Use `isolation: "worktree"` on both dispatches.** Running two implementation subagents in parallel is normally unsafe (they can conflict editing the same working tree) — worktree isolation is what makes it safe here: `backend-agent` and `frontend-agent` never touch each other's files, but each still needs its own working tree to run its own build/test/lint commands without racing the other.
4. After both return, review and integrate their worktree branches into the feature branch. Leave `main` unchanged.

Each component keeps its own build/test commands and conventions in its own `CLAUDE.md` — read the relevant one (or let the matching subagent read it) before working in that directory.

## Post-implementation review

After all production implementation steps for a feature are complete, the orchestrator dispatches one code-review subagent per changed component — e.g. `pr-review-toolkit:code-reviewer` — to review its full production diff.

**Escape hatch for small direct changes**: if the orchestrator implemented the change directly (no subagent dispatch), skip this by default — passing verification commands plus your own read of the diff is the bar. Dispatch a review anyway if you're unsure about a specific piece of it; that's a judgment call, not a fixed threshold.

1. **One production review per changed component, followed by one fix pass.** Prototype reviews do not count. Verify fixes with tests and the orchestrator's diff inspection; do not re-dispatch the reviewer to check those fixes.
2. **Fix ownership follows scope.** The orchestrator can fix a small finding within the direct-change limit above. Send larger corrections to the implementation agent with the finding and a bounded fix task. Keep the runtime's required handoff rules.
3. **Resolve doubt before editing.** If the implementation agent disputes a finding or cannot apply it safely, it reports the finding and concern to the orchestrator. The orchestrator decides the next step; do not start another reviewer to settle it.
4. For a cross-cutting feature, this happens independently for each side after both implementation subagents return from their worktrees — same one-shot rule, once per component, not once for the whole feature.

## Investigation

Look up facts in repo files, versioned docs/source, and approved read-only APIs before asking the user. Ask for decisions, missing access, or approval outside the agreed scope. After repeated failures, inspect the response or logs and test the failed assumption before retrying; report what changed. For Dokploy access checks and disposable test payloads, use `docs/agents/dokploy-diagnostics.md`.

## Agent skills

### Issue tracker

Issues live in YouTrack, project `CASH`, not GitHub — read/write via the `youtrack-tickets` skill (MCP), tracker structure changes via `youtrack-admin` (REST). See `docs/agents/issue-tracker.md`.

### Triage labels

Mapped to CASH's `Stage` field (`Need Grooming`/`Open`) plus a `wontfix` tag — no agent/human split, some roles collapse. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `CONTEXT.md` + `docs/adr/` at the repo root. See `docs/agents/domain.md`.
