"""The web model on the live stream: events.enriched rows of its own site -> alerts and ml_scores rows.

No Redpanda, ClickHouse or Postgres here (see main.py), so tests/test_web_model.py runs it on plain rows.
It judges only the site it was trained on, and only real requests: normal looks different on every site, so a score
for another one would mean nothing. A new site needs its own model, or runs on the rules alone (docs/GATEWAY.md).
"""
import json
import logging
import uuid
from pathlib import Path

from ml.web.features import Windows

from .core import AI_ALERT_COOLDOWN_S, utc_iso

STREAM = "web_visitors"

log = logging.getLogger("ml-scorer.web")


def exam_results(bundle: Path) -> dict | None:
    """The model's exam (ml/web/train.py), in the shape of GET /models. No precision: that depends on how many of the
    visits are attacks, and the exam's share is not a real site's."""
    try:
        m = json.loads((bundle / "metrics.json").read_text(encoding="utf-8"))
        r = m["contenders"][m["model"]]
        attacks, harmless = r["all attacks"], r["harmless visits"]
    except (OSError, ValueError, KeyError):
        return None
    return {"source": "model-export", "split": "exam: new recording, used once", "rows": attacks["of"] + harmless["of"],
            "precision": None, "recall": attacks["share"], "f1": None, "pr_auc": None, "per_class": None,
            "false_alarms": harmless["share"]}


class WebScorer:
    def __init__(self, model, cooldown_s: float = AI_ALERT_COOLDOWN_S):
        self.model, self.cooldown_s = model, cooldown_s
        self.windows = Windows()
        self.last_alert: dict[str, float] = {}
        self.totals = {"scored": 0, "not_scorable": 0, "alerts": 0}

    def batch(self, rows: list[dict], now: float) -> tuple[list[dict], list[dict]]:
        """Judge every visitor who did something in this second. Returns (alerts, ml_scores rows)."""
        latest: dict[str, dict] = {}
        for row in rows:
            if not isinstance(row, dict) or (row.get("source"), row.get("host")) != ("gateway", self.model.site):
                continue
            ip = self.windows.add(row)
            if ip is None:
                self.totals["not_scorable"] += 1
            elif ip not in latest or row.get("rule_hits") or not latest[ip].get("rule_hits"):
                latest[ip] = row  # the visitor's last request, or the last one a rule flagged
        alerts, scores = [], []
        for ip, row in latest.items():
            try:
                verdict = self.model.judge(self.windows.window(ip))
            except Exception:  # one odd visitor must not stop the service
                log.exception("visitor %s could not be judged; skipped", ip)
                self.totals["not_scorable"] += 1
                continue
            if verdict is None:
                continue
            self.totals["scored"] += 1
            by_rule = bool(row.get("rule_hits"))
            # 0 to 1, with 0.5 exactly on the alert line, like model 1's
            scaled = round(verdict["score"] / (verdict["score"] + self.model.line), 4) if verdict["score"] > 0 else 0.0
            scores.append({
                "event_id": str(row["event_id"]), "stream_name": STREAM, "model": self.model.model_id, "scored_ts": utc_iso(),
                "anomaly_score": scaled, "risk_score": verdict["rank"], "is_anomaly": int(verdict["is_anomaly"]),
                "family": "UNKNOWN", "probability": None, "rule_flagged": int(by_rule), "src_ip": ip,
                "reasons": json.dumps(verdict["reasons"]),
            })
            if not verdict["is_anomaly"] or now - self.last_alert.get(ip, float("-inf")) < self.cooldown_s:
                continue
            self.last_alert[ip] = now
            alerts.append({
                "alert_id": str(uuid.uuid4()), "rule_id": None, "model": self.model.model_id,
                "severity": "low",  # it says "unusual", not which attack (contracts/LIVE_API.md 5.1)
                "event_ids": [str(row["event_id"])], "created_ts": utc_iso(), "ip": ip, "user": row.get("user") or "-",
                "host": row.get("host") or "-", "class": "anomaly", "probability": None, "anomaly_score": scaled,
                "risk_score": verdict["rank"], "reasons": [{**r, "baseline": None} for r in verdict["reasons"]],
                "rule_flagged": by_rule,
            })
            self.totals["alerts"] += 1
        self.windows.forget_idle()
        for ip in [ip for ip, t in self.last_alert.items() if now - t > 10 * self.cooldown_s]:
            del self.last_alert[ip]
        return alerts, scores
