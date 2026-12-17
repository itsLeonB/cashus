# Split reminders API

[CASH-29](https://youtrack.rleonb.com/issue/CASH-29) implements the registered-friend part of the approved target contract at revision `d439380`. Private anonymous reminders, notifications and Add bill remain separate work. Keep the CASH-46 anonymous chat preview, sharing and copy flow unchanged; it makes no reminder API calls.

## Routes

Use `/api/v1` and the existing response envelopes and error bodies. All routes require authentication. `Reminder` below denotes response data.

| Method and path | Body | Success |
| --- | --- | --- |
| `POST /friendships/{friendshipID}/split-reminders` | `{description, mealDate}` | 201 `Reminder` |
| `GET /friendships/{friendshipID}/split-reminders` | None | 200 `Reminder[]`, newest first by creation time, then descending ID; `[]` if empty |
| `GET /split-reminders/{reminderID}` | None | 200 `Reminder` |
| `DELETE /split-reminders/{reminderID}` | None | 204, no body |

`Reminder` contains only `id`, `friendshipId`, `senderProfileId`, `recipientProfileId`, `description`, `mealDate`, `createdAt` and `updatedAt`. IDs are UUIDs. The recipient is the friend who paid. The server derives both participants from the signed-in user and friendship.

## Creation and access

- Trim and collapse Unicode whitespace. Require 1–200 Unicode characters after normalization. No amount.
- Require a non-null `mealDate` on new sends: RFC3339 with an explicit timezone, normalized to UTC microseconds, UTC years 0001–9999. Reject date-only strings. The real-friend form defaults to today and sends local midnight as an ISO timestamp. Render in local time. Existing undated reminders return `null`; do not invent dates.
- Keep the creation-only duplicate check: same ordered sender and recipient, lowercase normalized description and equal meal instant. Return 409 on a match. Different meals on the same day can coexist. No replay key or new uniqueness constraint.
- Either participant in an active real friendship can read or delete outstanding reminders. Check access for every operation. Keep anonymous sends at 409 until the private-reminder feature ships.
- Exclude all legacy terminal records from lists, retrieval and deletion. Keep outstanding records and profile-merge behavior intact. Profile merging is not friendship removal.

## Mark as done

Confirm with: “This removes the reminder for both of you. You can’t undo this.” Cancel leaves it unchanged. Confirm permanently deletes the record for both participants. A repeated or concurrent losing delete returns 404. Stale links show an unavailable state.

Create and delete must not change drafts, expenses, debts or balances. Do not emit a deletion event or outcome notification. Provide no reminder routes for editing, cancellation, decline, history, drafts or expense association. An empty list makes no claim about balances.

If a friendship block or removal action exists, delete outstanding reminders in both directions in that transaction and serialize with creation. Do not add a friendship feature or treat profile merging as removal.

## Errors

- 401: no valid session.
- 404: unknown or deleted resource, outsider, inactive friendship or inaccessible reminder.
- 409: matching reminder on creation, or anonymous send while private reminders remain out of scope.
- 422: invalid UUID, blank or oversized description, or missing, null or invalid meal timestamp on creation.
- 500: unexpected server failure.

## Compatibility and rollout

Update server DTOs, generated OpenAPI, frontend generated types and all client consumers together. Deploy the server before or with the client: the client must not call DELETE before the server supports it. An old client that omits the date receives 422 and must update.

Remove `status`, `closedAt` and `expenseId` from the public response and client. Retain the database columns and the OPEN filter for compatibility, so terminal records cannot appear as outstanding. Do not run a destructive data migration in CASH-29. Check legacy terminal rows and review any later column or data removal separately.

## Verification

Use HTTP integration tests for creation, reload, dates, duplicates, authorization, concurrent deletion and unchanged finances. Use browser tests for date defaults, keyboard confirmation, cancellation, removal from both views and the existing CASH-46 share/copy flow. No new dependencies.
