# Ferry: a Zoho to HubSpot migration you can rehearse and undo

Ferry moves a CRM from Zoho to HubSpot without losing data. Claude reads the Zoho export and HubSpot's schema and proposes the whole mapping: fields, transforms, picklist values, deal stages and owners. Code then checks every line of it. Types must fit, amounts and dates need the right conversion, every picklist value used in the data needs a valid option, required HubSpot properties must be filled, and no two fields may overwrite each other. Won deals stay won and lost stay lost, and owners match by exact email only. The whole move is then rehearsed record by record, with nothing written. The approver signs off one exact version of the mapping. The load runs in batches with idempotent upserts and a journal. Afterwards it is reconciled against the rehearsal, and any batch can be rolled back.

**Live demo: https://sibrahimpa1.github.io/crm-migration-agent/**

The demo is a made-up company, Brightwater Tools, with a generated Zoho export that has the problems real exports have: amounts in German number format, day-first dates, invalid and duplicate emails, deals with no close date, overlong job titles and owners who have left. Switch between Nina (RevOps, runs the migration) and Omar (Head of Sales, approves) at the top right. You can:
- click a field on the mapping canvas to see where it goes, its issues, and real records before and after;
- apply the suggested fixes, or change the target, transform or picklist values yourself, and watch the checks and the rehearsal update;
- map stages and owners; as Omar, approve who takes over a departed owner's records;
- run the rehearsal, fill empty close dates with a default, and download the list of records that would still fail;
- sign off as Omar, then load: see the retry after a rate limit, a record HubSpot rejects, the reconciliation that catches it, and roll a batch back.

![The mapping canvas: Zoho fields wired to HubSpot properties, with the inspector showing a blocked mapping and its fix](docs/screenshots/mapping.png)

## What it does

- **The mapping is checked, not trusted.** Each field is checked for type compatibility and the transform it needs (European amounts to numbers, day-first dates to ISO, URLs to domains). Every picklist value used in the data must have a valid option, with record counts for the ones that don't. Required properties must be mapped or given a default, and two fields may not write to one property. Semantic mistakes are caught too: lead source mapped to lead status is blocked, with the right property suggested.
- **Stages keep their meaning.** Won stays won and lost stays lost, by probability, and open stages keep their order.
- **Owners by exact email.** A similar-looking name is not a match. Anyone without a HubSpot user needs a replacement that the approver chooses.
- **A full rehearsal.** Every record is converted exactly as the load would send it. Problems are grouped by kind with counts and examples: required values missing, invalid emails (imported without one and not deduplicated), duplicates merged by email, text that would be cut, links to accounts that aren't in the export.
- **Sign-off on an exact version.** The approver signs a hash of the mapping. Any change withdraws it, so what loads is always what was approved. Records that would fail stop the load until someone acknowledges them, and they are kept as a downloadable list.
- **A load you can trust.** Companies load first, then contacts and deals, in batches. Upserts are keyed on the Zoho id, so retries after a rate limit never double a record. Every write is journaled.
- **Reconcile and roll back.** What HubSpot holds is compared, field by field, with what the rehearsal expected; this catches the record HubSpot rejected after a clean rehearsal. Any batch can be rolled back (created records deleted, updated ones restored), but not while later batches link to it.

## Run it

```bash
python -m ferry demo    # Claude's mapping checked, the fixes, sign-off, rehearsal, load, reconcile, rollback, evals
python -m ferry eval    # planted mapping mistakes that must be caught, and the migration's guardrails
python -m ferry site    # rebuild the live demo
pip install -r requirements.txt && python -m pytest -q
```

Python 3.9+ with the standard library. The tests also use Node.js, to check that the browser's copy of the checks and the rehearsal gives the same answers as Python. No API key is needed: Claude's mapping is recorded in `ferry/recorded.json`. With `FERRY_LIVE=1` and `ANTHROPIC_API_KEY`, `ferry/live.py` asks Claude for the same JSON (schema in `ferry/schema.json`) from the export's fields, sample values and HubSpot's schema. For a real migration, replace the generated export with the Zoho CRM API, and `MockHubSpot` with HubSpot's batch upsert API (see `.env.example`).

## How it works

| Part | File | What it decides |
|---|---|---|
| Data | `ferry/data.py` | The Zoho export (generated, with real-world problems), HubSpot's schema, pipeline and users |
| Mapping checks | `ferry/mapping.py` | Transforms, type and target checks, picklist coverage, required properties, overwrites, stage meaning, owner matching |
| Rehearsal | `ferry/rehearse.py` | Every record converted as the load would send it, with problems, merges and missing links |
| Migration | `ferry/migration.py` | Roles, sign-off on a mapping version, the batch load with retries, the journal, reconciliation and rollback against a mock HubSpot |
| Evals | `ferry/evals.py` | Mapping mistakes planted in the recorded output, each of which must be caught, and the guardrails end to end |
| Browser engine | `web/engine.js` | The checks and rehearsal in the page; `tests/test_parity.py` requires the same results as Python |

## Design choices

- **Code decides, Claude drafts.** Claude is good at reading two schemas and proposing a mapping. Whether a mapping loses data, changes meaning or breaks a record is decided by code that runs against every record.
- **The mapping is the main screen.** People who run migrations think in "this field goes there", so the first view is a canvas of wires between the two systems. A wire turns red where something would break, and the fix sits next to it.
- **Rehearse before you write.** The dry run uses the same code as the load. A migration problem should show up in the rehearsal, not in the CRM.
- **Make it undoable.** Every write is keyed and journaled, so a retry is safe and a batch can be taken back.

## Screenshots

| | |
|---|---|
| ![Deal stages and record owners, with the approver's decisions](docs/screenshots/stages-owners.png) | ![The rehearsal: every record through the mapping, problems grouped](docs/screenshots/rehearsal.png) |
| ![Sign-off on an exact mapping version](docs/screenshots/signoff.png) | ![The load in batches with retry, a rejected record and rollback](docs/screenshots/load.png) |

## License

MIT, see [LICENSE](LICENSE). All companies, people and records are made up.
