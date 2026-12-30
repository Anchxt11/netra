# NETRA API

How the dashboard, the gateways and NETRA's own services talk to each other. The backend (`api/`, `processor/`, `ops/`, `ml_scorer/`) and the dashboard (`frontend/`) both follow this file. To change a shape, change it here first, then in the code on both sides.

Unless it says otherwise, the numbers in the examples are made up to show the shape. They are not results.

---

## 1. At a glance

### REST
| method | path | who | what |
|---|---|---|---|
| POST | `/auth/login` | anyone | sign in |
| GET | `/auth/me` | any user | who is signed in |
| GET, POST | `/users` | admin | list and create accounts |
| GET | `/events/recent` | any user | the latest events |
| GET | `/alerts/recent` | any user | the latest alerts |
| GET | `/incidents`, `/incidents/{id}` | any user | alerts with their status, notes and owner |
| PATCH | `/incidents/{id}` | any user | change them |
| GET | `/freshness` | anyone | how fresh the stored data is |
| GET | `/health` | anyone | whether the API and its connections are up |
| GET | `/config` | any user | settings and alert lines |
| PUT | `/config/{key}` | admin | change one |
| GET | `/kpi`, `/kpi/alerts` | any user | the five live figures, and their alerts |
| GET | `/models` | any user | which models are running |
| GET | `/jobs`, `/jobs/runs` | any user | the scheduled jobs |
| GET | `/ops/alerts` | any user | what is wrong with NETRA itself |
| POST | `/crie/recommend` | any user | the recommended fixes for one incident |
| GET | `/gateway`, `/gateway/effect` | any user | the gateways and their fixes; what an address did |
| POST | `/gateway/fixes` | any user | approve a fix that NETRA carries out |
| DELETE | `/gateway/fixes/{id}` | any user | undo it |
| POST | `/gateway/sync` | a gateway | fetch the approved fixes, report back |

"Any user" means a signed-in analyst or admin.

### WebSocket messages (server to browser)
| type | when |
|---|---|
| `hello` | right after signing in |
| `events` | every 250 ms, when there are events |
| `alert` | a new alert was stored |
| `incident_update` | someone changed an incident |
| `kpi` | every 5 s |
| `kpi_alert` | a KPI alert opens, changes level or clears |
| `ops_alert` | something in NETRA fails, changes level or recovers |
| `job_runs` | a scheduled job finished |
| `models` | a model's status, version or metrics changed |
| `gateway` | a gateway or one of its fixes changed |
| `pong` | reply to `ping` |

After signing in, the browser sends only the text `ping`. Everything else it does (decisions, alert lines) goes through REST.

---

## 2. Conventions (all routes and messages)

- **Addresses.** REST `http://localhost:8000`, WebSocket `ws://localhost:8000/ws`. The dashboard reads `VITE_API_URL` and `VITE_WS_URL`. Interactive docs: `http://localhost:8000/docs`.
- **Signing in.** REST: header `Authorization: Bearer <JWT>`. WebSocket: the first message, `{"type": "auth", "token": "<JWT>"}`, within 10 s (not in the address: addresses end up in logs). Roles: `analyst`, `admin` (an analyst who can also change users and settings). Tokens last 60 minutes. Development accounts are in `api/app/settings.py`; set your own before anything public (`docker-compose.azure.yaml` refuses to start without them). With no `JWT_SECRET`, the API signs with a random key, so a restart signs everyone out.
- **Field names** are snake_case. The dashboard converts them to its own camelCase types.
- **Times** are ISO 8601 strings in UTC, ending in `Z` or `+00:00`. Clients accept both.
- **Units.** Rates are ratios from 0 to 1, not percentages. Bytes are bytes. Durations carry their unit in the field name (`_ms`, `_seconds`).
- **`null` means not measured or not known.** The dashboard shows PENDING for it. Never send 0 for unknown.
- **`"-"` as a user** means no account.
- **Real or simulated.** An event with `source: "gateway"` is a real request that passed a site's gateway, and `host` is that site's name (`juice-shop` in `make lab`). Any other source is the traffic simulator.
- **Errors**: an HTTP status and `{"detail": "<message>"}`. 401 = not signed in, or the token expired. 403 = wrong role. 404 = not found. 409 = conflict. 422 = bad request body. 503 = ClickHouse or a model is not available.
- **WebSocket envelope.** Every message is `{"type": "<type>", "data": <data>, "server_ts": "<time>"}`, sometimes with extra top-level fields (`dropped` on `events`). `pong` has no `data`. Clients ignore types they do not know.
- **Slow browsers.** Each client has a queue of 500 messages. When it is full, the oldest message is dropped.
- **The simulated feed** in the dashboard produces the same data as this file, so the same screens run on either.

---

## 3. REST

