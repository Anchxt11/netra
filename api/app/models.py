"""`models` (contracts/LIVE_API.md 4.6): ATDE and WEB from ml-scorer's heartbeat rows (Postgres ml_models),
CRIE from the API itself. Broadcast whenever anything but the heartbeat time and the rate changes."""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

import asyncpg

from . import crie
from .db import get_pool
from .ws import manager

log = logging.getLogger("models")
STALE_AFTER = timedelta(seconds=15)
_last_sent = None

PENDING = {"model_id": None, "version": None, "status": "pending", "trained_at": None, "loaded_at": None,
           "last_heartbeat_at": None, "metrics": None, "scored_per_sec": None}


async def current() -> list[dict]:
    try:
        rows = {r["name"]: dict(r) for r in await get_pool().fetch("SELECT * FROM ml_models")}
    except asyncpg.UndefinedTableError:
        rows = {}
    return [_entry("ATDE", rows), _entry("WEB", rows), crie.model_entry()]  # CRIE lives in the API itself (app/crie.py)


def _entry(name: str, rows: dict[str, dict]) -> dict:
    r = rows.get(name)
    if r is None:
        return {**PENDING, "name": name, "detail": "ml-scorer has not started yet."}
    fresh = r["last_heartbeat_at"] and datetime.now(timezone.utc) - r["last_heartbeat_at"] < STALE_AFTER
    status = "offline" if not fresh else "failed" if r["loaded_at"] is None else "ready"
    return {"name": name, "model_id": r["model_id"], "version": r["version"], "status": status,
            "trained_at": r["trained_at"], "loaded_at": r["loaded_at"], "last_heartbeat_at": r["last_heartbeat_at"],
            "detail": r["detail"], "metrics": r["metrics"], "scored_per_sec": r["scored_per_sec"]}


def _comparable(models):
    return [{k: v for k, v in m.items() if k not in ("last_heartbeat_at", "scored_per_sec")} for m in models]


async def run():
    global _last_sent
    while True:
        try:
            models = await current()
            if _comparable(models) != _last_sent:
                _last_sent = _comparable(models)
                manager.broadcast("models", models)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning("models check failed: %s", e)
        await asyncio.sleep(5)


def start() -> asyncio.Task:
    return asyncio.create_task(run())
