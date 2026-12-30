# How the dashboard works

React and TypeScript, in `frontend/`. How it looks: [DESIGN.md](DESIGN.md). What the API sends it: [contracts/LIVE_API.md](../../contracts/LIVE_API.md). How to start everything: [docs/RUNNING.md](../../docs/RUNNING.md).

## One screen, two sources
Every page reads its data through one interface, `DataSource` ([`src/data/source.ts`](../src/data/source.ts)). Two sources fill it, and the pages are the same on both:

| source | code | used |
|---|---|---|
| the simulated feed | [`src/data/mockEngine.ts`](../src/data/mockEngine.ts) | by default. It runs entirely in the browser, and the top bar says "Simulated feed" |
| the real backend | [`src/data/backend/`](../src/data/backend) | with `VITE_DATA_SOURCE=ws`, or the `:live` commands below |

## Which incident comes first
Every incident answers three questions with three numbers, which are never merged:

| question | number | where it comes from |
|---|---|---|
| How bad is it, if it's real? | severity, 1 to 5 | the rule, or the type of attack |
| How sure are we? | attention, 0 to 100 | the points of every signal, added up |
| How long do we have? | time left | a window for each type of attack |

The queue is ordered by all three together ([`src/lib/rank.ts`](../src/lib/rank.ts)): **risk = how bad × how sure × how soon.**
```
bad  = severity / 5                       0.2 to 1
sure = attention / 100                    0 to 1
soon = 0.5 + 0.5 × (1 - share of the time left)     0.5 when fresh, 1.0 at the deadline
risk = bad × sure × soon                  climbs while the incident waits
```
| tier | when |
|---|---|
| ACT NOW | risk 0.45 or more, and attention 50 or more |
| ACT SOON | risk 0.20 or more |
| WATCH | everything else, and anything with attention under 30 |

Within a tier, the higher risk comes first, then the one with less time left.
- **Multiplying** means an incident has to be serious, well-evidenced and urgent to reach the top. A severe alert with hardly any evidence can't outrank a well-evidenced one.
- **Urgency starts at 0.5** and doubles by the deadline, so an incident that waits climbs by itself.
- **Tiers** say where to stop reading.
- **Nothing is hidden:** the incident prints its own sum, such as `SEV 5/5 × ATTN 1.00 × URGENCY 0.50`.

Worked examples, the same ones [`tests/rank.test.ts`](../tests/rank.test.ts) checks:

| incident | severity | attention | time left | risk | tier |
|---|---|---|---|---|---|
| credential stuffing, account taken over | 5 | 100 | all of it | 0.50 | ACT NOW |
| HTTP flood, just started | 4 | 70 | 90% | 0.31 | ACT SOON |
| the same flood, later | 4 | 70 | 20% | 0.50 | ACT NOW |
| data exfiltration, thin evidence | 5 | 45 | 50% | 0.34 | ACT SOON |
| brute force | 3 | 60 | 30% | 0.31 | ACT SOON |
| web scan | 2 | 40 | 50% | 0.12 | WATCH |

### Types of attack
From [`src/data/catalog.ts`](../src/data/catalog.ts). The times are NETRA's own estimates. On the real backend, the severity is the rule's own (low 2, medium 3, high 4, critical 5).

| attack | MITRE ATT&CK | severity | time to act | on the radar |
|---|---|---|---|---|
| Brute force | T1110.001 Password Guessing | 3, or 5 once a login worked | 10 min | IDENTITY |
| Credential stuffing | T1110.004 Credential Stuffing | 4 | 10 min | IDENTITY |
| Account takeover | T1078 Valid Accounts | 5 | 5 min | IDENTITY |
| Web scan and probing | T1595.003 Wordlist Scanning | 2, or 3 with an injection | 15 min | WEB |
| Server-side request forgery | T1552.005 Cloud Instance Metadata API | 5 | 10 min | WEB |
| HTTP flood | T1499.002 Service Exhaustion Flood | 4 | 3 min | FLOOD |
| Data exfiltration | T1567 Exfiltration Over Web Service | 5 | 10 min | DATA |
| Admin abuse | T1078.003 Local Accounts | 5 | 5 min | ADMIN |
| Unusual activity | none: the AI says "unusual", not which attack | 2 | 10 min | UNKNOWN |

**Heat** is how much of that time is left ([`src/lib/heat.ts`](../src/lib/heat.ts)): hot above 66%, warm above 33%, cool below that, stale at zero. Under 15% it counts as going cold.

**The radar** has a sector for each family, 60° apart. A dot's distance from the middle is the time left (the outer ring is 10 minutes), its size is the attention, its colour the heat ([`src/lib/family.ts`](../src/lib/family.ts)).

