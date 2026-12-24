# Running NETRA

Everything you need to run it, attack it and check it. For the overview, see the [README](../README.md).

You need Docker with Compose, and about 15 GB of free disk and 5 GB of free memory (estimates). The commands use `make`; each one is a plain `docker compose` command you can read in the [Makefile](../Makefile).

## Start it
```bash
make up      # the core: Redpanda, processor, ClickHouse, Postgres, API, models, scheduled jobs
make lab     # real attacks: a vulnerable shop behind nginx, two attackers and a normal visitor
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
| http://localhost:8888 | the vulnerable shop (lab only) |

Every port answers this machine only. The shop is full of holes on purpose: never put it on a network.

## Everyday commands
```bash
make logs                # the core services
make lab-logs            # the lab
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

**Simulated attacks** (`make sim`, no real requests): `brute_force`, `credential_stuffing`, `account_takeover`, `web_scan`, `data_exfiltration`, `admin_abuse`, `http_flood`.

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
| `excessive_requests` | medium | 100 requests in 60 s from one address |
| `http_flood` | critical | 200 requests in 30 s from one address |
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
They need no Docker: the database tests start a small real Postgres by themselves. GitHub runs the same tests on every push ([`tests.yml`](../.github/workflows/tests.yml)).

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
