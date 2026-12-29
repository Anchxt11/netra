"""NETRA's side of the two fixes: a person approves, a gateway asks for its list, reports, and it can be undone.

The real routes and a real embedded Postgres (`pip install pgserver`; skipped without it). The gateway itself is
tested in test_gateway_container.py."""
import asyncio
import sys
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
httpx = pytest.importorskip("httpx")
asyncpg = pytest.importorskip("asyncpg")
pgserver = pytest.importorskip("pgserver")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "api"))

from app import db, gateway, schema  # noqa: E402
from app.deps import CurrentUser, get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.routes import gateway as routes  # noqa: E402
from app.settings import settings  # noqa: E402

KEY = {"Authorization": "Bearer test-gateway-key"}


@pytest.fixture(scope="module")
def pg(tmp_path_factory):
    return pgserver.get_server(str(tmp_path_factory.mktemp("pg")), cleanup_mode="stop").get_uri()


@pytest.fixture
def run(pg, monkeypatch):
    """run(scenario): calls scenario(client, pool) on empty tables, signed in as ana, an analyst."""
    sent = []
    monkeypatch.setattr(settings, "gateway_key", "test-gateway-key")
    monkeypatch.setattr(gateway, "_last_sent", None)
    monkeypatch.setattr(gateway.manager, "broadcast", lambda kind, data, **_: sent.append((kind, data)))
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(id=1, username="ana", role="analyst")

    def go(scenario):
        async def inner():
            pool = await asyncpg.create_pool(pg, min_size=1, max_size=4, init=db._init_conn)
            monkeypatch.setattr(db, "_pool", pool)
            async with pool.acquire() as c:
                await c.execute((ROOT / "api/db/init.sql").read_text(encoding="utf-8"))
                await schema.apply(c)
                await c.execute("TRUNCATE gateway_sites, gateway_fixes RESTART IDENTITY")
            try:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://netra") as client:
                    return await scenario(client, pool)
            finally:
                await pool.close()
        return asyncio.run(inner())

    go.sent = sent
    yield go
    app.dependency_overrides.clear()


async def report(client, site="shop", active=(), stopped=None, never=(), headers=KEY):
    return await client.post("/gateway/sync", headers=headers, json={
        "site": site, "version": "1.0", "never_touch": list(never), "slow_rate": "30r/m",
        "active": list(active), "stopped": {str(k): v for k, v in (stopped or {}).items()}})


async def approve(client, *addresses, action="block", site="shop", **more):
    return await client.post("/gateway/fixes", json={"site": site, "addresses": list(addresses), "action": action, **more})


def test_approve_in_force_counted_undone(run):
    async def scenario(client, pool):
        await report(client)
        r = await approve(client, "203.0.113.7", minutes=30, suggested_by="crie-1.0")
        fix = r.json()["fixes"][0]
        assert r.status_code == 201 and fix["approved_by"] == "ana" and fix["suggested_by"] == "crie-1.0"
        assert fix["in_force_at"] is None  # approved is not yet in force: the gateway has to say so

        handed_out = (await report(client)).json()["fixes"]
        assert handed_out == [{"id": fix["id"], "address": "203.0.113.7", "action": "block", "seconds_left": handed_out[0]["seconds_left"]}]
        assert 1790 <= handed_out[0]["seconds_left"] <= 1801

        await report(client, active=[fix["id"]], stopped={fix["id"]: 40})
        await report(client, active=[fix["id"]], stopped={fix["id"]: 12})  # an old report arriving late
        shown = (await client.get("/gateway")).json()["fixes"][0]
        assert shown["in_force_at"] and shown["stopped"] == 40

        undone = await client.delete(f"/gateway/fixes/{fix['id']}")
        assert undone.json()["ended_by"] == "ana"
        assert (await report(client)).json()["fixes"] == []
        assert (await client.delete(f"/gateway/fixes/{fix['id']}")).status_code == 404  # twice changes nothing
        assert (await client.delete(f"/gateway/fixes/{10**30}")).status_code == 422  # no such number in the database
        kept = await pool.fetchrow("SELECT approved_by, ended_by, stopped FROM gateway_fixes")
        assert tuple(kept) == ("ana", "ana", 40)  # the record stays
    run(scenario)


def test_what_must_not_be_touched_is_refused_with_the_reason(run):
    async def scenario(client, pool):
        await report(client, never=["203.0.113.200", "198.51.100.0/24", "2001:db8::/32"])
        for address, reason in [("203.0.113.200", "never-touch"), ("198.51.100.9", "never-touch"), ("2001:DB8::5", "never-touch"),
                                ("127.0.0.1", "not a visitor"), ("0.0.0.0", "not a visitor"), ("10.0.0.0/8", "not an address"),
                                ("shop.example", "not an address")]:
            r = await approve(client, address)
            assert r.status_code == 409 and reason in r.json()["detail"], (address, r.text)
        assert await pool.fetchval("SELECT count(*) FROM gateway_fixes") == 0
        # One bad address doesn't hold up the rest, and the answer says which one and why.
        r = (await approve(client, "203.0.113.7", "203.0.113.200", "203.0.113.7")).json()
        assert [f["address"] for f in r["fixes"]] == ["203.0.113.7"] and r["refused"][0]["address"] == "203.0.113.200"
    run(scenario)


def test_without_a_connected_gateway_nothing_is_promised(run):
    async def scenario(client, pool):
        r = await approve(client, "203.0.113.7")
        assert r.status_code == 409 and "No gateway is connected for shop" in r.json()["detail"]
        await report(client)
        await pool.execute("UPDATE gateway_sites SET last_seen_at = now() - INTERVAL '1 minute'")
        assert (await approve(client, "203.0.113.7")).status_code == 409
        assert (await client.get("/gateway")).json()["sites"][0]["status"] == "offline"
        assert await pool.fetchval("SELECT count(*) FROM gateway_fixes") == 0
    run(scenario)


