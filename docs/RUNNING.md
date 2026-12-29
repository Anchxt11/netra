# Running NETRA

Everything you need to run it, attack it and check it. For the overview, see the [README](../README.md).

You need Docker with Compose, and about 15 GB of free disk and 5 GB of free memory (estimates). The commands use `make`; each one is a plain `docker compose` command you can read in the [Makefile](../Makefile).

## Start it
```bash
make up      # the core: Redpanda, processor, ClickHouse, Postgres, API, models, scheduled jobs
make lab     # real attacks: a vulnerable shop behind NETRA's gateway, two attackers and ordinary visitors
```
Or, instead of the lab, simulated traffic:
```bash
make sim
```
Run one or the other, not both: they play overlapping attacks in different ways. (`make lab-full` runs both on purpose.)

Then start the dashboard:
```bash
cd frontend
npm ci
npm run dev:live     # http://localhost:5174
```
The development accounts are in `api/app/settings.py`. Set your own in `.env` before you open anything to a network (see `.env.example`).

| address | what it is |
|---|---|
| http://localhost:5174 | the dashboard |
| http://localhost:8000/docs | the API |
| http://localhost:8080 | Redpanda Console: topics and messages, live |
| http://localhost:8888 | the vulnerable shop, through its gateway (lab only) |
| http://localhost:8889 | the second site, through its own gateway (`make site2` only) |

Every port answers this machine only. The shop is full of holes on purpose: never put it on a network.

## Everyday commands
```bash
make logs                # the core services
make lab-logs            # the lab
make gateway-logs        # what the gateway sends NETRA, one line per request
make lag                 # how far the processor is behind (0 is good)
make clickhouse-counts   # how many events are stored
make auto-off            # stop the background attacks (make auto-on starts them again)
make down                # stop everything, keep the data
make clean               # stop everything and DELETE all data
```

## Launch an attack
```bash
make attack SCENARIO=brute_force
make attack-full         # every core attack, one after the other
make attack-evasion      # every evasion attack
```

**Core attacks:** real HTTP requests from the attacker containers.

| scenario | tool | what it does |
|---|---|---|
| `web_scan` | ffuf | tries many hidden paths and parameters |
| `brute_force` | ffuf | guesses one account's password |
| `credential_stuffing` | ffuf | tries leaked passwords on many accounts |
| `http_flood` | ab | floods the site over 50 connections |
| `sqli` | sqlmap | SQL injection on the product search |
| `data_exfiltration` | curl | downloads large files |
| `account_takeover` | curl | signs in successfully from a high-risk country |
| `ssrf` | curl | makes the server call cloud-metadata and internal addresses |

**Evasion attacks:** built to slip past the rules, to see what the rules miss.

| scenario | rule it avoids | how |
|---|---|---|
| `evasion_low_slow_brute` | `brute_force` | at most 4 wrong passwords a minute |
| `evasion_distributed_cred` | `credential_stuffing`, `brute_force` | many passwords on one account, at most 4 a minute |
| `evasion_obfuscated_sqli` | `web_scan` | encoded SQL injection |
| `evasion_xss_traversal` | none exists | encoded scripts and path tricks |
| `evasion_slowloris` | `http_flood` | few, very slow connections |
| `evasion_idor_enum` | `web_scan` | counts through record numbers |
| `evasion_slow_exfil` | `data_exfiltration` | downloads in pieces under 50 MB |
| `evasion_account_enum` | `suspicious_login` | finds accounts through the password reset |

**Abuse:** slow, from one address, and mostly requests any visitor could make once. No rule covers these. They were written for the exam of the model that watches web visitors ([ML_WEB.md](ML_WEB.md)).

| scenario | what it does |
|---|---|
| `abuse_fake_accounts` | opens one account after another |
| `abuse_review_spam` | leaves the same advert as a review under many products |
| `abuse_coupon_guess` | tries discount codes |
| `abuse_basket_hoard` | puts the whole stock in a basket, so nobody else can buy it |
| `abuse_reset_guess` | guesses the security answer that resets someone's password |
| `abuse_carding` | tries card after card on one account, to see which work |
| `abuse_scraping` | copies the catalogue at a reader's pace |

**Simulated attacks** (`make sim`, no real requests): `brute_force`, `credential_stuffing`, `account_takeover`, `web_scan`, `data_exfiltration`, `admin_abuse`, `http_flood`.

