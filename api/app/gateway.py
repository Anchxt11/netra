"""The two fixes NETRA can carry out itself, once a person approved them: slow an address down, or block it.

NETRA only keeps the list. Each site's gateway (gateway/, docs/GATEWAY.md) asks for its part every two seconds, puts
it into force and says what it stopped. NETRA never opens a connection to a company's network.

Every fix is for one address at one site, names who approved it, ends by itself, and can be undone. Rows are never
deleted: they are the record of who changed what, and when.
"""
import asyncio
import ipaddress
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .db import get_pool
from .settings import settings
from .ws import manager

log = logging.getLogger("gateway")
OFFLINE_AFTER = timedelta(seconds=15)
LONGEST_MINUTES = 24 * 60
MOST_IN_FORCE = 500      # per site: a mistake, or a stolen account, can't switch a whole site off
RECENT = "1 hour"        # ended fixes stay on the dashboard's list this long
_last_sent = None

FIX = ("id, site, address, action, incident_id, suggested_by, approved_by, approved_at, expires_at, in_force_at, "
       "ended_at, ended_by, stopped")


class Refused(Exception):
    """A fix that must not be approved, with the reason to show."""


# ------------------------------------------------------------------ the gateways' key

def key() -> str:
    """GATEWAY_KEY, or a random one made at the first start and shared with a gateway on this machine through a
    file (docker-compose.yaml). A default written here would be public."""
    if settings.gateway_key:
        return settings.gateway_key
    file = Path(settings.gateway_key_file)
    try:
        return file.read_text().strip()
    except OSError:
        return ""


def make_key() -> None:
    """Called once at start. Without a place to keep it, gateways stay locked out until GATEWAY_KEY is set."""
    file = Path(settings.gateway_key_file)
    if settings.gateway_key or not file.parent.is_dir() or (file.exists() and file.read_text().strip()):
        return
    new = file.with_suffix(".new")
    new.write_text(secrets.token_hex(32))
    os.chmod(new, 0o644)  # the gateway reads it as another user; only containers given this folder can see it
    os.replace(new, file)
    log.info("made a key for the gateways on this machine")


def key_is_right(given: str) -> bool:
    ours = key()
    return bool(ours) and secrets.compare_digest(ours.encode(), given.encode())


# ------------------------------------------------------------------ approving and undoing

def checked(address: str, never_touch: list[str]) -> str:
    """The address in its usual spelling, or Refused."""
    try:
        ip = ipaddress.ip_address(address.strip())
    except ValueError:
        raise Refused(f"{address} is not an address.")
    if ip.is_loopback or ip.is_unspecified or ip.is_multicast:
        raise Refused(f"{ip} is not a visitor's address.")
    for entry in never_touch:
        try:
            if ip in ipaddress.ip_network(entry, strict=False):
                raise Refused(f"{ip} is on this site's never-touch list.")
        except ValueError:
            continue  # the gateway checks its own settings; a bad entry here protects nothing
    return str(ip)


async def approve(site: str, addresses: list[str], action: str, minutes: int, user: str,
                  incident_id: int | None = None, suggested_by: str | None = None) -> dict:
    """Put a fix on the list for each address. Returns {"fixes": [...], "refused": [{"address", "why"}]}."""
    async with get_pool().acquire() as conn, conn.transaction():
        gateway = await conn.fetchrow("SELECT never_touch, last_seen_at FROM gateway_sites WHERE site = $1 FOR UPDATE", site)
        if gateway is None or datetime.now(timezone.utc) - gateway["last_seen_at"] > OFFLINE_AFTER:
            raise Refused(f"No gateway is connected for {site}, so nothing would happen. A person has to do this fix.")
        good, refused = [], []
        for a in dict.fromkeys(addresses):
            try:
                good.append(checked(a, gateway["never_touch"]))
            except Refused as e:
                refused.append({"address": a, "why": str(e)})
        in_force = await conn.fetchval(
            "SELECT count(*) FROM gateway_fixes WHERE site = $1 AND ended_at IS NULL AND address <> ALL($2)", site, good)
        if in_force + len(good) > MOST_IN_FORCE:
            raise Refused(f"{site} already has {in_force} fixes in force, and {MOST_IN_FORCE} is the most allowed at once.")
        # One fix per address: a block takes over from a slow-down, and approving again starts the time again.
        await conn.execute(
            "UPDATE gateway_fixes SET ended_at = now(), ended_by = $3 WHERE site = $1 AND address = ANY($2) AND ended_at IS NULL",
            site, good, f"{user} (replaced)")
        rows = [dict(await conn.fetchrow(
            f"""INSERT INTO gateway_fixes (site, address, action, incident_id, suggested_by, approved_by, expires_at)
                VALUES ($1, $2, $3, $4, $5, $6, now() + make_interval(mins => $7)) RETURNING {FIX}""",
            site, a, action, incident_id, suggested_by, user, minutes)) for a in good]
    if rows:
        log.info("%s approved %s for %s at %s, for %s min", user, action, ", ".join(good), site, minutes)
        await tell()
    return {"fixes": rows, "refused": refused}


