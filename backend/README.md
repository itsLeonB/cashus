# cashback

## Optional Web Push

Copy `.env.example` for local setup. Web Push is optional in all environments,
including PR previews:

- Leave `PUSH_VAPID_PUBLIC_KEY`, `PUSH_VAPID_PRIVATE_KEY`, and
  `PUSH_VAPID_SUBJECT` empty or unset to disable push. HTTP and worker processes
  can start without these values; all other required config still applies.
- Set all three values to enable push. Use a VAPID key pair and a subject such as
  `mailto:push@example.com`. Partial config stops startup without logging values.
- Omit the frontend `VITE_VAPID_PUBLIC_KEY` when backend push is disabled. Set it
  to the backend public key when enabled. The frontend does not check backend
  capability at runtime, so deploy these values together.

In-app notifications, unread counts, and read operations stay active when push
is disabled. The worker consumes push events without sending, reading
subscriptions, or setting `PushedAt`. It does not retain these events for later
push delivery.

A valid authenticated `POST /api/v1/push/subscribe` returns `503` when disabled:

```json
{"status":503,"title":"Service Unavailable","detail":"Push notifications are disabled"}
```

Standard Huma fields may also be present. Existing auth and validation errors
still apply. No subscription is saved. With push enabled, subscribe still
returns `204` with no body. `POST /api/v1/push/unsubscribe` and logout still
remove stored subscriptions when push is disabled.