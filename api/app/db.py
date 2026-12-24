import asyncio
import json
import logging

import asyncpg

from . import schema
from .security import hash_password, verify_password
from .settings import settings

log = logging.getLogger("db")
_pool: asyncpg.Pool | None = None


async def _init_conn(conn):
    await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


def get_pool() -> asyncpg.Pool:
    assert _pool is not None, "pool not initialised"
    return _pool


async def init_pool():
    global _pool
    for _ in range(30):
        try:
            _pool = await asyncpg.create_pool(
                settings.database_url, min_size=1, max_size=10, init=_init_conn
            )
            break
        except Exception as e:  # postgres still booting
            log.warning("postgres not ready (%s), retrying", e)
            await asyncio.sleep(2)
    else:
        raise RuntimeError("postgres unreachable")
    async with _pool.acquire() as c:
        await schema.apply(c)
    await seed_users()


async def close_pool():
    if _pool:
        await _pool.close()


async def seed_users():
    """Create the admin and the analyst on first boot (hashing can't be done in init.sql). On later boots, give
    them the passwords from the settings, so changing one in .env really replaces the old one."""
    async with get_pool().acquire() as c:
        empty = await c.fetchval("SELECT count(*) FROM users") == 0
        for name, pw, role in (
            (settings.admin_username, settings.admin_password, "admin"),
            (settings.analyst_username, settings.analyst_password, "analyst"),
        ):
            if empty:
                h = await asyncio.to_thread(hash_password, pw)
                await c.execute("INSERT INTO users (username, password_hash, role) VALUES ($1,$2,$3)", name, h, role)
                log.info("created the %s account", role)
                continue
            old = await c.fetchval("SELECT password_hash FROM users WHERE username = $1", name)
            if old and not await asyncio.to_thread(verify_password, old, pw):
                h = await asyncio.to_thread(hash_password, pw)
                await c.execute("UPDATE users SET password_hash = $2 WHERE username = $1", name, h)
                log.info("the %s password changed in the settings: updated", role)
