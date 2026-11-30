# Code tools

Read this before code work in either component. Discover tools exposed by the current runtime; names below refer to Serena when available.

## Read and edit

Prefer semantic tools for code:

| Task | Serena tool |
| --- | --- |
| File structure | `get_symbols_overview` |
| Symbol body | `find_symbol` with `include_body=true` |
| Callers | `find_referencing_symbols` |
| Symbol edit | `replace_symbol_body` |
| Insert near a symbol | `insert_before_symbol` / `insert_after_symbol` |
| Targeted text edit | `replace_content` |
| Rename or move | `rename` / `move` |

Before an edit, inspect the file's symbols once per session and read the affected bodies. Check callers when behavior changes. Use tools the runtime actually offers; if a semantic tool is absent or fails, use direct read, search, and edit tools instead.

Direct tools also fit repository-wide discovery, a few-line lookup, a required whole-file read, generated files, and non-code files. Tool choice never bypasses access controls.

## Dependency checks

When Graphify is available, use it to find owning files, dependencies, tests, and prior decisions before editing. Otherwise inspect symbols, callers, and tests through Serena or repository search. Graph results can become stale after edits; verify changed behavior against current source and tests.

## Component scope

Keep file paths prefixed with the owning component (`frontend/` or `backend/`). Run shell commands with an explicit component directory. These rules also apply inside a worktree, which still contains both components. Scope saved notes to the component's paths.
