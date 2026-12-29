# NETRA

**A live security dashboard that ranks attacks by how much time is left to stop them.**

> ### 🏆 Winner, Microsoft Hackathon (Student Edition), Challenge 34, October 2026
> The task was a security dashboard in near real time. We built the whole thing: real attack tools hitting a real server, a streaming pipeline that gets events on screen in under a second, two machine-learning models, and a dashboard that tells you what to do first. **It won.**

**Added since then:** a gateway that connects NETRA to any website and carries out two approved fixes, and an AI model that watches web visitors.

[**Try the live demo**](https://netrafrontend.vercel.app) (simulated traffic, nothing to install) · [Run it yourself](docs/RUNNING.md) · [Connect another site](docs/GATEWAY.md) · [How good are the models?](#measured-not-promised)

![The NETRA dashboard: a ranked list of incidents, the time left on the worst one, how it escalated, and the live feed](docs/images/dashboard.webp)

## The idea
Security teams don't lack alerts. They lack an order to work in. Sort by severity alone, and a serious alert from an hour ago sits above one that can still be stopped.

NETRA gives every incident a clock and ranks by three things at once:

> **risk = how bad × how sure × how soon**

- **Time left.** Every incident shows how long there is to act. The window for each type of attack is our own estimate, not an industry figure.
- **Reasons, not just scores.** Each step that raised an incident's score is on screen, with the evidence.
- **Three fixes, ranked.** Each names the evidence behind it. Nothing runs until a person approves.
- **Two of them really happen.** Approve "slow down" or "block", and NETRA's gateway in front of the site does it: for one address, for one hour, with one-click undo. The rest are advice for a person.
- **It fits other sites.** Connecting one takes a settings file, not new code. [How the gateway works](docs/GATEWAY.md).
- **It says when it's fine.** A rush of ordinary customers is shown as "judged normal", with the reason. (Simulated feed only, so far.)

| Fixes with their reasons | On a phone |
|---|---|
| ![Three suggested fixes, each with its evidence. One is approved: the address is blocked, 19 requests were stopped, and one button undoes it](docs/images/fixes.webp) | <img src="docs/images/phone-incident.webp" alt="One incident on a phone" width="240"> |

*Screenshots show the built-in simulated feed.*

## How it works
```mermaid
flowchart LR
  V["Visitors and<br/>real attack tools"] --> G["Gateway<br/>in front of each site"]
  G --> W["The site<br/>unchanged"]
  G --> R[("Redpanda<br/>event stream")]
  S["Traffic simulator"] --> R
  R --> P["Processor<br/>12 detection rules"]
  P --> R
  R --> M["Two anomaly models<br/>network logs, web visitors"]
  R --> C[("ClickHouse<br/>event history")]
  R --> API["FastAPI<br/>REST and WebSocket"]
  PG[("Postgres<br/>alerts, users, approvals")] <--> API
  F["Fix recommender"] --> API
  API --> D["React dashboard"]
  API -. "approved fixes" .-> G
```

| part | built with |
|---|---|
| Gateway | nginx with its own scripting module (njs) |
| Streaming | Redpanda (Kafka-compatible), Vector, Python |
| Storage | ClickHouse for events, PostgreSQL for alerts and approvals |
| API | FastAPI, WebSocket, JWT sign-in |
| Machine learning | scikit-learn (nearest neighbours, Isolation Forest), SHAP for the reasons, TF-IDF classifier with MITRE ATT&CK and D3FEND |
| Dashboard | React 19, TypeScript, Vite, ECharts |
| Reporting | Power BI views on a read-only account |

## Measured, not promised
| what | result |
|---|---|
| Event to screen, 100 events/s and 100 dashboards open | **0.38 s** for 95% of events (target: 5 s) |
| Event to screen, 10 events/s and 1 dashboard | 0.56 s for 95% of events |
| A flood of 6,961 real requests, counted at every step | every count within 2 of the original |
| An approved fix takes effect, 16 times on two different sites | **1.8 s**, longest 2.0 s |
| With NETRA switched off | a blocked address stays blocked (1,090 of 1,090 requests), everyone else gets the site (1,161 of 1,161) |
| Automated tests | 286: 195 for the services and models, 91 for the dashboard |

Speed to the screen was measured on one Azure machine (4 processors, 16 GB) on 8 October 2026, the fixes on a laptop on 29 December 2026. Method and gaps: [docs/SLA.md](docs/SLA.md), [docs/GATEWAY.md](docs/GATEWAY.md).

**The models, honestly**
- **The web visitor model** learned only what harmless visits look like, and was never trained on an attack. In its one exam it caught 80 of 92 attacks, where the rules alone caught 40, and wrongly flagged 8 of 292 harmless visits. It misses attacks of fewer than five requests, and a patient scraper. The visitors were scripts we wrote, so expect more false alarms on a real site.
- **The network model works on Cisco firewall logs and not on AWS network logs.** On Cisco test data it caught all 577 incidents, where flagging rows at random caught 26%. It also raises many false alarms: 93% of the rows it flags aren't malicious. On AWS data it does no better than chance.
- **The fix recommender** had at least one correct fix in its top three for 85% of 140 test techniques. "Correct" means the public knowledge bases list that fix, and it draws on the same sources.

Every number, including the bad ones: [web visitors](docs/ML_WEB.md), [network model and recommender](docs/ML_EVAL.md).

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
All 23 attacks, all 12 rules, tests and troubleshooting: [docs/RUNNING.md](docs/RUNNING.md).

## Security
- Every port answers the local machine only. The public setup refuses to start without its own passwords.
- Password guessing is slowed per account and per address. Passwords are stored with Argon2.
- Removing someone's access takes effect on their next request.
- The gateway asks NETRA for its orders, and understands only two. NETRA has no way into a site's network.
- The attack lab is vulnerable on purpose. Never put it on a network.

## What's in the repo
| folder | what it holds |
|---|---|
| `frontend/` | the dashboard |
| `api/` | REST and WebSocket API, sign-in, approvals |
| `gateway/`, `sites/`, `normalizer/` | the gateway in front of a site, one settings file per site, and its lines turned into events |
| `processor/`, `rules/` | the detection engine and its rules |
| `ml/`, `ml_scorer/`, `src/` | the three models, their tests, and the service that runs them |
| `ops/` | scheduled jobs: health checks, reports, Power BI data |
| `lab/`, `simulator/`, `replay/` | real attacks, simulated traffic, recorded traffic |
| `contracts/` | the message formats the parts agree on |
| `docs/` | guides and measurements |

## Team
Mana Sharma · Anchit Gupta · Japtej Singh Bhullar · Harshita · Aleena Ansari · Gaurang
