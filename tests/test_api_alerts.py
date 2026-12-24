"""Alerts into Postgres and an analyst's decision on them, without Redpanda or Docker.

The consumer runs on a fake Redpanda; the decision runs on a real embedded Postgres
(`pip install pgserver`; that part is skipped without it)."""
import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("aiokafka")
asyncpg = pytest.importorskip("asyncpg")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "api"))

from app import consumers, db, repo, schema  # noqa: E402
from app.routes import incidents  # noqa: E402


class FakeKafka:
    """Hands out its messages once, then waits; remembers how far the reader got."""
    def __init__(self, messages):
        self.messages, self.read, self.committed, self.options = messages, 0, 0, None

    def __call__(self, topic, **options):
        self.options = options
        return self

    async def start(self): pass
    async def stop(self): pass
    async def commit(self): self.committed = self.read
    def __aiter__(self): return self

    async def __anext__(self):
        if self.read == len(self.messages):
            await asyncio.sleep(3600)
        self.read += 1
        return SimpleNamespace(value=self.messages[self.read - 1])


def consume(monkeypatch, messages, handler, until, durable):
    kafka = FakeKafka(messages)
    monkeypatch.setattr(consumers, "AIOKafkaConsumer", kafka)
    monkeypatch.setattr(consumers, "RETRY_S", 0.001)

    async def run():
        task = asyncio.create_task(consumers._consume("alerts", "alerts", "earliest", handler, durable=durable))
        for _ in range(500):
            if until(kafka):
                break
            await asyncio.sleep(0.005)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    asyncio.run(run())
    return kafka


def test_no_alert_is_lost_while_postgres_is_down(monkeypatch):
    stored, tries = [], []

    async def handler(alert):
        tries.append(alert["n"])
        if alert["n"] == 1 and tries.count(1) < 4:
            raise ConnectionRefusedError("postgres is down")
        if alert["n"] == 2:
            raise ValueError("this alert can never be stored")
        stored.append(alert["n"])

    messages = [b'{"n": 0}', b'{"n": 1}', b"not json", None, b'{"n": 2}', b'{"n": 3}']
    kafka = consume(monkeypatch, messages, handler, lambda k: k.committed == 6, durable=True)
    assert stored == [0, 1, 3]        # 1 waited for Postgres; only the impossible one is skipped
    assert tries == [0, 1, 1, 1, 1, 2, 3]
    assert kafka.options["enable_auto_commit"] is False and kafka.committed == 6


def test_an_alert_that_was_not_stored_is_never_marked_as_read(monkeypatch):
    async def handler(alert):
        raise ConnectionRefusedError("postgres is down")
    seen = []
    kafka = consume(monkeypatch, [b'{"n": 0}'], lambda a: seen.append(a) or handler(a), lambda k: len(seen) > 3, durable=True)
    assert kafka.committed == 0 and len(seen) > 3


# --------------------------------------------------------------------------- a decision closes the whole incident

@pytest.fixture(scope="module")
def pg(tmp_path_factory):
    pgserver = pytest.importorskip("pgserver")
    return pgserver.get_server(str(tmp_path_factory.mktemp("pg")), cleanup_mode="stop").get_uri()


def test_an_approval_closes_every_alert_of_the_incident(pg, monkeypatch):
    sent = []
    monkeypatch.setattr(incidents.manager, "broadcast", lambda kind, data, **_: sent.append((kind, data["id"], data["status"])))

    async def run():
        pool = await asyncpg.create_pool(pg, min_size=1, max_size=2, init=db._init_conn)
        monkeypatch.setattr(db, "_pool", pool)
        async with pool.acquire() as c:
            await c.execute((ROOT / "api/db/init.sql").read_text(encoding="utf-8"))
            await schema.apply(c)
        rows = [await repo.insert_incident({"alert_id": f"a{i}", "rule_id": "brute_force", "severity": "high",
                                            "event_ids": [f"e{i}"], "created_ts": "2026-10-08T09:00:00Z"}) for i in range(4)]
        first, second, third, other = (r["id"] for r in rows)
        body = incidents.IncidentPatch(status="acknowledged", notes="APPROVED enable_mfa", related_ids=[second, third, first, 999])
        answer = await incidents.update_incident(first, body, None)
        stored = {r["id"]: (r["status"], r["notes"]) for r in await pool.fetch("SELECT id, status, notes FROM incidents")}

        # A rejection (notes only) leaves every status alone; a wrong id changes nothing at all.
        await incidents.update_incident(other, incidents.IncidentPatch(notes="REJECTED", related_ids=[first]), None)
        with pytest.raises(incidents.HTTPException) as e:
            await incidents.update_incident(12345, incidents.IncidentPatch(status="resolved", related_ids=[first]), None)
        after = await pool.fetchval("SELECT status FROM incidents WHERE id = $1", first)
        await pool.close()
        return (first, second, third, other), answer, stored, e.value.status_code, after

    (first, second, third, other), answer, stored, missing, after = asyncio.run(run())
    assert answer["id"] == first and answer["status"] == "acknowledged"
    assert stored == {first: ("acknowledged", "APPROVED enable_mfa"), second: ("acknowledged", None),
                      third: ("acknowledged", None), other: ("open", None)}  # the note is on one alert: counted once
    assert sent[:3] == [("incident_update", i, "acknowledged") for i in (first, second, third)]
    assert missing == 404 and after == "acknowledged"
