# Ferry: CRM data migration and cleanup you can rehearse and undo

Ferry moves a CRM (Zoho, Salesforce or Pipedrive) to HubSpot without losing data. Claude reads the export and HubSpot's schema and proposes the whole mapping: fields, transforms, picklist values, deal stages and owners. Code then checks every line of it. Types must fit, amounts and dates need the right conversion, every picklist value used in the data needs a valid option, required HubSpot properties must be filled, and no two fields may overwrite each other. Won deals stay won and lost stay lost, and owners match by exact email only. The whole move is then rehearsed record by record, with nothing written. The approver signs off one exact version of the mapping. The load runs in batches with idempotent upserts and a journal. Afterwards it is reconciled against the rehearsal, and any batch can be rolled back. Records HubSpot already has are matched instead of doubled, and during cutover the changes made on both sides are carried over, with conflicts decided by a person and new HubSpot records written back to the old CRM. Before the move, rules in code clean the export (doubled @ in emails, phones not in E.164, text an old import repeated) from a preview a person applies and can undo. After it, the source's signed change notifications keep HubSpot current, and an hourly parity watch finds what no notification reported (a missed change, a deletion) and alerts once.

**Live demo: https://sibrahimpa1.github.io/crm-migration-agent/**

The demo is a made-up company, Brightwater Tools, with a generated Zoho export that has the problems real exports have: amounts in German number format, day-first dates, invalid and duplicate emails, deals with no close date, overlong job titles and owners who have left. Switch between Nina (RevOps, runs the migration) and Omar (Head of Sales, approves) at the top right. You can:
- click a field on the mapping canvas to see where it goes, its issues, and real records before and after;
- apply the suggested fixes, or change the target, transform or picklist values yourself, and watch the checks and the rehearsal update;
- map stages and owners; as Omar, approve who takes over a departed owner's records;
- under Clean, pick the cleanup rules, see every value before and after and what it does to the rehearsal, apply the preview as Nina and undo it;
- run the rehearsal, fill empty close dates with a default, and download the list of records that would still fail;
- sign off as Omar, then load: see the retry after a rate limit, a record HubSpot rejects, the reconciliation that catches it, and roll a batch back;
- under Sources, see the same records as Zoho, Salesforce and Pipedrive export them, and what Salesforce had already lost;
- under Matches, see the companies and contacts HubSpot already had, matched by domain and email, and the likely matches a person decided;
- under Cutover, see the delta after the freeze: a conflict decided, a HubSpot-only edit kept, and records written back to Zoho, one refused;
- under Watch, see the parallel run: signed notifications from Zoho applied once (a redelivery ignored, a forged one refused), the parity runs, two drifts found without a notification and how they were decided, the Slack alerts and the signed webhooks;
- under Admin, see the background jobs and their retries, the error queue, who may do what, API keys, settings with their allowed ranges and the hash-chained audit trail.

The first visit starts a five-step guided tour (the Tour button replays it); `?` lists the keyboard shortcuts.

![The mapping canvas: Zoho fields wired to HubSpot properties, with the inspector showing a blocked mapping and its fix](docs/screenshots/mapping.png)

## What it does

- **The mapping is checked, not trusted.** Each field is checked for type compatibility and the transform it needs (European amounts to numbers, day-first dates to ISO, URLs to domains). Every picklist value used in the data must have a valid option, with record counts for the ones that don't. Required properties must be mapped or given a default, and two fields may not write to one property. Semantic mistakes are caught too: lead source mapped to lead status is blocked, with the right property suggested.
- **Stages keep their meaning.** Won stays won and lost stays lost, by probability, and open stages keep their order.
- **Owners by exact email.** A similar-looking name is not a match. Anyone without a HubSpot user needs a replacement that the approver chooses.
- **A full rehearsal.** Every record is converted exactly as the load would send it. Problems are grouped by kind with counts and examples: required values missing, invalid emails (imported without one and not deduplicated), duplicates merged by email, text that would be cut, links to accounts that aren't in the export.
- **Sign-off on an exact version.** The approver signs a hash of the mapping. Any change withdraws it, so what loads is always what was approved. Records that would fail stop the load until someone acknowledges them, and they are kept as a downloadable list.
- **A load you can trust.** Companies load first, then contacts and deals, in batches. Upserts are keyed on the Zoho id, so retries after a rate limit never double a record. Every write is journaled.
- **Reconcile and roll back.** What HubSpot holds is compared, field by field, with what the rehearsal expected; this catches the record HubSpot rejected after a clean rehearsal. Any batch can be rolled back (created records deleted, updated ones restored), but not while later batches link to it.