## Approve a fix and watch it happen
Two fixes are carried out by NETRA itself: slow an address down, or block it, for an hour. The rest are advice for a person.

1. Start `make up`, `make lab` and the dashboard, and sign in.
2. Attack: `make attack SCENARIO=http_flood`. The incident appears in the queue.
3. Open **Fix**. The card says what else came from that address. Press **Slow down** or **Block**: the fix lasts an hour.
4. The gateway confirms within a few seconds. Attack again: the attacker gets 429 or 403, and the count of stopped requests goes up.
5. **Undo** puts the address back at once.

How it works, how to connect another site, and what it can't do: [GATEWAY.md](GATEWAY.md).

## The detection rules
Twelve YAML files in [`rules/sigma`](../rules/sigma), inspired by the Sigma format.

| rule | severity | fires on |
|---|---|---|
| `brute_force` | high | 5 failed logins in 60 s from one address |
| `credential_stuffing` | high | failed logins on 10 different accounts in 60 s from one address |
| `distributed_stuffing` | high | failed logins on 20 different accounts in 60 s at one server, from any address |
| `suspicious_login` | medium | a failed login on an admin account |
| `web_scan` | high | 10 probing requests in 60 s from one address |
| `ssrf` | critical | a request that points the server at an internal or cloud-metadata address |
| `excessive_requests` | medium | 100 requests in 60 s from one address, not counting pictures, scripts, styles and fonts |
| `http_flood` | critical | 200 requests of any kind in 30 s from one address |
| `data_exfiltration` | critical | one transfer over 50 MB |
| `privilege_escalation` | high | a `sudo` command |
| `malicious_process` | critical | reverse shells, reading password files, download-and-run |
| `suspicious_ip` | high | an address on the watch list |

How to write one:
- **Fields** can be nested: `features.process_has_shadow: true`.
- **Modifiers** change the comparison: `|contains`, `|startswith`, `|endswith`, `|regex`, `|gt`, `|gte`, `|lt`, `|lte`, `|in`.
- **`condition`** is `all` or `any`.
- **`timeframe` and `count`** make it a window. `distinct: user` counts different users instead of events, and `group_by: host` counts per server instead of per address.
- Windows use the time in the event, not the time it arrived, so a backlog doesn't look like a burst.

The full format is in [`contracts/rule_schema.yaml`](../contracts/rule_schema.yaml).

## Tests
```bash
pip install -r tests/requirements.txt    # Python 3.12
pytest

cd frontend && npm ci && npm test
```
They need no Docker: the database tests start a small real Postgres by themselves. Only the gateway's own tests build and run its container; without Docker they are skipped. GitHub runs the same tests on every push ([`tests.yml`](../.github/workflows/tests.yml)).

Three more checks run on the live system, with real attacks and visitors:
```bash
make gateway-check              # the gateway's promises: how fast a fix works, and what happens when NETRA stops (2 minutes)
python ml/web/live_check.py     # every attack once: which rules fired, and when the AI noticed (5 minutes)
node ml/web/chrome_check.mjs    # real Chrome browsers go shopping: does the AI leave them alone? (12 minutes)
```

## The dashboard without a backend
```bash
cd frontend
npm ci
npm run dev              # http://localhost:5173, on a simulated feed
```
Add `?demo=1` to the address of the dashboard for three scripted scenarios (Shift+A, Shift+B, Shift+F; Shift+R resets).

`npm run live-backend` starts a small stand-in for the API: the real simulator and the real rules, without Docker. Then `npm run dev:live` opens the dashboard on it. It needs Python with `pyyaml`.

## Builds fail with "network is unreachable"
If a build stops at `load metadata for docker.io/library/python:3.12-slim` with `dial tcp [2600:...]:443: connect: network is unreachable`, your network finds Docker Hub over IPv6 but can't reach it that way. Running containers aren't affected. In order of preference:
1. Use another network (a phone hotspot usually works) and run the command again.
2. On Linux, prefer IPv4: add the line `precedence ::ffff:0:0/96  100` to `/etc/gai.conf`, then run `sudo systemctl restart docker`.
3. Or turn IPv6 off in Docker: put `{ "ipv6": false, "ip6tables": false }` in `/etc/docker/daemon.json` and restart Docker. If the file exists, add the two keys instead of replacing it.
4. Or download the images on another network (`docker compose --profile lab --profile replay pull`) and build without `--pull`.
