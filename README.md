# NETRA

**NETRA watches your website for attacks, tells you which one to deal with first, and carries out the fix you approve. It's made for organisations that have an IT person, but no security team.**

> ### 🏆 Winner, Microsoft Hackathon (Student Edition), Challenge 34, October 2026
> The task was a security dashboard in near real time. We built the whole thing: real attack tools hitting a real server, a streaming pipeline that gets events on screen in under a second, two machine-learning models, and a dashboard that tells you what to do first. **It won.**

**Added since the win:** a gateway that connects NETRA to any website and carries out two approved fixes, and an AI model that watches web visitors.

[**Watch the video**](docs/demo/netra_demo.mp4?raw=true) (67 seconds, 9 MB download) · [**Try the live demo**](https://netrafrontend.vercel.app) (simulated traffic, nothing to install) · [Connect your website](docs/GATEWAY.md) · [What comes next](docs/FUTURE_PLAN.md) · [Run it yourself](docs/RUNNING.md)

[![Watch the NETRA video, 67 seconds](docs/images/video.webp)](docs/demo/netra_demo.mp4?raw=true)

![The NETRA dashboard: a ranked list of incidents, the time left on the worst one, how it escalated, and the live feed](docs/images/dashboard.webp)

## The problem
The attacks that hit big companies also hit schools, clinics and small firms. There, the person who has to deal with them also runs the Wi-Fi and the printers.

- **They do get attacked.** In the UK, [73% of secondary schools, 88% of colleges and 98% of universities](https://www.gov.uk/government/statistics/cyber-security-breaches-survey-20252026/cyber-security-breaches-survey-20252026-education-institutions-findings) found a breach or attack within a year. For businesses it was 43%. In India, Check Point counts education as [the most attacked sector](https://www.tribuneindia.com/news/business/india-faces-over-3100-weekly-cyber-attacks-as-ai-drives-new-security-shift-report/).
- **They have no specialist.** [57% of UK businesses](https://www.gov.uk/government/publications/cyber-security-skills-in-the-uk-labour-market-2026/cyber-security-skills-in-the-uk-labour-market-2026) lack basic technical security skills. In 47%, the person responsible isn't confident dealing with a breach, and nobody outside does it for them.
- **More alerts won't help them.** Even organisations with more than 750 employees [never look into 42% of their alerts](https://www.microsoft.com/en-us/security/blog/2026/02/17/unify-now-or-pay-later-new-research-exposes-the-operational-cost-of-a-fragmented-soc/).

A small team needs three answers: **which one first, why, and what do I do now?**

## What a small IT team gets
| what it doesn't have | what NETRA does instead |
|---|---|
| Someone who knows which alert matters | One list, ranked by how bad, how sure and how soon. Every incident shows how much time is left to act |
| Someone who can explain it | Each step that raised an incident is on screen, with the evidence |
| Someone who knows the fix | Three suggestions, best first, each with its reason |
| Someone who can carry it out | Press "Slow down" or "Block", and about two seconds later NETRA's gateway does it at your website |
| Someone who writes a rule for every new attack | An AI model that learned how ordinary visitors behave, and speaks up when one doesn't |

"Slow down" and "Block" are the two fixes NETRA carries out itself. The others are advice for a person. The time left is our own estimate for each type of attack, not an industry figure.

| Fixes with their reasons | On a phone |
|---|---|
| ![Three suggested fixes, each with its evidence. One is approved: the address is blocked, 19 requests were stopped, and one button undoes it](docs/images/fixes.webp) | <img src="docs/images/phone-incident.webp" alt="One incident on a phone" width="240"> |

*Screenshots show the built-in simulated feed.*

### Safe to use without being an expert
- **Nothing happens without a person.** NETRA suggests, somebody approves. The record keeps who, when, and what it stopped.
- **You see the effect first.** Before you block an address, NETRA says how many requests and how many accounts came from it. One address can be a whole school.
- **Mistakes don't last.** Every fix ends by itself after an hour, and one button ends it at once.
- **Some addresses can't be blocked at all:** your own offices, your partners, whatever you put on the list.
- **If NETRA stops, your website doesn't.** We switched it off: every other visitor still got the site, and blocked addresses stayed blocked. Only the gateway has to keep running.
- **NETRA can't open or change your website.** The gateway takes two orders from it, slow down and block, and no others.

## Fits any company's website
NETRA connects through a **gateway**: a small server in front of the website that passes every request on. The website isn't changed and nothing is installed on it, whatever it's built with.

```mermaid
flowchart LR
  V["Your visitors"] --> G["NETRA's gateway"]
  G --> S["Your website<br/>unchanged"]
  G -- "what happens" --> N["NETRA"]
  N -- "what to do about it" --> P["You"]
  P -- "approve" --> N
  N -. "slow down or block" .-> G
```

Everything particular to a company goes in one settings file:
```ini
SITE=my-college
# where the website runs now
SITE_ADDRESS=http://10.0.0.5:8080
# where people sign in, the field with their name, and the answer that means it worked
SIGN_IN_PATH=/login
SIGN_IN_ACCOUNT=email
SIGN_IN_OK=302
# our own offices: never slowed down, never blocked
NEVER_TOUCH=203.0.113.0/24
# where NETRA is
NETRA_URL=http://api:8000
```

**We tried it on two applications that have nothing in common.** Only this file differs between them:

| | a web shop | a code-hosting tool |
|---|---|---|
| application | OWASP Juice Shop | Gitea |
| signing in | JSON, field `email` | web form, field `user_name` |
| answer to a wrong password | 401 | 200, and the form again |
| its settings | [`juice-shop.env`](sites/juice-shop.env) | [`forge.env`](sites/forge.env) |
| from approval to a blocked attacker | 1.8 s | 1.8 s |

You can also change what counts as an attack (12 rules in short text files, and you can add your own), how strict "slow down" is, and when a number on the dashboard turns to warning.

**What you need to start:** a Linux server (ours had 4 processors and 16 GB), the right to point your website's address at the gateway, and one person who decides. The AI model has to learn your own visitors before it can watch them; until then, the rules do. Step by step: [docs/GATEWAY.md](docs/GATEWAY.md).

## Who it's for
| who | what they run | an attack we ran for real, and what NETRA made of it |
|---|---|---|
| Schools and colleges | a portal where students and parents sign in | **Guessing passwords.** A rule caught it in 4 of 4 runs |
| Clinics and labs | appointments and results online | **Opening other people's records, one after another.** No rule covers it. The AI caught it in 4 of 4 runs, within 5 seconds |
| Shops and small firms | accounts, discount codes, stock | **Guessing discount codes.** No rule covers it. The AI caught it in 4 of 4 runs, within 12 seconds |
| Town offices and charities | forms and information | **Flooding the site with requests.** A rule caught it in 4 of 4 runs |

These attacks ran against the shop in our lab. No institution uses NETRA yet: that's the first step of the plan.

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

## What comes next
Today NETRA works in our lab, on one machine, against attacks we ran ourselves. Four steps take it to real institutions. Each ends with a test, and the next one starts when it passes.

| step | what it adds | it's done when |
|---|---|---|
| **1. One real institution** | NETRA learns the visitors of one real website, and at first only suggests | a month of results is published: false alarms, useful alerts, time to decide |
| **2. Made for one busy person** | a message on your phone when something needs you; a setup page instead of a settings file; sign-ins through Google and Microsoft | five people who have never seen NETRA each connect a website without our help |
| **3. Many institutions, one service** | separate accounts, data and keys for each; no single machine that can take it down | tests prove that no institution can see another's data |
| **4. More fixes, better eyes** | more fixes that really happen, approved and undone the same way; an AI that also judges groups of visitors | it passes a new exam, with attacks written by someone outside the team |

The details, and which of today's limits each step removes: [docs/FUTURE_PLAN.md](docs/FUTURE_PLAN.md).

## Under the hood
### How it works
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

### Try it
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

### Security
- Every port answers the local machine only. The public setup refuses to start without its own passwords.
- Password guessing is slowed per account and per address. Passwords are stored with Argon2.
- Removing someone's access takes effect on their next request.
- The gateway asks NETRA for its orders, and understands only two. NETRA has no way into a site's network.
- The attack lab is vulnerable on purpose. Never put it on a network.

### What's in the repo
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
| `docs/` | guides, measurements, the plan, and the video with [the source of every number in it](docs/demo/storyboard.md) |

## Team
Mana Sharma · Anchit Gupta · Japtej Singh Bhullar · Harshita · Aleena Ansari · Gaurang

## Credits
The video's soundtrack is *Da Fonk* by Mochakk, ft. Joni (Nervous Records, 2022). The copy here is silent, because the song isn't ours to share.