### 3.1 `POST /auth/login`
```json
{"username": "analyst", "password": "<password>"}
```
Answer 200:
```json
{
  "access_token": "<JWT>",
  "token_type": "bearer",
  "expires_in": 3600,
  "user": {"id": 2, "username": "analyst", "role": "analyst"}
}
```
Wrong name or password, or an inactive account: 401 `{"detail": "Invalid credentials"}`. After 5 wrong passwords for one account (or 30 in all) from one address within 5 minutes: 429, with the seconds to wait in `Retry-After`.

### 3.2 `GET /auth/me`
```json
{"id": 2, "username": "analyst", "role": "analyst"}
```

### 3.3 `GET /users`, `POST /users` (admin)
`GET` returns every account:
```json
[
  {"id": 1, "username": "admin", "role": "admin", "is_active": true,
   "created_at": "2026-10-07T08:00:01.120000+00:00", "last_login": "2026-10-07T09:02:44.310000+00:00"}
]
```
`POST` takes `{"username": "<3 to 64 characters>", "password": "<8 to 128 characters>", "role": "analyst"}` (`analyst` or `admin`, default `analyst`) and answers 201 with `id, username, role, is_active, created_at`. Name taken: 409.

### 3.4 `GET /events/recent?limit=100`
`limit` 1 to 1000, default 100. Newest first, by the time ClickHouse stored them. Each item is an enriched event: the 16 fields of the raw event ([raw_event.schema.json](raw_event.schema.json)), what the processor adds, and `stored_ts`:
```json
[
  {
    "event_id": "7d9a3c2e-1b4f-4e8a-9c61-0f2d5b8e4a17",
    "event_ts": "2026-10-07T09:15:02.417000+00:00",
    "source": "auth",
    "user": "maria.silva",
    "ip": "203.0.113.24",
    "event_type": "login",
    "severity": "low",
    "status": "failure",
    "host": "auth-01",
    "bytes_out": 312,
    "process": "",
    "method": "POST",
    "path": "/login",
    "http_status": 401,
    "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
    "response_ms": 161,
    "features": {"is_failure": true, "is_login": true, "bytes_out": 312},
    "risk_score": 0.1,
    "rule_hits": "[\"brute_force\"]",
    "processed_ts": "2026-10-07T09:15:02.431000+00:00",
    "stored_ts": "2026-10-07T09:15:02.962000+00:00"
  }
]
```
- `features` is an object with 24 keys, listed in `processor/features.py` (shortened here).
- `rule_hits` is JSON text here (`"[\"brute_force\"]"`, or `"[]"`) and an array in the `events` message. Clients accept both.
- `severity` is the raw event's own flag (`low` or `medium`), not an incident's severity.
- `risk_score` comes from hand-written weights in the processor. It is not a model, and the dashboard never shows it as one.
- ClickHouse down: 503 `{"detail": "ClickHouse unavailable: <error type>"}`.

### 3.5 `GET /alerts/recent?limit=50`
`limit` 1 to 500, default 50. Newest first, one row per alert: the incident row of 3.6 without `assigned_to`, `notes` and `updated_ts`.

### 3.6 `GET /incidents?status=&severity=&limit=50&offset=0`
`status`: `open`, `acknowledged` or `resolved`. `severity`: `low`, `medium`, `high` or `critical`. `limit` 1 to 500. Newest first. Each item is an **incident row**. The backend stores one row per alert, and the dashboard groups them into incidents (`frontend/src/data/backend/correlate.ts`):
```json
[
  {
    "id": 412,
    "alert_id": "c1f04b9e-3a51-4d6f-8f0e-2b7a9d1c5e33",
    "rule_id": "brute_force",
    "model": null,
    "title": null,
    "severity": "high",
    "event_ids": ["7d9a3c2e-1b4f-4e8a-9c61-0f2d5b8e4a17"],
    "status": "open",
    "assigned_to": null,
    "notes": null,
    "created_ts": "2026-10-07T09:15:02.433000+00:00",
    "updated_ts": "2026-10-07T09:15:02.480000+00:00"
  }
]
```
Every row also has the alert's own fields: `ip`, `user`, `host`, `class`, `probability`, `anomaly_score`, `risk_score` and `reasons` (section 5). `title` is `null` for NETRA's own rules and models: the dashboard names the incident.

### 3.7 `GET /incidents/{id}`
The incident row plus `payload`: the original alert, exactly as it arrived. 404 if there is no such incident.

### 3.8 `PATCH /incidents/{id}`
Any of `status` (`open`, `acknowledged`, `resolved`; not `null`), `notes` (text), `assigned_to` (a user id), and `related_ids` (up to 5,000 ids: the other alerts of the same incident on the dashboard). Related rows get the same `status` in the same transaction, but not the `notes`, so a decision is counted once. An empty body is a 400.

