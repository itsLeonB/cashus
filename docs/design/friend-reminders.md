# Dashboard and friend reminders

Mode: Operate. Keep the current Cashus theme, type, navigation, and real data.

## Direction contract

**THESIS:** Use option C. Give reminders a separate page instead of a large section on friend detail. Keep the friend balance and transaction history easy to scan.

**OWN-WORLD:** Use current Cashus tokens and installed UI modules. Do not change the brand or add a dependency.

**STORY:** Read the balance, record a transaction, or open the reminder inbox. A split reminder asks the paying friend to record and split an expense; it does not create a debt.

**FIRST VIEWPORT:** Keep identity and the primary action in distinct, wrapping groups. Record Transaction stays primary on friend detail; New Expense stays primary on the dashboard. Place the small inbox control beside friend actions. Protect avatar size and fit the available content width, including the sidebar.

**FORM:** seed: none (pinned). User: “I choose C”. Prototype source: branch `prototype/compact-friend-inbox-options`, commit `c0f9f87`.

**FINISH:** unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance

This change extends the existing app identity. It does not create or replace a design system, or ship new raster assets. Apply the existing prototype review findings and verify the production change; do not repeat the one-shot review.

## Confirmed behavior

1. Use `/friends/:friendId/reminders` for the full reminder page, with a clear link back to the friend. Support direct links and browser Back.
2. Count received open reminders only. Keep sent reminders in the page, but out of the red badge. Hide the badge at zero; do not call the count unread.
3. Hide the inbox for anonymous friends. Do not send or fetch reminders for them. A separate triage ticket must explore the unregistered-payer case.
4. Keep unfinished description and date in memory until reload. Returning from reminders must not erase the draft or submit it. Clear it only after a successful send. Never mix drafts across friends or signed-in profiles.
5. Keep the trigger, count, query, and send flow local to the existing split reminder module. Retain validation, pending/error/retry/empty states, and successful-send invalidation. Add no repayment, dismissal, or record-and-split action that the existing production flow does not support.

## Verification

Check both routes at 320, 390, 644 × 1072, 768, 1024, and 1440 CSS pixels. Include long names, large IDR values, multiple currencies, keyboard focus, direct links, and short-height scrolling. Use mocked APIs for browser checks; do not write test data to production.

Archive all prototype options on their named branch. Remove prototype routes, controls, gates, fixtures, and the temporary config flag from the shipping branch.
