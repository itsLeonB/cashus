# Cashus

**Split Expenses, Track Debts, Never Forget.**

Cashus is a modern web application designed to make financial interactions with friends effortless. Whether it's a dinner out, a shared vacation, or monthly rent, Cashus helps you track who owes what with clarity and ease.

## Key Features

- **Expense Splitting**: Quickly record and split bills between multiple friends.
- **Debt Tracking**: Keep a clear overview of your net balances with everyone.
- **Friend Management**: Easily add people and manage your financial relationships.
- **Real-time Notifications**: Stay updated on new expenses and requests.
- **Premium Design**: A beautiful, responsive interface that works on all devices.

## Tech Stack

- **Frontend**: React 19, Vite, Tailwind CSS
- **UI Components**: Radix UI, Lucide Icons
- **State Management**: TanStack Query (React Query)
- **Backend**: Type-safe API integrations
- **Tooling**: Bun

## Getting Started

### Prerequisites

- [Bun](https://bun.sh) installed on your machine.

### Installation

1. Clone the repository:

   ```bash
   git clone <repository-url>
   cd cashus-redesign
   ```

2. Install dependencies:

   ```bash
   bun install
   ```

3. Start the development server:

   ```bash
   bun dev
   ```

## Development and Building

- `bun dev`: Start development server
- `bun run build`: Create production build
- `bun lint`: Run oxlint for code quality
- `bun preview`: Preview the production build locally

## Browser testing

Run Playwright from `frontend/`. Tests need no backend or production credentials.

1. Run `bun install --frozen-lockfile`
2. Install the matching browser: `bunx playwright install --with-deps chromium`
3. Run all browser checks: `bun run test:browser`

For one suite, run `bun run test:browser split-reminders.pw.ts`. Run `bun run typecheck` for app and browser TypeScript plus browser safety lint. Run `bun run lint:browser` for browser lint alone.

Bun keeps unit and component tests: run `bun test`. Browser files use `.pw.ts`, which Bun does not discover. Browser fixtures mock HTTP, push and time boundaries, not app internals. They ignore local env files and exported Vite values, reject unknown API calls, and block external network access.

Open `playwright-report/index.html` after a run, or run `bunx playwright show-report`. Failed tests save screenshots and traces in `test-results/`. Open a trace with `bunx playwright show-trace test-results/<failed_test>/trace.zip`. Missing Chromium fails the command; tests never skip browser coverage.

Use `make check CHECK_ARGS="--scope frontend --all"` from the repo root for the shared full local/CI check plan. For retained cases, read the [browser coverage checklist](docs/browser-coverage.md).

## License

GNU Affero General Public License v3.0 (AGPL-3.0) — see the repository root [LICENSE](../LICENSE).