It answers with the updated row, and sends it and every related row that changed to all clients as `incident_update`. The dashboard records an approved fix this way: the decision goes in `notes` of the incident's first alert, and all its alerts become `acknowledged`.

### 3.9 `GET /freshness?minutes=`
No sign-in, so a load test can poll it. `minutes` 1 to 240; the default is the setting `freshness_window_minutes` (5). It measures `stored_ts - event_ts` over that time:
```json
{
  "window_minutes": 5,
  "events": 1500,
  "avg_events_per_sec": 5.0,
  "p50_seconds": 0.9,
  "p95_seconds": 1.8,
  "max_seconds": 2.4,
  "sla_p95_seconds": 5.0,
  "seconds_since_last_event": 0.4,
  "status": "ok",
  "computed_at": "2026-10-07T09:15:05.002000+00:00"
}
```
`status`: `ok`; `breach` (p95 above the setting `freshness_sla_p95_seconds`); `stalled` (nothing stored for more than 10 s, or twice the target if that is longer); `no_data` (no events in that time; the timing fields are then `null`). ClickHouse down: 503. The dashboard polls it every 5 s.

### 3.10 `GET /health`
```json
{"status": "ok", "postgres": true, "consumers": {"events": true, "alerts": true}, "ws_clients": 3}
```
`status` is `degraded` when Postgres or either Redpanda consumer is down. The dashboard polls it every 10 s.

### 3.11 `GET /config`, `PUT /config/{key}` (PUT: admin)
`GET` returns every setting: `{"freshness_sla_p95_seconds": 5, "freshness_window_minutes": 5, "kpi.events_per_sec.warn": 50, ...}`. `PUT` with `{"value": <any JSON>}` creates or replaces one and answers `{"key": "...", "value": ...}`.

The KPI lines are `kpi.<name>.warn` and `kpi.<name>.crit` (names in 4.1), a number of 0 or more, or `null` for no line. Anything else under `kpi.` is refused: 422, with the reason in `detail`. The API adds the starting values at its first start and never overwrites an admin's:

| KPI | warn | crit |
|---|---|---|
| `events_per_sec` | 50 | 100 |
| `login_failure_rate` | 0.2 | 0.4 |
| `http_5xx_rate` | 0.02 | 0.05 |
| `bytes_out_per_min` | 200000000 | 1000000000 |
| `rule_hit_rate` | 0.05 | 0.15 |

A changed line shows up in the next `kpi` message.

---

## 4. KPIs, operations, models and fixes

### 4.1 `kpi` (WebSocket, every 5 s) and `GET /kpi`
Five figures from ClickHouse, over the last minute and the last 5 minutes, by `stored_ts`:

| name | value | unit | `null` when |
|---|---|---|---|
| `events_per_sec` | events ÷ seconds | `events/s` | never (0 is a real reading) |
| `login_failure_rate` | failed sign-ins ÷ all sign-ins | `ratio` | there were no sign-ins |
| `http_5xx_rate` | requests answered with a server error ÷ all requests | `ratio` | there were no requests |
| `bytes_out_per_min` | bytes sent ÷ minutes | `bytes/min` | never |
| `rule_hit_rate` | events with at least one rule hit ÷ all events | `ratio` | there were no events |

```json
{
  "type": "kpi",
  "data": {
    "computed_at": "2026-10-07T09:15:05.002000+00:00",
    "kpis": [
      {"name": "events_per_sec", "unit": "events/s", "value_1m": 11.8, "value_5m": 10.4,
       "warn": 50, "crit": 100, "level": "ok", "alert_id": null},
      {"name": "login_failure_rate", "unit": "ratio", "value_1m": 0.46, "value_5m": 0.21,
       "warn": 0.2, "crit": 0.4, "level": "crit", "alert_id": 7},
      {"name": "http_5xx_rate", "unit": "ratio", "value_1m": 0.004, "value_5m": 0.003,
       "warn": 0.02, "crit": 0.05, "level": "ok", "alert_id": null},
      {"name": "bytes_out_per_min", "unit": "bytes/min", "value_1m": 18350000, "value_5m": 9120000,
       "warn": 200000000, "crit": 1000000000, "level": "ok", "alert_id": null},
      {"name": "rule_hit_rate", "unit": "ratio", "value_1m": 0.031, "value_5m": 0.012,
       "warn": 0.05, "crit": 0.15, "level": "ok", "alert_id": null}
    ]
  },
  "server_ts": "2026-10-07T09:15:05.010000+00:00"
}
```
- All five are always there, in this order.
- `value_1m` is compared with the lines; `value_5m` is context. `level` is this reading's own level: `crit` or `warn` when `value_1m` reaches that line, otherwise `ok`, and `no_data` when `value_1m` is `null`. All five alert when the value rises. A feed that goes quiet is caught by `/freshness` and by the health watch (4.5).
- `alert_id` is this KPI's open `kpi_alert`, or `null`. `level` can be `crit` with no alert yet: one reading does not open an alert.
- When ClickHouse cannot be read, no message is sent for that reading.

