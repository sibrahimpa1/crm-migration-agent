"""Live mode: Claude proposes the mapping from the export's fields, sample values and HubSpot's
schema, in the same JSON as sample_mapping.json. Every check after this stays the same."""
import json
import os
from pathlib import Path

from .data import EXPORT, HUBSPOT, HUBSPOT_OWNERS, PIPELINE, ZOHO_FIELDS, ZOHO_OWNERS, ZOHO_STAGES

MODEL = "claude-opus-5-5"


def propose():  # pragma: no cover - needs an API key
    if os.environ.get("FERRY_LIVE") != "1":
        return json.loads((Path(__file__).parent / "sample_mapping.json").read_text())
    import anthropic
    samples = {o: rows[:3] for o, rows in EXPORT.items()}
    schema = json.loads((Path(__file__).parent / "schema.json").read_text())
    msg = anthropic.Anthropic().beta.messages.create(
        model=MODEL, max_tokens=6000, betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        output_config={"effort": "high", "format": {"type": "json_schema", "schema": schema}},
        system="Map a Zoho CRM export onto HubSpot. Choose the HubSpot property, transform and picklist values for every Zoho field, map every stage and owner. "
               "Only match owners by exact email; leave an owner out rather than guess.",
        messages=[{"role": "user", "content": json.dumps({"zoho_fields": ZOHO_FIELDS, "samples": samples, "zoho_stages": ZOHO_STAGES, "zoho_owners": ZOHO_OWNERS,
                                                          "hubspot": HUBSPOT, "pipeline": PIPELINE, "hubspot_owners": HUBSPOT_OWNERS})}])
    return json.loads("".join(b.text for b in msg.content if b.type == "text"))
