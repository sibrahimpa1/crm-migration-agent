# Ferry

Ferry moves a CRM (Zoho, Salesforce or Pipedrive) to HubSpot. You map the fields, rehearse every record without writing anything, load in batches, and can put any part of HubSpot back to an earlier moment.

**[Live demo](https://sibrahimpa1.github.io/crm-migration-agent/)**: a made-up company with a generated Zoho export, running in the browser.

![Overview: deal value before and after the move, what is ready and what needs a person](docs/screenshots/overview.png)

## What it does

- **Map.** Fields, stages and owners are lines between the two systems. Types, conversions, picklist values, required properties and overwrites are checked against the real data. A won deal can't become a lost one, and an owner without a HubSpot user needs an approver.
- **Formulas.** `IF(EMPTY(Mobile), Phone, E164(Mobile, "31"))`, checked for types and field names, with the result for real records as you type.
- **Rehearse.** Every record goes through the same conversion the load uses. What would fail, what would be cut and what can be cleaned is one worklist.
- **Golden records.** One person entered twice becomes one contact. Each property is chosen by a rule (newest, oldest, longest, main record) or picked by hand. Look-alikes wait for a person.
- **Value.** The deal total before and after, for open, won and lost deals, with a reason and the deals behind every difference: refused, moved to another stage, misread, edited since. What no reason explains is shown as not accounted for.
- **Move.** The approver signs one exact version of the mapping. The load runs in batches that can be paused and rolled back, then HubSpot is compared with the rehearsal.
- **Watch.** While both systems are in use, changes are carried over, conflicts wait for a decision, and a comparison finds what no notification reported.
- **History.** Pick a moment and a selection (objects, owner, records). Ferry shows exactly what would change, keeps what people edited in HubSpot unless you say otherwise, and the result can be undone too.
- **Lineage.** Any record shows where each value came from: source field, cleanup, conversion, merge and every write since.

| | |
|---|---|
| ![Zoho fields on one side, HubSpot properties on the other, broken lines where data would be lost](docs/screenshots/map.png) | ![Formula editor with results for real records](docs/screenshots/formula.png) |
| ![Two contacts merged into one, value by value](docs/screenshots/rehearse.png) | ![Batches crossing from Zoho to HubSpot](docs/screenshots/move.png) |
| ![Deal value flowing from Zoho stages to HubSpot stages, and why the totals differ](docs/screenshots/value.png) | ![Changes on both sides and what needs a decision](docs/screenshots/watch.png) |
| ![Putting part of HubSpot back to an earlier moment](docs/screenshots/history.png) | |

## Run it

```bash
python -m ferry demo    # one migration from start to finish in the terminal
python -m ferry eval    # planted mapping mistakes that must be caught, and the guardrails
python -m ferry site    # rebuild the page in site/
pip install -r requirements.txt && python -m pytest -q    # also needs Node.js
```

Python 3.9 or later. The core uses only the standard library.

The service:

```bash
FERRY_SERVICE=1 uvicorn ferry.api:app
docker compose up       # the same on 127.0.0.1:8003
```

`.env.example` lists every setting. `FERRY_BOOTSTRAP_ADMIN_KEY` registers the first API key; callers send `Authorization: Bearer fry_...`. The endpoints are in `ferry/api.py`.

## How it is built

| Part | Where |
|---|---|
| Mapping checks, formulas, edits | `ferry/mapping.py`, `ferry/formula.py`, `ferry/edits.py` |
| Rehearsal, cleaning, merging | `ferry/rehearse.py`, `ferry/cleanup.py`, `ferry/dedupe.py` |
| Deal value, step by step | `ferry/value.py` |
| Load, reconciliation, rollback | `ferry/migration.py`, `ferry/matching.py` |
| Both systems in use | `ferry/cutover.py`, `ferry/watch.py` |
| Lineage and going back | `ferry/history.py` |
| Source formats | `ferry/sources.py` |
| Jobs, roles, API | `ferry/service.py`, `ferry/api.py`, `ferry/platform/` |
| The page | `web/`, bundled by `ferry/sitebuild.py` |

- **Code decides, the model drafts.** A model can propose a mapping. Whether that mapping loses data is decided by code that runs over every record.
- **The rehearsal is the load.** Both use the same conversion, so a problem shows up before anything is written.
- **Every write is journaled** with the value before it. Batches are keyed on the source id, so a retry or a crash between writing and journaling never doubles a record.
- **Notifications are not trusted alone.** They must be signed, recent and new, and an older one can't overwrite a newer edit. Deletions send none, so the comparison finds them.
- **Jobs hold leases.** If the process dies, the job is taken again. Decisions are replayed on start and the audit trail is hash-chained.
- **Two engines, one answer.** The page runs its own copy of the rules in JavaScript. The tests put the same mappings, formulas, edits and a whole migration through both and compare the results.

## Limits

- The CRMs are mocked. A real migration needs adapters for the source's API and HubSpot's batch API in place of the mocks in `ferry/service.py`.
- The mapping in the demo is a sample written by hand, with mistakes left in on purpose. `ferry/live.py` can ask Claude for one (`FERRY_LIVE=1` and an API key); that path has no test against the real API.
- One process per migration, on SQLite.
- Value assumes one currency.
- Companies, contacts and deals only. Notes, activities, attachments and custom objects are not moved.
- The demo page keeps nothing. Reloading starts over.

## License

[MIT](LICENSE). The page includes Manrope (OFL) and Lucide icons (ISC); their licences are in `web/vendor/`. All companies, people and records are made up.
