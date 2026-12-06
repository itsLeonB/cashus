# Frontend agent guide

Cashus is an expense-splitting and debt-tracking app. This directory holds its frontend SPA.

## Tech Stack

- **Runtime/Package Manager**: Bun
- **Framework**: React 19 + Vite 7
- **Language**: TypeScript (strict null checks off)
- **Styling**: Tailwind CSS + shadcn/ui (Radix primitives). Check `package.json` for installed versions.
- **State/Data**: TanStack Query (React Query) v5
- **Routing**: React Router v6
- **Validation**: Zod v4
- **Linting**: oxlint (typescript, react, unicorn, oxc plugins)
- **Deployment**: Vercel

## Commands and verification

Run commands from `frontend/`:

- `bun dev` — dev server.
- `bun lint` and `bun test` — required before completion. Tests use Bun directly; no package script is needed.
- `bun run build` — required when the change can affect the production build.

Browser checks use Playwright's matching Chromium, not system Chrome or `CHROME_BIN`. Install it with `bunx playwright install --with-deps chromium`; a missing browser must fail.

- `bun run typecheck` checks app source, browser tests and fixtures, then browser safety lint. Bun runs unit/component tests separately.
- `bun run lint:browser` checks browser files, including explicit `any` and unsafe JSON access.
- `bun run test:browser` runs browser checks; pass a filename for one suite.

Keep browser specs in `browser/` with the `.pw.ts` suffix so `bun test` does not discover them. Keep HTTP mocks at the network boundary; reject unknown API calls. Use only the isolated test Vite servers in `browser/fixtures.ts`, which ignore local env files and exported Vite values. Read [browser testing](README.md#browser-testing) for report paths and the coverage checklist.

## Project Structure

```
src/
├── config/config.ts    # Single source for all environment variables
├── components/         # Reusable components
│   └── ui/             # shadcn/ui primitives
├── contexts/           # React context providers (AuthContext)
├── hooks/              # Custom hooks (useApi.ts is the main data layer)
├── layouts/            # Page layout shells
├── lib/
│   ├── api/            # API client, endpoint functions, types
│   ├── validations/    # Zod schemas
│   ├── flags.ts        # Feature flags
│   ├── constants.ts    # App-wide constants
│   └── queryKeys.ts    # TanStack Query key registry
├── pages/              # Route-level page components
│   ├── auth/           # Login, register, forgot/reset password
│   └── landing/        # Marketing/landing pages
└── utils/              # Pure utility functions
```

## Conventions

### Environment Variables

All `import.meta.env` access MUST go through `src/config/config.ts`. No other file should reference `import.meta.env` directly. Consumers import the config object:

```ts
import config from "@/config/config";
```

### Imports

- Use `@/` path alias (maps to `src/`).
- Use named imports from `react` — never `import * as React` (convention; not currently lint-enforced — oxlint's `import/no-namespace` can't be scoped to just `react` and would false-positive on shadcn's `import * as XPrimitive from "@radix-ui/..."`).
- Group: external packages → `@/` internal → relative.

### Components

- Pages are default-exported from `src/pages/`.
- Reusable UI uses shadcn/ui conventions (`components/ui/`).
- Props should be read-only (convention; not currently lint-enforced — oxlint has no `sonarjs/prefer-read-only-props` equivalent).

### Data Fetching

- All API functions live in `src/lib/api/` and use the shared `apiClient` from `client.ts`.
- Hooks wrapping queries/mutations live in `src/hooks/useApi.ts`.
- Query keys are centralized in `src/lib/queryKeys.ts`.

### Styling

- Tailwind utility classes. No CSS modules.
- CSS variables for theming (defined in `src/index.css`).
- `class-variance-authority` for component variants.
- `tailwind-merge` + `clsx` via the `cn()` helper in `src/lib/utils.ts`.

### Error Handling

- API errors are typed as `ApiError` (from `src/lib/api/types`).
- Mutations use `onError` callbacks with toast notifications.

### Forms

- Controlled components with `useState`.
- Zod schemas in `src/lib/validations/` for complex validation.
- Native HTML validation attributes (`required`, `type="email"`) for simple cases.

### Feature Flags

- Flagsmith for runtime flags.
- Build-time flags via `src/lib/flags.ts` (reads from config).

### API codegen

When changing API types, regenerating them, or diagnosing OpenAPI drift, read [the codegen guide](../docs/agents/frontend-api-codegen.md). It covers the contract source, commands, stable type imports, validation boundaries, and fixture history.