def test_only_a_gateway_with_the_key_gets_the_list(run, monkeypatch, tmp_path):
    async def scenario(client, pool):
        for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Bearer "}):
            assert (await report(client, headers=headers)).status_code == 401
        assert await pool.fetchval("SELECT count(*) FROM gateway_sites") == 0
        # No key set and none made yet: nobody gets in, not even with an empty one.
        monkeypatch.setattr(settings, "gateway_key", "")
        monkeypatch.setattr(settings, "gateway_key_file", str(tmp_path / "gateway.key"))
        assert (await report(client, headers={"Authorization": "Bearer "})).status_code == 401
        gateway.make_key()
        made = gateway.key()
        gateway.make_key()  # a restart keeps the key the gateways already have
        assert len(made) == 64 and gateway.key() == made
        assert (await report(client, headers={"Authorization": f"Bearer {made}"})).status_code == 200
    run(scenario)


def test_people_need_to_sign_in_and_only_analysts_and_admins_may_approve(run):
    async def scenario(client, pool):
        await report(client)
        app.dependency_overrides[get_current_user] = lambda: CurrentUser(id=2, username="val", role="viewer")
        assert (await approve(client, "203.0.113.7")).status_code == 403
        app.dependency_overrides.clear()
        for call in (client.get("/gateway"), approve(client, "203.0.113.7"), client.delete("/gateway/fixes/1"),
                     client.get("/gateway/effect", params={"site": "shop", "address": "203.0.113.7"})):
            assert (await call).status_code == 401
        # A gateway's key is for asking only: it can't approve anything itself.
        r = await client.post("/gateway/fixes", headers=KEY, json={"site": "shop", "addresses": ["203.0.113.7"], "action": "block"})
        assert r.status_code == 401
    run(scenario)


def test_each_site_has_its_own_list(run):
    async def scenario(client, pool):
        await report(client, "shop")
        await report(client, "forge")
        fix = (await approve(client, "203.0.113.7")).json()["fixes"][0]["id"]
        assert (await report(client, "forge", active=[fix], stopped={fix: 99})).json()["fixes"] == []
        row = await pool.fetchrow("SELECT in_force_at, stopped FROM gateway_fixes")
        assert tuple(row) == (None, 0)  # another site can't speak for this one
        assert len((await report(client, "shop")).json()["fixes"]) == 1
    run(scenario)


def test_a_fix_ends_at_its_time_and_a_new_one_replaces_the_old(run):
    async def scenario(client, pool):
        await report(client)
        slow = (await approve(client, "203.0.113.7", action="slow")).json()["fixes"][0]["id"]
        block = (await approve(client, "203.0.113.7", action="block")).json()["fixes"][0]["id"]
        assert [f["id"] for f in (await report(client)).json()["fixes"]] == [block]
        assert (await pool.fetchval("SELECT ended_by FROM gateway_fixes WHERE id = $1", slow)) == "ana (replaced)"
        await pool.execute("UPDATE gateway_fixes SET expires_at = now() - INTERVAL '1 second' WHERE id = $1", block)
        assert (await report(client)).json()["fixes"] == []
        assert (await pool.fetchval("SELECT ended_by FROM gateway_fixes WHERE id = $1", block)) == "time"
        for minutes in (0, 24 * 60 + 1):
            assert (await approve(client, "203.0.113.7", minutes=minutes)).status_code == 422
        assert (await approve(client, "203.0.113.7", action="redirect")).status_code == 422
    run(scenario)


def test_a_whole_site_cannot_be_switched_off_by_mistake(run, monkeypatch):
    monkeypatch.setattr(gateway, "MOST_IN_FORCE", 3)

    async def scenario(client, pool):
        await report(client)
        assert (await approve(client, "203.0.113.1", "203.0.113.2", "203.0.113.3")).status_code == 201
        r = await approve(client, "203.0.113.4")
        assert r.status_code == 409 and "3 is the most" in r.json()["detail"]
        assert (await approve(client, "203.0.113.1", action="slow")).status_code == 201  # changing one is fine
    run(scenario)


def test_dashboards_hear_about_a_change_once(run):
    async def scenario(client, pool):
        for _ in range(3):
            await report(client)
        assert len(run.sent) == 1  # three calls, one piece of news: the gateway is there
        fix = (await approve(client, "203.0.113.7")).json()["fixes"][0]["id"]
        for _ in range(3):
            await report(client, active=[fix], stopped={fix: 5})
        assert [kind for kind, _ in run.sent] == ["gateway"] * 3  # approved, then in force with 5 stopped
        assert run.sent[-1][1]["fixes"][0]["stopped"] == 5
    run(scenario)


def test_the_effect_is_asked_for_exactly_these_addresses(run, monkeypatch):
    asked = []

    async def answer(sql, params):
        asked.append(params)
        return [{"requests": 412, "failed": 398, "accounts": 2, "last_5_min": 400}]
    monkeypatch.setattr(routes, "query_dicts", answer)

    async def scenario(client, pool):
        r = await client.get("/gateway/effect", params={"site": "shop", "address": ["203.0.113.7", "203.0.113.8"]})
        assert r.json() == {"hours": 24, "requests": 412, "failed": 398, "accounts": 2, "last_5_min": 400}
        assert asked == [{"site": "shop", "address": ["203.0.113.7", "203.0.113.8"]}]
        assert (await client.get("/gateway/effect", params={"site": "x' OR 1", "address": "1.2.3.4"})).status_code == 422
    run(scenario)
