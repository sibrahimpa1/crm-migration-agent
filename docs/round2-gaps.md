# Round 2 audit: gaps against the serious-system bar

Audit of Ferry after round 1 (service layer, jobs, roles, audit chain, sources, matching, cutover).
What works and stays: the mapping checks, rehearsal, sign-off on a version, batch load with
idempotent upserts, reconciliation, rollback, matching against existing HubSpot records, the
cutover delta with conflicts and write-back, the Python and browser parity test.

## Gaps

1. **State is lost on restart.** Mapping edits, owner approvals, the sign-off, match decisions and
   conflict decisions live only in the Service object. A restart of the API forgets them, while
   batches and jobs survive in SQLite. They need to be stored and replayed.
2. **Auth is a header.** Every endpoint trusts `X-User`. There are no API keys, no way to revoke
   access, and no rate limit per caller.
3. **No real migrations.** One schema list and a single version number; nothing records which
   migration ran, so a schema change can't be rolled out safely.
4. **"Cleanup" is only a word in the description.** The product is sold as migration *and* data
   cleanup, but nothing fixes dirty data before the load: double `@` in emails, phones not in
   E.164, text repeated by an old import, missing last names. The rehearsal can only report them.
5. **Cutover has no live feed.** The delta is a fixed list. A real parallel run gets change
   notifications from the source (Zoho notifications, Salesforce outbound messages, Pipedrive
   webhooks); none are accepted, signed or deduplicated.
6. **Nobody notices drift.** After the load, a missed notification or a record deleted in the
   source silently leaves HubSpot wrong. Reconciliation runs once, at the end of the load.
7. **No outbound notifications.** The team learns about a finished load, a conflict or drift only
   by opening the page; there is no Slack alert or webhook.
8. **No exports or paging.** The skip list is a CSV only in the browser; the reconciliation and the
   audit trail can't be exported, and the audit and job lists have no paging or filters.
9. **Settings accept anything.** `batch_size` can be set to 0 or 10 million; nothing checks ranges.
10. **The demo has no first-run path.** The stepper is clear to someone who knows migrations, but a
    first visitor isn't walked through what to click.

## Plan for round 2

- Platform: numbered migrations recorded in `schema_migrations`; hashed, revocable API keys with a
  rate limit per key; settings with ranges; paged and filtered lists; an operations log that the
  service replays on start, so decisions survive a restart.
- **Cleanup (smart feature):** rules in code that fix data in the export before the rehearsal, each
  change with before and after, a preview token so the approved change set is exactly what applies,
  bulk apply, and undo. The rehearsal shows what the cleanup removed.
- **Cutover watch (smart feature):** a signed source-change webhook (HMAC, time window, each event
  once) that syncs the record as a job, and a parity watch job that compares every source record
  with HubSpot after the load, finds missed changes and source deletions, and alerts once per drift
  through Slack and a signed outbound webhook. A person decides each drift: sync or archive.
- Exports: skip list, reconciliation and audit as CSV; outbound webhook deliveries in the admin.
- UI: Cleanup and Watch views, admin for keys, settings ranges, webhooks and migrations, a guided
  first run and keyboard shortcuts.
- Tests and evals for every new part: planted dirty values with their expected fixes, planted drift.
