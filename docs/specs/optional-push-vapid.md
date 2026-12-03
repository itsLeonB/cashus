# Optional Web Push

## Scope

Make Web Push optional for any environment, including PR previews. Keep in-app notifications active. Do not add VAPID format validation or a backend capability endpoint.

## Configuration

- All three `PUSH_VAPID_PUBLIC_KEY`, `PUSH_VAPID_PRIVATE_KEY`, and `PUSH_VAPID_SUBJECT` empty or absent: push is disabled. HTTP and worker processes start.
- Some but not all values present: startup fails with a clear error that does not expose values.
- All present: retain current behavior, including current format checks.
- No new feature flag or dependency.

## API contract

Keep existing authentication, session, CSRF, validation, and request shapes.

- `POST /api/v1/push/subscribe`: existing request `{ "endpoint": string, "keys": { "p256dh": string, "auth": string }, "userAgent"?: string }`. When push is enabled, keep existing success `204` with no body. When disabled, a valid authenticated request returns `503 Service Unavailable` using the existing Huma error response (`status: 503`, `title: "Service Unavailable"`, `detail: "Push notifications are disabled"`; retain standard optional Huma fields). Do not save a subscription. Keep existing auth and validation errors.
- `POST /api/v1/push/unsubscribe`: existing request `{ "endpoint": string }`. Keep existing behavior and `204` success, even when push is disabled.
- Logout keeps subscription cleanup active.
- No new routes or changed success response shapes.

## Delivery

When disabled, consume notification events successfully without network sends, subscription reads, or setting `PushedAt`. Do not retry or keep a backlog for later delivery. In-app creation, unread counts, and read operations stay active. Keep enabled delivery behavior unchanged.

## Frontend

When `VITE_VAPID_PUBLIC_KEY` is empty or absent, hide push controls and never request browser notification permission or subscribe. Retain current enabled behavior and browser support checks. No runtime backend capability discovery: deployment must omit all backend VAPID values and the frontend public key together. A stale frontend key can still show controls, but the backend rejects subscribe with 503.

## Tests and docs

Use test-first slices at these agreed seams: push config loading; authenticated subscribe HTTP response; public push delivery service; frontend push hook (including the resulting hidden controls). Cover absent/empty, partial, and complete config; disabled subscribe; unsubscribe/logout cleanup; disabled delivery without `PushedAt`; and frontend absence of a key. Update component setup docs and env examples. Do not change existing untracked preview files or inspect secrets.

## Review

Review against pre-task commit `13efca81e0c134944c46f6d713de42c3558849d9`. Implementation branch starts at fetched origin/main `59e61bb4e948d9ed7ebc7b9307df8672b711e8a7`; distinguish upstream changes from this task. Review both Standards and Spec axes and each changed component.
