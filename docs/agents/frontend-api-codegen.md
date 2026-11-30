# Frontend API codegen

Read this when changing API types, regenerating them, or diagnosing OpenAPI drift.

## Source and commands

`backend/openapi.json` supplies the contract. `frontend/scripts/codegen-api.ts` uses `openapi-typescript` to generate `frontend/src/lib/api/schema.gen.ts` without a running backend or network access.

From `frontend/`:

- `bun run codegen:api` regenerates the types.
- `bun run codegen:api:check` generates a temporary file and compares its contents with the checked-in types. It does not depend on a clean Git worktree.

When a backend contract changes, use the root `make openapi` and `make openapi-check` targets to update and check both artifacts in order. See `backend/CLAUDE.md` for backend generation.

The generator accepts `--input=<path>` and `--output=<path>` for fixture tests. Its defaults are `../backend/openapi.json` and `src/lib/api/schema.gen.ts`, relative to `frontend/`. Read the generator and its tests before changing these options.

## Type boundary

Application code imports API types from `frontend/src/lib/api/types.ts`, not directly from the generated file. Keep that stable import path. Re-export generated schema types there when the contract covers them; keep frontend-only or client-composed types, such as `ApiError`, hand-written.

Check `types.ts` for current coverage rather than assuming that a domain still uses hand-written types. Friendships, debts, and split reminders now include generated re-exports; the original auth/profile-only scope no longer describes the file.

Form validators may enforce business rules that the wire schema cannot express. Inspect `frontend/src/lib/validations/` before replacing hand-written validation with generated code.

## History

CASH-19 first used `frontend/scripts/__fixtures__/openapi.sample.json` while CASH-18 supplied the backend document. The checked-in types later moved to the real backend contract. The sample remains a generator test fixture, not the application contract.

The original implementation did not add generated Zod validators: its form validators included rules such as future-date rejection and calendar validity. Revisit generation only when it can replace validation without losing those rules or adding a second source of truth.
