"""ml-scorer service: Redpanda in, model alerts out, every score into ClickHouse.

    python -m ml_scorer.main

Reads INPUT_TOPICS (default events.enriched and flows.raw) in 1 s micro-batches, scores the rows
model 1 can read (ml_scorer/core.py: firewall and network logs) and the visitors the web model can
(ml_scorer/web.py: the site it was trained on), sends model alerts to `alerts` (contracts/LIVE_API.md 5.1), writes
every score to ClickHouse `ml_scores`, and keeps a heartbeat row per model in Postgres `ml_models`
that the API serves as GET /models and the `models` message, and that the ops health watch checks.
"""
import base64
import json
import logging
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path

from confluent_kafka import Consumer, Producer, TopicPartition

from ml.atde.predict import ATDE
from ml.web.model import WebModel
from .core import Scorer, utc_iso
from .web import WebScorer

BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "redpanda:9092")
TOPICS = [t.strip() for t in os.getenv("INPUT_TOPICS", "events.enriched,flows.raw").split(",") if t.strip()]
ALERT_TOPIC = os.getenv("ALERT_TOPIC", "alerts")
GROUP = os.getenv("ML_SCORER_GROUP_ID", "netra-ml-scorer")
BATCH_S = float(os.getenv("ML_BATCH_SECONDS", "1"))
BATCH_MAX = int(os.getenv("ML_BATCH_MAX", "5000"))
CH_URL = os.getenv("CLICKHOUSE_URL", "http://clickhouse:8123")
CH_AUTH = "Basic " + base64.b64encode(f"{os.getenv('CLICKHOUSE_USER', 'netra')}:{os.getenv('CLICKHOUSE_PASSWORD', 'netra')}".encode()).decode()
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://soc:soc@postgres:5432/soc")
HEARTBEAT_FILE = Path(os.getenv("ML_HEARTBEAT_FILE", "/tmp/ml-scorer.alive"))
HEARTBEAT_EVERY_S = 5

ML_SCORES_SQL = """
CREATE TABLE IF NOT EXISTS netra.ml_scores
(
    event_id      String,
    stream_name   LowCardinality(String),
    model         LowCardinality(String),
    scored_ts     DateTime64(3, 'UTC'),
    anomaly_score Float32,
    risk_score    Float32,
    is_anomaly    UInt8,
    family        LowCardinality(String),
    probability   Nullable(Float32),
    rule_flagged  UInt8,
    src_ip        String,
    reasons       String,
    source        LowCardinality(String) DEFAULT ''   -- "replay" for flow-replay rows, empty for live
)
ENGINE = ReplacingMergeTree(scored_ts)
PARTITION BY toDate(scored_ts)
ORDER BY (event_id, model)
TTL toDateTime(scored_ts) + INTERVAL 2 DAY
"""

MODELS_SQL = """
CREATE TABLE IF NOT EXISTS ml_models (
    name              TEXT PRIMARY KEY,
    model_id          TEXT,
    version           TEXT,
    trained_at        TIMESTAMPTZ,
    loaded_at         TIMESTAMPTZ,
    last_heartbeat_at TIMESTAMPTZ,
    detail            TEXT,
    metrics           JSONB,
    scored_per_sec    DOUBLE PRECISION,
    not_scorable_per_sec DOUBLE PRECISION
);
"""

log = logging.getLogger("ml-scorer")