## Formulas, golden records and going back

- **Formulas.** A property can take a formula over the source fields, like `IF(EMPTY(Mobile), Phone, E164(Mobile, "31"))`. Types and field names are checked before any record is read, a trial shows the result for every record, and a formula can't loop or grow without bound (`ferry/formula.py`).
- **Golden records.** Contacts that share an email become one, and every property is chosen by a rule (newest, oldest, longest, main record) or picked by hand, so what only the second record held is kept. Look-alikes wait for a person (`ferry/dedupe.py`).
- **Lineage and going back.** `GET /api/records/{obj}/{id}` shows where each value came from: source field, cleanup, transform, merge and every write since. `POST /api/history/preview` works out how to put some or all records back to any point in the journal, keeping what people changed in HubSpot; `/restore` runs exactly that preview, and can itself be taken back (`ferry/history.py`).

## Cleanup before the move

Each rule in `ferry/cleanup.py` proposes changes with the record, field, value before and after, and why: a doubled @ in an email, an email with capitals or spaces, a phone that has a country code but isn't in E.164 (a "(0)" trunk zero is dropped), and a description or title an old import repeated. A last name read from a first.last@ email is only *suggested* and is off by default. The preview carries a token, a hash of exactly those changes; applying a stale token is refused, so what was reviewed is what is written. The cleaned export is what the rehearsal and the load read, and the preview shows the rehearsal before and after. A cleanup withdraws an existing sign-off, can be undone (newest first) until the load starts, and is refused after it. `python -m ferry eval` includes planted dirty values with the one right fix and clean values the rules must leave alone.

## Cutover watch

During the parallel run the source posts each change to `POST /api/webhooks/source` with `X-Ferry-Signature: t=<unix time>,v1=<HMAC-SHA256 of "t.body">`. A notification is accepted only with a valid signature, inside five minutes, and once per event id (a redelivery returns the first job); it is applied as a job through the signed-off mapping. Notifications get lost, and a deletion sends none, so the parity watch (`watch.parity`, one job per hour slot) converts every source record through the mapping and compares it with HubSpot. Differences known when the cutover is done (records the load skipped, merged duplicates, HubSpot edits kept on purpose) are the baseline; anything else is drift. Each drift is alerted once, to Slack and as a signed `drift.detected` webhook, and waits for the Operator: sync it, archive the HubSpot record, or accept it into the baseline. `cleanup.applied`, `load.completed` and `conflict.opened` go out the same way.

## Run it

```bash
python -m ferry demo    # Claude's mapping checked, the fixes, sign-off, rehearsal, load, reconcile, rollback, evals
python -m ferry eval    # planted mapping mistakes that must be caught, and the migration's guardrails
python -m ferry site    # rebuild the live demo
pip install -r requirements.txt && python -m pytest -q
```

Python 3.9+ with the standard library. The tests also use Node.js, to check that the browser's copy of the checks and the rehearsal gives the same answers as Python. No API key is needed: Claude's mapping is recorded in `ferry/recorded.json`. With `FERRY_LIVE=1` and `ANTHROPIC_API_KEY`, `ferry/live.py` asks Claude for the same JSON (schema in `ferry/schema.json`) from the export's fields, sample values and HubSpot's schema. For a real migration, replace the adapter mocks in `ferry/service.py` with the source's API and HubSpot's batch upsert API; the variables each needs are in `.env.example` and on the Admin page.

## Sources

| Source | API | What Ferry handles |
|---|---|---|
| Zoho CRM | v2 records API | Amounts in the user's locale (German ones too), day-first dates, owners by user id |
| Salesforce | SOQL over Account, Contact, Opportunity | 18-character ids, ISO dates, numbers as numbers; long titles were already cut at 128 characters and malformed emails never saved |
| Pipedrive | `/organizations`, `/persons`, `/deals` | Emails and phones as lists, custom fields as hashed keys with option ids, numbered stages with won and lost as a status |

Every source is turned into one record shape before the mapping, so the checks, rehearsal and load are the same code for all three. A test moves every record from each source and requires the same HubSpot records; the only differences allowed are the ones the source made itself, and they are listed.

