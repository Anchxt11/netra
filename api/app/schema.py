"""Tables and config keys added after the first release.

db/init.sql only runs when Postgres starts on an empty volume, so the API applies these itself
at startup (idempotent): existing volumes get them too.
"""
import json

from .kpi_rules import DEFAULT_THRESHOLDS

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS kpi_alerts (
    id          BIGSERIAL PRIMARY KEY,
    kind        TEXT NOT NULL DEFAULT 'threshold',
    kpi         TEXT NOT NULL,
    level       TEXT NOT NULL CHECK (level IN ('warn', 'crit')),
    state       TEXT NOT NULL CHECK (state IN ('firing', 'cleared')),
    value       DOUBLE PRECISION,
    threshold   DOUBLE PRECISION,
    time_window TEXT NOT NULL DEFAULT '1m',   -- "window" is a reserved word; the wire field is `window`
    started_at  TIMESTAMPTZ NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL,
    cleared_at  TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_kpi_alerts_started ON kpi_alerts (started_at DESC);
-- At most one firing alert per KPI.
CREATE UNIQUE INDEX IF NOT EXISTS uq_kpi_alerts_firing ON kpi_alerts (kpi) WHERE state = 'firing';

-- The gateways that call in, and the fixes they carry out (app/gateway.py).
CREATE TABLE IF NOT EXISTS gateway_sites (
    site         TEXT PRIMARY KEY,
    version      TEXT NOT NULL,
    never_touch  TEXT[] NOT NULL DEFAULT '{}',   -- from the site's own settings
    slow_rate    TEXT,
    last_seen_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS gateway_fixes (
    id           BIGSERIAL PRIMARY KEY,
    site         TEXT NOT NULL,
    address      TEXT NOT NULL,
    action       TEXT NOT NULL CHECK (action IN ('slow', 'block')),
    incident_id  BIGINT REFERENCES incidents(id) ON DELETE SET NULL,
    suggested_by TEXT,                    -- the model that recommended it; NULL when the analyst chose it
    approved_by  TEXT NOT NULL,
    approved_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at   TIMESTAMPTZ NOT NULL,
    in_force_at  TIMESTAMPTZ,             -- when the gateway said so
    ended_at     TIMESTAMPTZ,
    ended_by     TEXT,                    -- who undid it, or 'time' when it ran out
    stopped      BIGINT NOT NULL DEFAULT 0
);
-- One fix in force per address at a site.
CREATE UNIQUE INDEX IF NOT EXISTS uq_gateway_fixes_in_force ON gateway_fixes (site, address) WHERE ended_at IS NULL;
"""


def default_config() -> list[tuple[str, str]]:
    """(key, JSON text) for every KPI line. Inserted only where the key is missing: an admin's value stays."""
    rows = []
    for name, (warn, crit) in DEFAULT_THRESHOLDS.items():
        rows += [(f"kpi.{name}.warn", json.dumps(warn)), (f"kpi.{name}.crit", json.dumps(crit))]
    return rows


async def apply(conn):
    await conn.execute(SCHEMA_SQL)
    await conn.executemany(
        "INSERT INTO config (key, value, updated_by) VALUES ($1, $2::text::jsonb, 'seed') ON CONFLICT (key) DO NOTHING",
        default_config(),
    )
