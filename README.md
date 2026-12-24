# NETRA

**A live security dashboard that ranks attacks by how much time is left to stop them.**

> ### 🏆 Winner, Microsoft Hackathon (Student Edition), Challenge 34, October 2026
> The task was a security dashboard in near real time. We built the whole thing: real attack tools hitting a real server, a streaming pipeline that gets events on screen in under a second, two machine-learning models, and a dashboard that tells you what to do first. **It won.**

[**Try the live demo**](https://netrafrontend.vercel.app) (simulated traffic, nothing to install) · [Run it yourself](docs/RUNNING.md) · [How good are the models?](docs/ML_EVAL.md)

![The NETRA dashboard: a ranked list of incidents, the time left on the worst one, how it escalated, and the live feed](docs/images/dashboard.webp)

## The idea
Security teams don't lack alerts. They lack an order to work in. Sort by severity alone, and a serious alert from an hour ago sits above one that can still be stopped.

NETRA gives every incident a clock and ranks by three things at once:

> **risk = how bad × how sure × how soon**

- **Time left.** Every incident shows how long there is to act. The window for each type of attack is our own estimate, not an industry figure.
- **Reasons, not just scores.** Each step that raised an incident's score is on screen, with the evidence.
- **Three fixes, ranked.** Each names the evidence behind it. Nothing runs until a person approves.
- **It says when it's fine.** A rush of ordinary customers is shown as "judged normal", with the reason. (Simulated feed only, so far.)

| Fixes with their reasons | On a phone |
|---|---|
| ![Three suggested fixes, each with its evidence, and buttons to approve or reject](docs/images/fixes.webp) | <img src="docs/images/phone-incident.webp" alt="One incident on a phone" width="240"> |

*Screenshots show the built-in simulated feed.*

## How it works
```mermaid
flowchart LR
  A["Attack lab<br/>vulnerable shop, real attack tools"] --> R[("Redpanda<br/>event stream")]
  S["Traffic simulator"] --> R
  R --> P["Processor<br/>12 detection rules"]
  P --> R
  R --> M["Anomaly model<br/>firewall and network logs"]
  R --> C[("ClickHouse<br/>event history")]
  R --> API["FastAPI<br/>REST and WebSocket"]
  PG[("Postgres<br/>alerts, users, approvals")] <--> API
  F["Fix recommender"] --> API
  API --> D["React dashboard"]
```

| part | built with |
|---|---|
| Streaming | Redpanda (Kafka-compatible), Vector, Python |
| Storage | ClickHouse for events, PostgreSQL for alerts and approvals |
| API | FastAPI, WebSocket, JWT sign-in |
| Machine learning | scikit-learn Isolation Forest, SHAP for the reasons, TF-IDF classifier with MITRE ATT&CK and D3FEND |
| Dashboard | React 19, TypeScript, Vite, ECharts |
| Reporting | Power BI views on a read-only account |

## Measured, not promised
| what | result |
|---|---|
| Event to screen, 100 events/s and 100 dashboards open | **0.38 s** for 95% of events (target: 5 s) |
| Event to screen, 10 events/s and 1 dashboard | 0.56 s for 95% of events |
| A flood of 6,961 real requests, counted at every step | every count within 2 of the original |
| Automated tests | 212: 149 for the services and models, 63 for the dashboard |

Speed was measured on one Azure machine (4 processors, 16 GB) on 8 October 2026. Method and gaps: [docs/SLA.md](docs/SLA.md).

**The models, honestly**
- **The anomaly model works on Cisco firewall logs and not on AWS network logs.** On Cisco test data it caught all 577 incidents, where flagging rows at random caught 26%. It also raises many false alarms: 93% of the rows it flags aren't malicious. On AWS data it does no better than chance.
- **It doesn't score web traffic.** Attacks on the lab's web shop are caught by the rules.
- **The fix recommender** had at least one correct fix in its top three for 85% of 140 test techniques. "Correct" means the public knowledge bases list that fix, and it draws on the same sources.

Every number, including the bad ones: [docs/ML_EVAL.md](docs/ML_EVAL.md).

## Try it
**Only the dashboard**, on simulated traffic (needs Node 22):
```bash
cd frontend
npm ci
npm run dev          # http://localhost:5173
```

**Everything, with real attacks** (needs Docker):
```bash
make up                              # the pipeline, databases, API and models
make lab                             # a vulnerable shop to attack
make attack SCENARIO=brute_force     # attack it
cd frontend && npm ci && npm run dev:live     # http://localhost:5174
```
All 16 attacks, all 12 rules, tests and troubleshooting: [docs/RUNNING.md](docs/RUNNING.md).

## Security
- Every port answers the local machine only. The public setup refuses to start without its own passwords.
- Password guessing is slowed per account and per address. Passwords are stored with Argon2.
- Removing someone's access takes effect on their next request.
- The attack lab is vulnerable on purpose. Never put it on a network.

## What's in the repo
| folder | what it holds |
|---|---|
| `frontend/` | the dashboard |
| `api/` | REST and WebSocket API, sign-in, approvals |
| `processor/`, `rules/` | the detection engine and its rules |
| `ml/`, `ml_scorer/`, `src/` | the two models, their evaluation, and the service that runs them |
| `ops/` | scheduled jobs: health checks, reports, Power BI data |
| `lab/`, `simulator/`, `replay/` | real attacks, simulated traffic, recorded traffic |
| `contracts/` | the message formats the parts agree on |
| `docs/` | guides and measurements |

## Team
Mana Sharma · Anchit Gupta · Japtej Singh Bhullar · Harshita · Aleena Ansari · Gaurang