`GET /kpi?minutes=15` (`minutes` 1 to 60) fills the figures and their trend after a reload:
```json
{
  "latest": {"computed_at": "2026-10-07T09:15:05.002000+00:00", "kpis": ["...the same five objects as the message"]},
  "history": [
    {"computed_at": "2026-10-07T09:00:05.001000+00:00",
     "values": {"events_per_sec": 10.9, "login_failure_rate": 0.05, "http_5xx_rate": 0.003,
                "bytes_out_per_min": 8800000, "rule_hit_rate": 0.009}}
  ]
}
```
`history` holds each KPI's `value_1m`, one entry per reading, oldest first. `latest` is `null` before the first reading.

### 4.2 `kpi_alert` (WebSocket) and `GET /kpi/alerts`
One row per alert, in the Postgres table `kpi_alerts`. The whole row is sent every time it changes.
```json
{
  "type": "kpi_alert",
  "data": {
    "id": 7,
    "kind": "threshold",
    "origin": "api",
    "kpi": "login_failure_rate",
    "level": "crit",
    "state": "firing",
    "value": 0.46,
    "threshold": 0.4,
    "window": "1m",
    "started_at": "2026-10-07T09:15:00.004000+00:00",
    "updated_at": "2026-10-07T09:15:05.002000+00:00",
    "cleared_at": null
  },
  "server_ts": "2026-10-07T09:15:05.012000+00:00"
}
```
When it clears, the same row comes again with `"state": "cleared"` and `cleared_at` set. `value` is the reading that caused the latest change, and `threshold` the line for `level` at that moment.

The rules (`api/app/kpi_rules.py`, tested in `tests/test_kpi.py`):
1. A reading at `warn` or `crit` is a breach. A reading at `ok` is normal. `no_data` counts as neither.
2. An alert opens after **2 breaches in a row**, at the lower of the two levels.
3. While it is open, 2 readings in a row at the other level move it there.
4. It clears after **2 normal readings in a row**.
5. At most one open alert per KPI.
6. A line changed through `PUT /config` applies from the next reading.

**Kind `sla`** is raised by the dashboard itself: the browser measures how long events take to reach the screen, and a minute above the target ([docs/SLA.md](../docs/SLA.md)) opens a local alert of the same shape, with `"id": null`, `"origin": "browser"`, `"kpi": "time_to_screen_p95"`, and `value` and `threshold` in seconds. The same target broken on the server comes as an `ops_alert` (4.4).

`GET /kpi/alerts?state=firing&limit=50`: `state` is `firing` (default) or `all`; `limit` 1 to 500. Newest first.

### 4.3 The live traffic chart
It has no message of its own: the dashboard counts the `events` messages (`frontend/src/data/backend/traffic.ts`). For every second it shows how many events were normal, how many a rule flagged (`rule_hits` is not empty), and how many alerts a model raised. Events the API skipped under heavy load (`dropped`) count as normal, because the browser never saw their verdict. The list next to the chart shows up to 6 flagged and 5 normal events of each second.

### 4.4 `ops_alert` (WebSocket) and `GET /ops/alerts`
What is wrong with NETRA itself. The `ops` service keeps one row per alert in the Postgres table `ops_alerts`, and the whole row is sent every time it changes.
```json
{
  "type": "ops_alert",
  "data": {
    "id": 31,
    "kind": "health",
    "source": "clickhouse",
    "level": "crit",
    "state": "firing",
    "message": "ClickHouse is not answering.",
    "detail": {"failed_checks": 3, "error": "URLError: <urlopen error [Errno 111] Connection refused>"},
    "job_run_id": 90211,
    "started_at": "2026-10-07T09:20:10.004000+00:00",
    "updated_at": "2026-10-07T09:20:10.004000+00:00",
    "cleared_at": null,
    "webhook": {"delivered": true, "status": 204, "at": "2026-10-07T09:20:10.380000+00:00"}
  },
  "server_ts": "2026-10-07T09:20:10.390000+00:00"
}
```
| kind | raised by | `source` | opens | clears |
|---|---|---|---|---|
| `health` | `health_watch` | `api`, `postgres`, `clickhouse`, `kafka_lag`, `processor`, `ml_scorer` | 3 failed checks in a row (30 s) | 3 passed checks in a row |
| `job_failed` | any other job | the job's name | a run ends `failed` | the next run of that job does not |
| `sla_breach` | `sla_check` | `sla_check` | the freshness target missed in 2 checks in a row (60 s) | met in 2 checks in a row |

