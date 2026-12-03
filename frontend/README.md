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

### Optional Web Push

Copy `.env.example` to `.env` for local setup. Web Push is optional in all environments, including PR previews. In-app notifications stay active without it.

- To disable push, leave `VITE_VAPID_PUBLIC_KEY` empty or omit it. Also leave all three backend values empty or absent: `PUSH_VAPID_PUBLIC_KEY`, `PUSH_VAPID_PRIVATE_KEY`, and `PUSH_VAPID_SUBJECT`.
- To enable push, set the frontend public key to the backend public key and set all three backend values. The backend rejects partial configuration at startup.

Vite reads the public key at build time. Rebuild after a change. With no key, the profile hides push controls and the app does not request notification permission or subscribe. With a key, existing browser support checks still apply. The app does not query the backend for push support. A stale frontend key can show controls while backend push is disabled; subscribe then returns `503 Service Unavailable`.

## Development and Building

- `bun dev`: Start development server
- `bun build`: Create production build
- `bun lint`: Run oxlint for code quality
- `bun preview`: Preview the production build locally

## License

GNU Affero General Public License v3.0 (AGPL-3.0) — see the repository root [LICENSE](../LICENSE).
