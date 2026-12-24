"""Signed webhooks, both ways.

Inbound: during the parallel run the source CRM posts each record change (a Zoho notification, a
Salesforce outbound message or a Pipedrive webhook, relayed in one shape). The request carries
`X-Ferry-Signature: t=<unix time>,v1=<hex HMAC-SHA256 of "t.body">`. It is accepted only with a valid
signature, inside a five-minute window, and once per event id.

Outbound: a finished load, a conflict waiting for a decision and drift found by the parity watch are
posted to the client's endpoint with the same signature scheme, so the receiver can check them."""
import hashlib
import hmac
import json


class BadSignature(ValueError):
    pass


def sign(secret, ts, body):
    mac = hmac.new(secret.encode(), f"{int(ts)}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={int(ts)},v1={mac}"


def verify(header, body, secret, now, tolerance=300):
    try:
        parts = dict(p.split("=", 1) for p in (header or "").split(","))
        ts = int(parts["t"])
    except (ValueError, KeyError):
        raise BadSignature("missing or malformed signature header")
    if abs(now - ts) > tolerance:
        raise BadSignature("timestamp outside the five-minute window")
    if not hmac.compare_digest(sign(secret, ts, body).encode(), f"t={ts},v1={parts.get('v1', '')}".encode()):
        raise BadSignature("signature does not match")
    return ts


def envelope(event, data, at):
    return json.dumps({"event": event, "at": int(at), "data": data}, sort_keys=True, ensure_ascii=False).encode()