- `level`: `crit` when something is down or failed, `warn` when it is degraded (for example, the processor is falling behind).
- `message` is one plain sentence. The same text goes to the webhook.
- `job_run_id` is the run that opened or last changed it, or `null`.
- `webhook` is `null` when `ALERT_WEBHOOK_URL` is not set. Otherwise it says how the latest delivery went. The webhook is called when an alert opens and when it clears; Slack, Teams and Discord accept its body.

`GET /ops/alerts?state=firing&limit=50`: `state` is `firing` (default) or `all`; `limit` 1 to 500. Newest first.

### 4.5 `job_runs` (WebSocket), `GET /jobs` and `GET /jobs/runs`
Every run of a scheduled job is a row in the Postgres table `job_runs`. When one finishes, it is sent:
```json
{
  "type": "job_runs",
  "data": [
    {
      "id": 90212,
      "job": "sla_check",
      "started_at": "2026-10-07T09:20:30.010000+00:00",
      "finished_at": "2026-10-07T09:20:30.052000+00:00",
      "duration_ms": 42,
      "status": "ok",
      "detail": "Within the SLA.",
      "result": {"p95_seconds": 1.8, "sla_p95_seconds": 5, "status": "ok", "breach": false}
    }
  ],
  "server_ts": "2026-10-07T09:20:30.060000+00:00"
}
```
`data` is a list, usually of one run. `status` is `ok`, `failed` or `skipped`. `detail` is a short plain sentence (the error, for a failure). `result` is the job's own output, or `null`.

| job | when | does | `result` when `ok` |
|---|---|---|---|
| `health_watch` | every 10 s | checks the API, Postgres, ClickHouse, the processor, its backlog in Redpanda, and `ml-scorer`; `failed` if any check fails | `{"checks": {"api": true, "postgres": true, "clickhouse": true, "processor": true, "kafka_lag": true, "ml_scorer": true}, "kafka_lag": 12}` |
| `sla_check` | every 30 s | compares the freshness p95 with its target. A miss is still an `ok` run: the check worked | as above |
| `bi_rollup` | every 60 s | copies the last finished minutes from ClickHouse into Postgres for Power BI ([docs/POWER_BI.md](../docs/POWER_BI.md)) | `{"minutes": 10}` |
| `daily_report` | daily 06:00 | yesterday's freshness and incidents, into the table `daily_reports` | `{"report_id": 12, "date": "2026-10-06"}` |
| `model_retrain` | daily 02:00 | runs `ml/train.py` where there is one; otherwise `skipped` | the script's last line, if it is JSON |
| `data_retention` | daily 03:00 | deletes rows older than their retention | `{"deleted": {"job_runs": 8640}}` |

Daily times are in the `ops` service's `TZ` (default UTC). Times in messages are always UTC.

`GET /jobs` gives one entry per job:
```json
[
  {"job": "sla_check", "schedule": "every 30 s", "last_run": {"id": 90212, "job": "sla_check", "...": "as above"},
   "next_run_at": "2026-10-07T09:21:00+00:00", "consecutive_failures": 0}
]
```
`last_run` is `null` for a job that has never run.

`GET /jobs/runs?job=&status=&limit=50`: `job` and `status` filter; `limit` 1 to 500. Newest first, a list of runs.

### 4.6 `models` (WebSocket) and `GET /models`
Which models are running. The list is always complete and replaces what the client had. The metrics in this example are the models' own:
```json
{
  "type": "models",
  "data": [
    {
      "name": "ATDE",
      "model_id": "atde-1.0.0",
      "version": "1.0.0",
      "status": "ready",
      "trained_at": null,
      "loaded_at": "2026-12-29T09:00:12.400000+00:00",
      "last_heartbeat_at": "2026-12-29T09:21:05.010000+00:00",
      "detail": null,
      "metrics": {
        "source": "model-export", "split": "Isolation Forest stage, test split, rows not caught by rules", "rows": 57517,
        "precision": 0.1435, "recall": 0.6752, "f1": 0.2367, "pr_auc": 0.1635, "per_class": null
      },
      "scored_per_sec": 11.6
    },
    {
      "name": "WEB",
      "model_id": "web-1.0.0",
      "version": "1.0.0",
      "status": "ready",
      "trained_at": "2026-12-29T08:39:48.606000+00:00",
      "loaded_at": "2026-12-29T09:00:12.400000+00:00",
      "last_heartbeat_at": "2026-12-29T09:21:05.010000+00:00",
      "detail": null,
      "metrics": {
        "source": "model-export", "split": "exam: new recording, used once", "rows": 384,
        "precision": null, "recall": 0.8696, "f1": null, "pr_auc": null, "per_class": null, "false_alarms": 0.0274
      },
      "scored_per_sec": 4.2
    },
    {
      "name": "CRIE", "model_id": "crie-unversioned-f924f6e1", "version": "unversioned-f924f6e1", "status": "ready",
      "trained_at": null, "loaded_at": "2026-12-29T09:00:20.100000+00:00", "last_heartbeat_at": null,
      "detail": null, "metrics": null, "scored_per_sec": null
    }
  ],
  "server_ts": "2026-12-29T09:21:05.020000+00:00"
}
```
- `ATDE` watches network logs ([docs/ML_EVAL.md](../docs/ML_EVAL.md)), `WEB` watches web visitors ([docs/ML_WEB.md](../docs/ML_WEB.md)), `CRIE` recommends fixes.
- `model_id` is exactly the `model` value on that model's alerts.
- `status`: `pending` (not started, or still loading), `ready`, `offline` (no heartbeat for 15 s) or `failed` (`detail` says why).
- `trained_at` and `metrics` are copied from the files that ship with each model. A figure those files do not have is `null`.
- `scored_per_sec` is measured between two heartbeats, 5 s apart.
- The message is sent when anything but `last_heartbeat_at` and `scored_per_sec` changes. `GET /models` returns the same list.