def clickhouse(sql: str, body: bytes | None = None):
    # best_effort: scored_ts is ISO 8601 with a trailing Z, which the default 'basic' parser refuses.
    params = {'query': sql, 'date_time_input_format': 'best_effort'}
    req = urllib.request.Request(f"{CH_URL}/?{urllib.parse.urlencode(params)}", data=body,
                                 headers={"Authorization": CH_AUTH}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.read()


def metrics_summary(bundle: Path) -> dict | None:
    """Copied from the bundle's metrics.json, never computed here (contracts/LIVE_API.md 4.6)."""
    try:
        m = json.loads((bundle / "metrics.json").read_text())
    except (OSError, ValueError):
        return None
    c = m.get("combined", {})
    return {"source": "model-export", "split": m.get("scope"), "rows": c.get("n"), "precision": c.get("precision"),
            "recall": c.get("recall"), "f1": c.get("f1"), "pr_auc": c.get("pr_auc"),
            "per_class": None, "xgboost": m.get("xgboost")}


def web_metrics(bundle: Path) -> dict | None:
    """The web model's own test results (ml/web/train.py), in the same shape. It has no fixed precision: that depends
    on how many attacks there are among the visits."""
    try:
        m = json.loads((bundle / "metrics.json").read_text(encoding="utf-8"))
        r = m["contenders"][m["model"]]
    except (OSError, ValueError, KeyError):
        return None
    return {"source": "model-export", "split": "attacks built to slip past the rules, never trained on",
            "rows": r["evasion attacks"]["of"], "precision": None, "recall": r["evasion attacks"]["share"], "f1": None,
            "pr_auc": None, "per_class": None, "false_alarms": r["new ordinary visits"]["share"]}


class Heartbeat:
    def __init__(self, models: list[dict]):
        """models: one {name, model_id, version, trained_at, metrics, totals, waiting} each; `totals` is the scorer's own
        counter, `waiting` what to say until it has scored something. A model that didn't load has no totals."""
        import psycopg
        from psycopg.types.json import Jsonb
        self.Jsonb = Jsonb
        for _ in range(60):
            try:
                self.conn = psycopg.connect(DATABASE_URL, autocommit=True)
                break
            except Exception as e:
                log.warning("postgres not ready (%s)", e)
                time.sleep(2)
        self.conn.execute(MODELS_SQL)
        self.models = models
        self.loaded_at = utc_iso()
        self.last, self.before = 0.0, {}

    def beat(self, now: float):
        if now - self.last < HEARTBEAT_EVERY_S:
            return
        span = max(1e-6, now - self.last) if self.last else HEARTBEAT_EVERY_S
        self.last = now
        for m in self.models:
            self._beat(m, span)
        HEARTBEAT_FILE.touch()

    def _beat(self, m: dict, span: float):
        totals = m["totals"] or {"scored": 0, "not_scorable": 0}
        before = self.before.get(m["name"], {"scored": 0, "not_scorable": 0})
        rate = {k: round((totals[k] - before[k]) / span, 2) for k in ("scored", "not_scorable")}
        self.before[m["name"]] = dict(totals)
        detail = None if totals["scored"] else m["waiting"]
        self.conn.execute(
            "INSERT INTO ml_models (name, model_id, version, trained_at, loaded_at, last_heartbeat_at, detail, metrics, "
            "scored_per_sec, not_scorable_per_sec) VALUES (%s, %s, %s, %s, %s, now(), %s, %s, %s, %s) "
            "ON CONFLICT (name) DO UPDATE SET model_id = EXCLUDED.model_id, version = EXCLUDED.version, "
            "trained_at = EXCLUDED.trained_at, loaded_at = EXCLUDED.loaded_at, last_heartbeat_at = now(), detail = EXCLUDED.detail, metrics = EXCLUDED.metrics, "
            "scored_per_sec = EXCLUDED.scored_per_sec, not_scorable_per_sec = EXCLUDED.not_scorable_per_sec",
            (m["name"], m["model_id"], m["version"], m["trained_at"], self.loaded_at if m["totals"] else None, detail,
             self.Jsonb(m["metrics"]), rate["scored"], rate["not_scorable"]))


def load_web() -> tuple[WebScorer | None, dict]:
    """The web model and its heartbeat entry. If it can't load, model 1 keeps running and the dashboard says why."""
    try:
        model = WebModel()
        web = WebScorer(model)
        return web, {"name": "WEB", "model_id": model.model_id, "version": model.version, "trained_at": model.info["trained_at"],
                     "metrics": web_metrics(model.bundle), "totals": web.totals,
                     "waiting": f"Running; no visits to {model.site} yet."}
    except Exception as e:
        log.exception("the web model could not be loaded")
        return None, {"name": "WEB", "model_id": None, "version": None, "trained_at": None, "metrics": None, "totals": None,
                      "waiting": f"Could not be loaded: {e}"[:300]}


def main():
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    atde = ATDE()
    scorer = Scorer(atde)
    clickhouse(ML_SCORES_SQL)
    # Tables made before the replay `source` field existed get the column too: ClickHouse refuses
    # rows with unknown fields, so without it the first replay batch would fail.
    clickhouse("ALTER TABLE netra.ml_scores ADD COLUMN IF NOT EXISTS source LowCardinality(String) DEFAULT ''")
    web, web_entry = load_web()
    beat = Heartbeat([{"name": "ATDE", "model_id": atde.model_id, "version": atde.version, "trained_at": None,
                       "metrics": metrics_summary(atde.bundle), "totals": scorer.totals,
                       "waiting": "Running; no flow records received yet (docs/ML_INTEGRATION.md)."}, web_entry])
    consumer = Consumer({"bootstrap.servers": BOOTSTRAP, "group.id": GROUP, "auto.offset.reset": "latest",
                         "enable.auto.commit": False, "allow.auto.create.topics": True})
    producer = Producer({"bootstrap.servers": BOOTSTRAP})
    consumer.subscribe(TOPICS)
    log.info("scoring %s with %s (1 s micro-batches)", ", ".join(TOPICS), " and ".join(filter(None, (atde.model_id, web_entry["model_id"]))))
    try:
        while True:
            msgs = consumer.consume(num_messages=BATCH_MAX, timeout=BATCH_S)
            now = time.time()
            rows, last = [], {}
            for m in msgs:
                if m.error():
                    continue
                try:
                    rows.append(json.loads(m.value()))
                except (ValueError, TypeError):  # not JSON, or an empty message
                    pass
                last[(m.topic(), m.partition())] = m
            if rows:
                alerts, scores = scorer.batch(rows, now)
                if web:
                    web_alerts, web_scores = web.batch(rows, now)
                    alerts, scores = alerts + web_alerts, scores + web_scores
                if scores:
                    clickhouse("INSERT INTO netra.ml_scores FORMAT JSONEachRow",
                               "\n".join(json.dumps(s) for s in scores).encode())
                for a in alerts:
                    producer.produce(ALERT_TOPIC, key=a["ip"], value=json.dumps(a, separators=(",", ":")))
                if producer.flush(30):
                    raise RuntimeError("alerts not delivered; not committing")
            if last:
                consumer.commit(offsets=[TopicPartition(t, p, m.offset() + 1) for (t, p), m in last.items()], asynchronous=False)
            beat.beat(now)
    finally:
        consumer.close()


if __name__ == "__main__":
    main()
