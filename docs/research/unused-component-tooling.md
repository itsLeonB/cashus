# Which tool should find unused frontend components?

As of 2026-12-04, use Knip for an advisory report of unused production files and exports. Its project graph fits this Vite and TypeScript app better than the current filename scanner, but its findings still need human review.

## Recommendation

[Knip](https://knip.dev/) is the best fit of the tools checked. Knip reports unused files and exports, supports explicit entry and project globs, and its Vite plugin reads Vite config files ([features](https://knip.dev/), [configuration](https://knip.dev/reference/configuration), [Vite plugin](https://knip.dev/reference/plugins/vite)). Its latest GitHub release at this check was 6.51.1, published 2026-12-04 ([release list](https://github.com/webpro-nl/knip/releases)). That is direct evidence of current maintenance, not a claim that Knip is the best tool by a benchmark.

This repo's app entry is `src/main.tsx`; `src/App.tsx` imports route components, including literal dynamic imports. Knip can start from the app entry and follow those imports. The Vite plugin adds config discovery, but does not replace the explicit app entry ([entry files](https://knip.dev/explanations/entry-files), [Vite plugin](https://knip.dev/reference/plugins/vite)). The current scanner instead calls every `.ts` and `.tsx` in a short directory list a component, scans source text with regular expressions, flags test files such as `FriendSplitReminders.test.tsx` and `SplitReminderForm.test.tsx`, and writes a shell script that deletes its findings. Its output has no failure signal when findings exist (`frontend/scripts/check-unused-components.ts`).

## Proposed safe setup

Add this `frontend/knip.json` configuration:

```json
{
  "$schema": "https://unpkg.com/knip@6/schema.json",
  "entry": ["src/main.tsx!"],
  "project": [
    "src/**/*.{ts,tsx}!",
    "!src/**/*.test.{ts,tsx}!",
    "!src/**/*.spec.{ts,tsx}!"
  ]
}
```

Run from `frontend/`:

```sh
bun run check:unused
```

The committed `check:unused` script uses the pinned dependency with `--production --include files,exports --no-exit-code`. Findings return exit `0`; configuration and internal errors remain exit `2`. The `!` suffix marks production patterns; the negated test patterns keep test files out of production-only file findings. Knip documents production mode as excluding development and test-only inputs. The `--include` filter limits output to file and export findings, not package-unused results ([production mode](https://knip.dev/features/production-mode), [CLI arguments](https://knip.dev/reference/cli), [configuration](https://knip.dev/reference/configuration)). Vite config discovery comes from Knip's Vite plugin, which is enabled because this repo depends on Vite.

Do not run an auto-fix or delete reported files from this report alone. Knip is static analysis, not proof that a file is unreachable at runtime.

## Limits

- Keep `src/main.tsx` as the app entry. Add any other production entry if the app begins loading it outside the import graph. Knip defines entries as graph starting points ([entry files](https://knip.dev/explanations/entry-files)).
- Literal dynamic imports such as `import("./landing/PricingSection")` are visible in this repo. Knip warns that imports built from template strings can be unresolved; add known targets as entries or inspect them manually ([issue handling](https://knip.dev/guides/handling-issues)).
- Production mode intentionally ignores test-only usage. A component used only by a test may therefore appear unused for production. Check tests before removal.
- Runtime conventions, generated paths, reflection, and external consumers can hide use from a static graph. This repo's private SPA lowers the external-consumer risk, but does not remove it. Treat every finding as a review item.
- Research did not run the proposed setup. The later implementation added `frontend/knip.json` and CLI fixture tests; use the committed `check:unused` command.

## Alternatives

| Tool | Fit | Trade-off |
|---|---|---|
| [ts-prune](https://github.com/nadeesha/ts-prune) | Finds unused TypeScript exports and supports TS config and literal dynamic imports ([README](https://github.com/nadeesha/ts-prune#readme)). | Does not find unused files, so it misses the scanner's core need. Its latest tagged release found was v0.10.3 from 2021 ([releases](https://github.com/nadeesha/ts-prune/releases)); the current README says the project was resurrected, but a recent tagged release was not found. |
| [unimported](https://github.com/smeijer/unimported) | Finds files unreachable from configured entry files; this is closer than the current scanner ([README](https://github.com/smeijer/unimported#readme)). | Does not offer the same unused-export report. Its latest tagged release found was v1.31.1 from 2023 ([releases](https://github.com/smeijer/unimported/releases)). |

Knip ranks first because it covers both files and exports, provides explicit production/test scopes, and has a current release. This ranks fit and observed maintenance, not popularity or speed.

## Checks

- Read the frontend guide, package manifest, scanner, root guide, and existing research note at revision `25ba377`.
- Checked Knip's current configuration, entry-file, Vite, production-mode, CLI, and issue-handling docs, plus upstream release pages for the three tools.
- During research, did not install dependencies, run the proposed command, run cleanup, or change frontend files.