## From alerts to incidents
The backend stores one row per alert. The dashboard groups them into incidents ([`correlate.ts`](../src/data/backend/correlate.ts), tested in [`tests/correlate.test.ts`](../tests/correlate.test.ts)):
- **Same attack and same source: one incident.** The source is the address for logins and scans, the account for admin and data, and the whole site for floods.
- **One rule is one signal.** Repeats add points, up to double the rule's own.
- **Stuffing, not guessing:** an address that fails on 3 or more accounts. Such addresses join one campaign (signal SPRAY).
- **A campaign spread over many addresses** takes in every address with a failed login at that site within a minute of the alert, before or after.
- **Someone who mistypes and then gets in is left out:** fewer than 5 failures, all on one account that no other address is trying, and no alert about their address. This matters, because blocking acts on the incident's addresses.
- **Any other login that works** from an attacking address, into an account under attack, marks the account as taken over (signal IN, severity 5).
- **A failed admin login during a password attack,** or a data transfer by an admin already under suspicion, joins that incident.
- **The watch list** only adds to an open incident of that address.
- **The deadline** counts from the first alert. An approved incident is closed.

What each rule becomes ([`rules.ts`](../src/data/backend/rules.ts)):

| from the backend | shown as | type of attack | points | grouped by |
|---|---|---|---|---|
| `brute_force` | BF | brute force, or stuffing with 3 or more accounts | 20 | address |
| `credential_stuffing` | CS | credential stuffing | 20 | address |
| `distributed_stuffing` | DIST | credential stuffing | 30 | site |
| `suspicious_login` | ADM | admin abuse, or the login attack it is part of | 15 | account |
| `privilege_escalation` | SUDO | admin abuse | 20 | account |
| `malicious_process` | PROC | admin abuse | 30 | account |
| `data_exfiltration` | EXF | data exfiltration, or admin abuse if that admin is already open | 30 | account |
| `web_scan` | SCAN | web scan | 20 | address |
| `ssrf_metadata_probe` | SSRF | server-side request forgery | 30 | address |
| `excessive_requests` | RATE | HTTP flood | 15 | site |
| `http_flood` | FLOOD | HTTP flood | 25 | site |
| `suspicious_ip` | IOC | adds to that address's incident | 15 | address |
| the network model | ATDE | joins the incident of the same event or source. When it only says "unusual", it opens none | 20 | address |
| the web visitor model | WEB | the same, and "unusual" opens Unusual activity. If a rule names the attack later, the incident takes that name | 30 | address |

The processor's own `risk_score` comes from hand-written weights. It is not a model, so the dashboard never shows it as one.

## What else it does with the backend
- **Signing in:** analyst or admin. The session lives in the tab only and ends after 60 minutes.
- **Connecting:** a closed connection retries after 1, 2, 4 and up to 10 seconds. After a reload, the last 1,000 events and 500 alerts are replayed in the order they happened, so the screen shows what an open page shows.
- **Fixes:** 2 seconds after an incident last changed, the recommender is asked for its three fixes, and again only when the evidence changes. While it has none, the incident shows MITRE's standard mitigations. Approving "Slow down" or "Block" sends it to the site's gateway ([docs/GATEWAY.md](../../docs/GATEWAY.md)); the other fixes tell a person what to do.
- **Decisions** are written into the incident's first row in the backend, with who and when.
- **Its own health:** events per second as they arrive, freshness every 5 seconds, the server every 10. The feed counts as stalled after 5 seconds without events and as down after 15. Whatever isn't measured shows PENDING.

## The simulated feed
It plays seven types of attack, now and then something only the AI notices, and two busy moments that are not attacks: a flash crowd and a nightly backup. Those go to "Judged normal" with the checks they passed. Three of its four servers have a gateway, so an approved block comes into force, counts what it stops, and can be undone. Every address comes from the ranges reserved for documentation, and it says "Simulated feed" on every screen.

With `?demo=1` in the address, three scripted scenarios are on the keyboard ([`src/data/scenarios/demo.ts`](../src/data/scenarios/demo.ts)):

| keys | what happens |
|---|---|
| Shift+A | **Credential stuffing that turns into an account takeover.** One address tries 34 accounts, five more join in, the AI engine agrees, and a login works. The incident opens after 8 seconds, in WATCH, and is in ACT NOW 8 seconds later. Then the fixes arrive: MFA first. Blocking addresses isn't among them, because the attack is spread over several |
| Shift+B | **A flash crowd.** Traffic jumps fourfold for 20 seconds. Users, pages and logins look normal, so it is judged normal and no incident opens |
| Shift+F | **The feed fails.** Stalled at once, down after 5 seconds, back after 15 |
| Shift+R | reset |

## Run it
```bash
npm ci
npm run dev              # the simulated feed, http://localhost:5173
npm run dev:live         # the real backend, http://localhost:5174 (start it first: docs/RUNNING.md)
npm test
npm run build            # or build:live, for the real backend
```

**Without Docker:** `npm run live-backend` starts a stand-in for the API that runs the real simulator and the real rules in Python, with no databases. Then `npm run dev:live`. Its switches, for testing how the dashboard behaves when something goes wrong:

| `POST http://localhost:8000/_dev/…` | does |
|---|---|
| `stall?seconds=20` | the feed stalls |
| `drop` | every connection drops |
| `expire` | every session ends |
| `refuse-writes?seconds=30` | decisions can't be saved |
| `model?status=ready` | the network model's status: `ready`, `offline` or `pending` |
| `model-alert?ip=10.0.4.17` | one alert shaped like the network model's; add `&flag=<event id>` or `&class=<class>` |
| `crie?status=ready` | the recommender's status: `ready`, `pending` or `failed`. When ready, it answers with the example fixes from the API guide |