### 4.7 `POST /crie/recommend`: the fixes for one incident
CRIE **only recommends**: the answer is a list for an analyst. "Approve fix" records the decision and a person does the fix, except for `rate_limit_traffic` and `block_source_ip` on a site with a connected gateway: approving those sends them to the gateway (4.8).

```json
{
  "incident_id": "0131",
  "attack_type": "brute_force",
  "mitre_technique": "T1110.001",
  "severity": 4,
  "detected_by": "rule",
  "rules": ["brute_force", "suspicious_login"],
  "model": null,
  "context": {"src_ips": ["172.30.0.10"], "usernames": ["admin@juice-sh.op"], "hosts": ["juice-shop"], "dst_ip": null, "domain": null}
}
```
- `severity` is 1 to 5 (low 2, medium 3, high 4, critical 5). `detected_by` is `rule`, `ai` or `both`.
- `model` is a detection model's verdict, or `null`: `{"attack_family", "confidence", "is_unknown", "if_score", "top3"}`.

Answer 200, either three fixes (this is CRIE's real answer to the request above, shortened to the first):
```json
{
  "version": "crie-unversioned-f924f6e1",
  "fixes": [
    {"action_id": "reset_credentials", "name": "Reset Credentials", "d3fend": {"id": "D3-RIC", "name": "Reissue Credential"},
     "confidence": 0.9705, "rank": 1,
     "reasons": [{"feature": "knowledge_base_evidence", "value": 1.0, "contribution": 0.75},
                 {"feature": "ml_probability", "value": 0.8821, "contribution": 0.2205}],
     "provenance": ["MITRE ATT&CK", "Elastic Detection Rules", "D3FEND"], "human_approval_required": true}
  ],
  "human_approval_required": true
}
```
or, when it cannot recommend with enough evidence, the fallback:
```json
{"version": "crie-unversioned-f924f6e1", "fallback": {"technique": "T9999", "mitigations": []}, "human_approval_required": true}
```
- `confidence` is 0.75 × the evidence in public knowledge bases + 0.25 × the model's probability. The first two `reasons` are exactly those two parts.
- On a fallback, the dashboard lists MITRE's standard mitigations for the `technique` from its own table. When CRIE answers with which is in [docs/ML_EVAL.md](../docs/ML_EVAL.md).
- `version` names the model file by its hash.
- The same incident with the same input within 60 s gets the cached answer.

Errors: 401 when not signed in, 422 for a body of another shape, and **503 while CRIE is loading or if it failed to load**, with the reason in `detail`. The API itself stays up.

### 4.8 The gateway: approved fixes that NETRA carries out ([docs/GATEWAY.md](../docs/GATEWAY.md))
Two fixes, `slow` and `block`, each for one address at one site and for a limited time. The API keeps the list; each site's gateway asks for its part every 2 s.

For people (signed in, analyst or admin):

| call | does |
|---|---|
| `GET /gateway` | the state: `{"sites": [...], "fixes": [...]}`, below |
| `GET /gateway/effect?site=juice-shop&address=172.30.0.10&address=...` | what those addresses (1 to 50) did there in the last 24 h: `{"hours": 24, "requests": 412, "failed": 398, "accounts": 2, "last_5_min": 400}`. `accounts` = different accounts that signed in from there. 503 without ClickHouse |
| `POST /gateway/fixes` | approve: `{"site", "addresses" (1 to 50), "action": "slow" or "block", "minutes" (1 to 1440, default 60), "incident_id", "suggested_by"}`. 201: `{"fixes": [...], "refused": [{"address", "why"}]}` |
| `DELETE /gateway/fixes/{id}` | undo: the fix, now ended. 404 when it is not in force any more |

`POST /gateway/fixes` answers 409 with a sentence in `detail` when nothing was put on the list: the site has no connected gateway, every address is on its never-touch list or is no visitor's address, or 500 fixes are already in force there. A new fix for an address replaces the one it had.

The `gateway` message carries the same state, whole, whenever anything but `last_seen_at` changed:
```json
{
  "type": "gateway",
  "data": {
    "sites": [{"site": "juice-shop", "version": "1.0", "never_touch": ["172.30.0.100"], "slow_rate": "30r/m",
               "last_seen_at": "2026-12-27T10:00:04.120000+00:00", "status": "connected"}],
    "fixes": [{"id": 12, "site": "juice-shop", "address": "172.30.0.10", "action": "block", "incident_id": 481,
               "suggested_by": null, "approved_by": "analyst", "approved_at": "2026-12-27T09:55:01.000000+00:00",
               "expires_at": "2026-12-27T10:55:01.000000+00:00", "in_force_at": "2026-12-27T09:55:02.400000+00:00",
               "ended_at": null, "ended_by": null, "stopped": 1204}]
  },
  "server_ts": "2026-12-27T10:00:04.130000+00:00"
}
```
- `status` is `offline` after 15 s without a call. `fixes`: in force first, then those that ended in the last hour, newest first.
- `in_force_at` is set when the gateway says so. Until then the fix is approved, not in force.
- `ended_by` is a username, `"<username> (replaced)"`, or `"time"`. `suggested_by` is the CRIE version that recommended it, or `null` when the analyst chose it.

For gateways: `POST /gateway/sync` with `Authorization: Bearer <gateway key>` (401 otherwise; this key opens no other route).
```json
{"site": "juice-shop", "version": "1.0", "never_touch": ["172.30.0.100"], "slow_rate": "30r/m", "active": [12], "stopped": {"12": 1204}}
```
Answer: every fix that should be in force at that site, so a gateway that restarts or misses a call is right again at the next one:
```json
{"fixes": [{"id": 12, "address": "172.30.0.10", "action": "block", "seconds_left": 3297}]}
```
`stopped` counts since the fix came into force (totals, so a repeated report changes nothing). `seconds_left`, not a time of day, so the two clocks don't have to agree.

---

## 5. Alerts and incidents

### 5.1 The alert on the topic `alerts` (from the processor and `ml-scorer` to the API)
| field | type | from a rule | from a model |
|---|---|---|---|
| `alert_id` | string | uuid | uuid |
| `rule_id` | string or `null` | the rule's id | `null` |
| `model` | string or `null` | `null` | `"atde-<version>"` or `"web-<version>"` |
| `severity` | `low`, `medium`, `high`, `critical` | the rule's | from the table below |
| `event_ids` | string[] | the event | the event that was scored |
| `created_ts` | time | yes | yes |
| `ip`, `user`, `host` | string | the event's | the event's, or the network line's two addresses |
| `class` | string | | the attack family, or `"anomaly"` when the model only says "unusual" |
| `probability` | 0 to 1, or `null` | | how sure it is of that family |
| `anomaly_score` | 0 to 1 | | how unusual: above 0.5 raises the alarm, for both models |
| `risk_score` | 0 to 1 | | the share of the model's reference rows (ATDE) or ordinary visits (WEB) that were no more unusual than this one |
| `reasons` | list | | up to 3, the strongest first |
| `rule_flagged` | true or false | | a rule had already flagged the same event: the model's view is attached to it |

- `ip`, `user` and `host` are on every alert, so the dashboard can group alerts without looking up their events.
- An `"anomaly"` with no open incident to join becomes "Unusual activity" when it comes from the web model, and nothing when it comes from ATDE.
- Each reason is `{"feature", "value", "baseline", "contribution", "sentence"}`: the measurement's name, its value now, the usual value (or `null`), how much it added to the score, and the same thing as a sentence.
- How severe a model's alert is:

  | `probability` | severity |
  |---|---|
  | 0.90 or more | `high` |
  | 0.75 to 0.90 | `medium` |
  | below 0.75 | `low` |
  | class `"anomaly"` | `low` |

  A model alone never raises `critical`. That level stays with the rules, which a person can read.

A model's alert (a real one, for a recorded firewall line):
```json
{
  "alert_id": "592bcd27-5dc4-46aa-9e1f-3d27a5f68379",
  "rule_id": null,
  "model": "atde-1.0.0",
  "severity": "low",
  "event_ids": ["69277"],
  "created_ts": "2026-12-30T10:49:44.006Z",
  "ip": "10.33.114.142",
  "user": "-",
  "host": "100.64.29.127",
  "class": "anomaly",
  "probability": null,
  "anomaly_score": 0.66434,
  "risk_score": 0.9856,
  "reasons": [
    {"feature": "nports_600s", "value": 0.0, "contribution": 1.224513, "sentence": "nports 600s = 0", "baseline": null}
  ],
  "rule_flagged": false,
  "source": "replay"
}
```
(`reasons` is shortened to one here. `source` is only there on replayed traffic.)

A rule's alert:
```json
{
  "alert_id": "c1f04b9e-3a51-4d6f-8f0e-2b7a9d1c5e33",
  "rule_id": "brute_force",
  "model": null,
  "severity": "high",
  "event_ids": ["7d9a3c2e-1b4f-4e8a-9c61-0f2d5b8e4a17"],
  "created_ts": "2026-10-07T09:15:02.433Z",
  "ip": "203.0.113.24",
  "user": "maria.silva",
  "host": "auth-01"
}
```

### 5.2 The incident row (API to dashboard)
The row of 3.6 with the alert's `ip`, `user`, `host`, `class`, `probability`, `anomaly_score`, `risk_score` and `reasons`, each `null` when the alert had none. The `alert` and `incident_update` messages, `GET /incidents`, `GET /incidents/{id}` and `GET /alerts/recent` all carry them.

---

## 6. WebSocket messages

### `hello`: right after signing in
```json
{"type": "hello", "data": {"username": "analyst", "role": "analyst"}, "server_ts": "2026-10-07T09:14:58.120000+00:00"}
```
No `auth` message within 10 s, or an invalid or expired token: the server closes with code **4401** and the dashboard signs out.

### `events`: every 250 ms, when there are events
```json
{"type": "events", "data": ["...enriched events, as in 3.4"], "server_ts": "2026-10-07T09:15:02.650113+00:00", "dropped": 0}
```
- At most 200 events per message. `dropped` counts the ones skipped under heavy load (the oldest).
- Here `rule_hits` is an array and there is no `stored_ts`: these events come straight from Redpanda, before ClickHouse.

### `alert`: a new alert was stored
`data` is the incident row (5.2). A repeated `alert_id` is stored and sent once.

### `incident_update`: someone changed an incident
`data` is the incident row after a `PATCH /incidents/{id}`.

### `pong`: reply to the text `ping`
```json
{"type": "pong", "server_ts": "2026-10-07T09:15:10.000400+00:00"}
```

---

## 7. Connecting and reconnecting (what the dashboard does)
1. Open the WebSocket, send `{"type": "auth", "token": "<JWT>"}` and wait for `hello`. Retry a closed socket after 1 s, 2 s, 4 s and so on, up to 10 s. Code 4401 means sign in again.
2. Fill the screen over REST, in parallel: the latest events and alerts, the KPIs and their alerts, the jobs, the ops alerts, the models and the gateways. Whatever does not answer shows PENDING.
3. Apply live messages as they come. A row that arrives both by REST and by WebSocket is the same row: match on `alert_id` or `id`.
4. Poll `GET /freshness` every 5 s and `GET /health` every 10 s.

---

## 8. Behind the API

### Redpanda topics
| topic | written by | read by | one message is |
|---|---|---|---|
| `events.gateway` | Vector, from the gateways' logs | `normalizer` | a gateway's log line |
| `events.raw` | `normalizer`, the simulator | the processor | a raw event ([raw_event.schema.json](raw_event.schema.json)) |
| `events.enriched` | the processor | the API, `ml-scorer`, ClickHouse | an enriched event ([enriched_event.json](enriched_event.json)) |
| `flows.raw` | the flow replay | `ml-scorer` | a firewall or network log line |
| `alerts` | the processor, `ml-scorer` | the API | an alert (5.1, [alert.json](alert.json)) |

Each has 3 partitions and keeps messages for an hour. Events and alerts carry the visitor's address as their key, so what one visitor does stays in order.

### Tables
| where | tables |
|---|---|
| ClickHouse `netra`, kept for 2 days | `events_raw`, `events`, `ml_scores` (every model score), `events_errors` (messages that could not be read) |
| Postgres, written by the API | `users`, `incidents`, `config`, `kpi_alerts`, `gateway_sites`, `gateway_fixes` |
| Postgres, written by `ops` | `job_runs`, `ops_alerts`, `ops_jobs`, `daily_reports`, `bi_traffic_minute` and the views in the schema `bi` |
| Postgres, written by `ml-scorer` | `ml_models` (a heartbeat per model, every 5 s) |

`api/db/init.sql` runs only on an empty database. Tables added later are in `api/app/schema.py`, which the API applies at every start.

The `ops` service announces each finished job and each alert with `pg_notify` on the channel `ops_events`; the API listens there and passes them on to the browsers.