## Records HubSpot already has

Before the load, every company is matched against HubSpot by domain (lower-case, `www.` dropped) and every contact by email. An exact match updates the HubSpot record instead of creating a second one. A likely match (same name and city with another domain, same name at the same company with another address, same name and no email) waits for the Operator or Approver to merge or keep separate, and the load won't start while one is open. A match is applied by stamping the source id on the HubSpot record, so the upsert keyed on that id updates it; fields the source has win, fields only HubSpot has (lifecycle stage, lead status) are kept.

## Cutover

Between the load and switching the old CRM off, both sides change. The delta run converts every source change after the freeze snapshot through the same signed-off mapping and upserts it on the same key. A field changed on both sides is a conflict and waits for the Operator; a field only HubSpot changed is kept. Records created in HubSpot are written back to the source through the mapping run backwards, so calling the cutover off loses nothing; one the source would refuse (no last name) goes to the error queue instead.

## The service

`FERRY_SERVICE=1` runs the migration as a FastAPI service with a SQLite store (`FERRY_DB`, numbered migrations recorded in `schema_migrations`), background jobs and roles. Every decision (mapping edits, owner approvals, the sign-off, match and conflict decisions) is written to an operations log and replayed on start, and every write to HubSpot is journaled with the value before it, so a restart forgets nothing and a batch can still be rolled back. A job holds a lease: if the process dies in the middle, the job is taken again, and a batch that was written but not yet journaled still knows which records it created. Run one process per migration. Extract, rehearse, match, every load batch, the delta and each write-back are jobs with idempotency keys: the load is a chain of batch jobs keyed by mapping version and batch number, companies first, so a batch retried after a rate limit writes nothing twice. Failures retry with backoff; a job that can't succeed goes to the error queue for the Admin. Every action and every refusal is in a hash-chained audit trail, and logs are structured JSON.

| Role | Edit mapping, clean, run, cut over, watch, decide drift | Decide matches, roll back | Sign off, approve owners | Error queue, settings, API keys | Exports | Read |
|---|---|---|---|---|---|---|
| Operator | yes | yes | | | yes | yes |
| Approver | | yes | yes | | yes | yes |
| Admin | | | | yes | yes | yes |
| Viewer | | | | | | yes |