async def undo(fix_id: int, user: str) -> dict | None:
    """End a fix now. None when there is no such fix in force (it may have just run out)."""
    row = await get_pool().fetchrow(
        f"UPDATE gateway_fixes SET ended_at = now(), ended_by = $2 WHERE id = $1 AND ended_at IS NULL RETURNING {FIX}", fix_id, user)
    if row:
        log.info("%s undid fix %s (%s for %s at %s)", user, fix_id, row["action"], row["address"], row["site"])
        await tell()
    return dict(row) if row else None


# ------------------------------------------------------------------ a gateway asks

async def sync(site: str, version: str, never_touch: list[str], slow_rate: str | None,
               active: list[int], stopped: dict[int, int]) -> list[dict]:
    """One gateway's report, and the fixes it should have in force. Only that site's rows are touched."""
    async with get_pool().acquire() as conn, conn.transaction():
        await conn.execute(
            """INSERT INTO gateway_sites (site, version, never_touch, slow_rate, last_seen_at) VALUES ($1, $2, $3, $4, now())
               ON CONFLICT (site) DO UPDATE SET version = $2, never_touch = $3, slow_rate = $4, last_seen_at = now()""",
            site, version, never_touch, slow_rate)
        if stopped:  # totals since the fix came into force: a repeated or late report can't count twice
            await conn.executemany(
                "UPDATE gateway_fixes SET stopped = GREATEST(stopped, $3) WHERE id = $1 AND site = $2",
                [(i, site, n) for i, n in stopped.items()])
        if active:
            await conn.execute(
                "UPDATE gateway_fixes SET in_force_at = now() WHERE site = $1 AND id = ANY($2) AND in_force_at IS NULL", site, active)
        await _end_expired(conn)
        rows = await conn.fetch(
            """SELECT id, address, action, extract(epoch FROM expires_at - now())::int + 1 AS seconds_left
               FROM gateway_fixes WHERE site = $1 AND ended_at IS NULL ORDER BY id LIMIT $2""", site, MOST_IN_FORCE)
    await tell()
    return [dict(r) for r in rows]


async def _end_expired(conn) -> None:
    await conn.execute("UPDATE gateway_fixes SET ended_at = expires_at, ended_by = 'time' WHERE ended_at IS NULL AND expires_at <= now()")


# ------------------------------------------------------------------ what the dashboard sees

async def current() -> dict:
    """The gateways, and every fix in force or ended in the last hour (newest first)."""
    async with get_pool().acquire() as conn:
        await _end_expired(conn)
        sites = await conn.fetch("SELECT site, version, never_touch, slow_rate, last_seen_at FROM gateway_sites ORDER BY site")
        fixes = await conn.fetch(
            f"""SELECT {FIX} FROM gateway_fixes WHERE ended_at IS NULL OR ended_at > now() - INTERVAL '{RECENT}'
                ORDER BY (ended_at IS NULL) DESC, id DESC LIMIT 600""")
    now = datetime.now(timezone.utc)
    return {"sites": [{**dict(s), "status": "connected" if now - s["last_seen_at"] < OFFLINE_AFTER else "offline"} for s in sites],
            "fixes": [dict(f) for f in fixes]}


def _comparable(state: dict) -> dict:
    return {"sites": [{k: v for k, v in s.items() if k != "last_seen_at"} for s in state["sites"]], "fixes": state["fixes"]}


async def tell() -> None:
    """Send the dashboards the current state, if anything but the time of the last call changed."""
    global _last_sent
    state = await current()
    if _comparable(state) != _last_sent:
        _last_sent = _comparable(state)
        manager.broadcast("gateway", state)


async def run():
    make_key()
    while True:
        try:
            await tell()  # a gateway that went quiet, or a fix that ran out while it was away
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning("gateway check failed: %s", e)
        await asyncio.sleep(5)


def start() -> asyncio.Task:
    return asyncio.create_task(run())
