"""Gateway lines -> events. The same code for every site: only the gateway knows a site's settings."""
import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("confluent_kafka")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "normalizer"))

from normalizer import normalize  # noqa: E402

SCHEMA = json.loads((ROOT / "contracts/raw_event.schema.json").read_text(encoding="utf-8"))
LINE = {"site": "shop", "ts": "1766640000.125", "ip": "203.0.113.7", "method": "GET", "uri": "/products?q=juice", "status": 200,
        "bytes": 1200, "rt": 0.042, "ua": "Mozilla/5.0", "sign_in": "", "account": "-"}


def event(**changes):
    return normalize(json.dumps({**LINE, **changes}))


def test_an_event_has_exactly_the_contracts_fields_and_values():
    types = {"string": str, "integer": int}
    for e in (event(), event(sign_in="ok", account="ana"), event(bytes=60_000_000), event(status=502)):
        assert set(e) == set(SCHEMA["required"]) == set(SCHEMA["properties"])
        for name, rule in SCHEMA["properties"].items():
            assert e[name] in rule["enum"] if "enum" in rule else isinstance(e[name], types[rule["type"]]), (name, e[name])
    e = event()
    assert (e["source"], e["host"], e["ip"], e["event_ts"], e["response_ms"]) == (
        "gateway", "shop", "203.0.113.7", "2025-12-25T05:20:00.125Z", 42)


@pytest.mark.parametrize("changes, kind, status, user", [
    (dict(), "http_request", "success", "-"),
    (dict(status=404), "http_request", "failure", "-"),
    (dict(sign_in="ok", account="ana@example.com", status=303), "login", "success", "ana@example.com"),
    # Many sites answer 200 with the form again when the password was wrong: the gateway's verdict counts, not the code.
    (dict(sign_in="failed", account="ana@example.com", status=200), "login", "failure", "ana@example.com"),
    (dict(account="ana@example.com"), "http_request", "success", "-"),  # an account only counts on a sign-in
    (dict(bytes=50_000_001), "data_transfer", "success", "-"),
])
def test_what_a_request_was(changes, kind, status, user):
    e = event(**changes)
    assert (e["event_type"], e["status"], e["user"]) == (kind, status, user)


def test_a_line_that_cannot_be_used_is_skipped_not_guessed():
    for bad in ("", "not json", "[]", "null", json.dumps({**LINE, "site": "../x"}), json.dumps({**LINE, "status": "two"}),
                json.dumps({**LINE, "ts": "soon"}), json.dumps({k: v for k, v in LINE.items() if k != "ip"}),
                json.dumps({**LINE, "ip": 7})):
        assert normalize(bad) is None, bad