| Endpoint | What it does |
|---|---|
| `POST /api/extract`, `/api/rehearse`, `/api/matches/run` | Queue the extract, the rehearsal, the matching |
| `POST /api/mapping/fixes/{label}`, `/api/owners/{id}/approve`, `/api/mapping/sign-off` | Change, approve and sign off the mapping |
| `POST /api/matches/{record}/{merge,separate}` | Decide a likely match |
| `POST /api/load`, `/api/load/{pause,resume}`, `/api/batches/{n}/rollback` | Start, pause and resume the load, roll a batch back |
| `POST /api/cutover/delta`, `/api/cutover/conflicts/{key}/{source,hubspot}` | Run the delta, decide a conflict |
| `GET /api/state`, `/api/reconcile`, `/api/audit`, `/api/logs`, `/api/status` | State, reconciliation, audit trail, logs, jobs and integrations |
| `GET /api/live`, `/api/ready`, `/api/health` | Without a key: the process answers, it can take work, the schema version |
| `GET /api/errors`, `POST /api/errors/{job}/{retry,drop}`, `GET /api/settings`, `PUT /api/settings/{key}` | Error queue and settings, each with its allowed range (batch size 1 to 100, HubSpot's batch limit) |
| `GET /api/cleanup/preview?rules=`, `POST /api/cleanup/apply`, `/api/cleanup/{n}/undo` | Preview with its token, apply that preview, undo |
| `POST /api/webhooks/source`, `/api/watch/run`, `/api/watch/drift/{key}/{sync,archive,accept}`, `GET /api/watch` | Signed source notifications, the parity watch, drift decisions |
| `GET /api/exports/{skip,reconcile,audit,cleanup}.csv`, `GET /api/audit?action=&offset=&limit=`, `GET /api/jobs?status=` | Exports, paged and filtered lists |
| `GET`, `POST /api/keys`, `DELETE /api/keys/{id}` | API keys (Admin) |

Callers send `Authorization: Bearer fry_...`. A key is shown once; only its SHA-256 is stored, it can be revoked, and each key has its own rate limit (a token bucket, `rate_limit_per_minute`, then 429 with Retry-After). `FERRY_BOOTSTRAP_ADMIN_KEY` registers the first Admin key. The `X-User` header is accepted only with `FERRY_TRUST_X_USER=1`, behind your own SSO proxy. Outbound webhooks are signed only when `FERRY_WEBHOOK_SECRET` is set and posted only with `FERRY_WEBHOOK_LIVE=1`; the host must resolve to public addresses, the connection goes to the address that was checked, and redirects are refused. Exports are written so that a spreadsheet can't run a cell as a formula.

```bash
pip install -r requirements.txt
FERRY_SERVICE=1 uvicorn ferry.api:app --reload
docker compose up    # the same, on 127.0.0.1:8003, not as root, on a read-only file system
```

## How it works

| Part | File | What it decides |
|---|---|---|
| Data | `ferry/data.py` | The Zoho export (generated, with real-world problems), HubSpot's schema, pipeline and users |
| Mapping checks | `ferry/mapping.py` | Transforms, type and target checks, picklist coverage, required properties, overwrites, stage meaning, owner matching |
| Rehearsal | `ferry/rehearse.py` | Every record converted as the load would send it, with problems, merges and missing links |
| Migration | `ferry/migration.py` | Roles, sign-off on a mapping version, the batch load with retries, the journal, reconciliation and rollback against a mock HubSpot |
| Sources | `ferry/sources.py` | Zoho, Salesforce and Pipedrive exports in their own shapes, turned into one record shape |
| Matching | `ferry/matching.py` | Records HubSpot already has: exact and likely matches, survivorship |
| Cutover | `ferry/cutover.py` | The delta after the freeze, conflicts, HubSpot-only edits, write-back to the source |
| Cleanup | `ferry/cleanup.py` | Rules that fix the export, the preview token, apply and undo |
| Watch | `ferry/watch.py` | The source as it is now, the parity diff, the baseline and drift |
| Service | `ferry/service.py`, `ferry/api.py` | Jobs, retries, error queue, roles, audit trail and the HTTP API |
| Platform | `ferry/platform/` | Store with migrations and the operations log, jobs, roles, API keys, rate limits, signed webhooks, audit chain, structured logs and adapter mocks |
| Evals | `ferry/evals.py` | Mapping mistakes planted in the recorded output, each of which must be caught, and the guardrails end to end |
| Browser engine | `web/engine.js` | The checks and rehearsal in the page; `tests/test_parity.py` requires the same results as Python |

## Design choices

- **Code decides, Claude drafts.** Claude is good at reading two schemas and proposing a mapping. Whether a mapping loses data, changes meaning or breaks a record is decided by code that runs against every record.
- **The mapping is the main screen.** People who run migrations think in "this field goes there", so the first view is a canvas of wires between the two systems. A wire turns red where something would break, and the fix sits next to it.
- **Rehearse before you write.** The dry run uses the same code as the load. A migration problem should show up in the rehearsal, not in the CRM.
- **Make it undoable.** Every write is keyed and journaled, so a retry is safe and a batch can be taken back. A cleanup is a version that can be undone too.
- **Don't trust the notifications alone.** Change notifications are fast but get lost, and deletions send none, so a slower parity check compares everything and only alerts on what is new.

## Screenshots

| | |
|---|---|
| ![Deal stages and record owners, with the approver's decisions](docs/screenshots/stages-owners.png) | ![The rehearsal: every record through the mapping, problems grouped](docs/screenshots/rehearsal.png) |
| ![Sign-off on an exact mapping version](docs/screenshots/signoff.png) | ![The load in batches with retry, a rejected record and rollback](docs/screenshots/load.png) |
| ![Sources: Zoho, Salesforce and Pipedrive in one record shape](docs/screenshots/sources.png) | ![Records HubSpot already has, matched and decided](docs/screenshots/matches.png) |
| ![Cutover: the delta, a conflict and write-back](docs/screenshots/cutover.png) | ![Admin: jobs, roles, integrations and the audit trail](docs/screenshots/admin.png) |
| ![Clean: rules, every value before and after, and the effect on the rehearsal](docs/screenshots/clean.png) | ![Watch: signed notifications, parity runs and drift decided](docs/screenshots/watch.png) |

## License

MIT, see [LICENSE](LICENSE). All companies, people and records are made up.
