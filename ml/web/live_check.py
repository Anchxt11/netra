"""The web model on the running system: real attacks between real visitors, and the alerts NETRA really raised.

    make up && make lab
    python ml/web/live_check.py               (5 minutes; needs Docker and nothing else)

Every attack type runs once, from an address of its own, while ordinary visitors shop. For each attack it prints which
rules fired and how long after the first request the model's alert was there, then how many ordinary visitors got one.
The lab's own background visitors and attacks stop meanwhile: they would use the same addresses.

This checks that the live service does what the test in train.py promises. It isn't a second test: one run of each
attack says little about how often it works. The attacks that take longer than this are stopped at the end.
"""
import argparse
import json
import time
from datetime import datetime, timezone

from record import ALONE, CORE, EVASION, NET, NEW, sh

FIRST = 30
QUICK = [name for name in CORE + EVASION + NEW if name not in ALONE]
HEAVY = ["evasion_slowloris", "http_flood"]  # these strain the shop, so they come last
VISITORS_AT = 100  # and up: the attacks have the addresses below
BACKGROUND = ["netra-benign-user-1", "netra-attacker2-1"]


def ask(*cmd) -> list[list[str]]:
    r = sh("docker", "exec", *cmd)
    if r.returncode:
        raise SystemExit(r.stderr)
    return [line.split("\t") for line in r.stdout.splitlines() if line]


def clickhouse(sql: str):
    return ask("clickhouse", "clickhouse-client", "-q", sql + " FORMAT TSV")


def postgres(sql: str):
    return ask("netra-postgres-1", "sh", "-c", f'''psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tA -F "$(printf '\\t')" -c "{sql}"''')


def attack(name: str, ip: str):
    sh("docker", "rm", "-f", f"netra-live-{name}")
    r = sh("docker", "run", "-d", "--rm", "--name", f"netra-live-{name}", "--network", NET, "--ip", ip, "netra-attacker", "attack-runner", name)
    if r.returncode:
        raise SystemExit(r.stderr)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--minutes", type=float, default=5)
    a.add_argument("--visitors", type=int, default=40, help="how many at the same time")
    o = a.parse_args()
    running = sh("docker", "ps", "--format", "{{.Names}}").stdout.split()
    paused = [c for c in BACKGROUND if c in running]
    if paused:
        sh("docker", "stop", *paused)
    try:
        check(o)
    finally:
        sh("docker", "rm", "-f", "netra-live-visitors", *(f"netra-live-{n}" for n in QUICK + HEAVY))
        if paused:
            sh("docker", "start", *paused)


def check(o):
    began = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    end = time.time() + o.minutes * 60
    sh("docker", "rm", "-f", "netra-live-visitors")
    r = sh("docker", "run", "-d", "--name", "netra-live-visitors", "--network", NET, "--ip", f"172.30.0.{VISITORS_AT}", "--cap-add", "NET_ADMIN",
           "-e", f"VISITORS={o.visitors}", "-e", f"VISITOR_FIRST={VISITORS_AT}", "-e", "VISITOR_LAST=249", "netra-benign-user")
    if r.returncode:
        raise SystemExit(r.stderr)
    where = {name: f"172.30.0.{FIRST + i}" for i, name in enumerate(QUICK + HEAVY)}
    time.sleep(20)
    for name in QUICK:
        attack(name, where[name])
    time.sleep(max(0, end - 100 - time.time()))
    attack(HEAVY[0], where[HEAVY[0]])
    time.sleep(max(0, end - 35 - time.time()))
    attack(HEAVY[1], where[HEAVY[1]])
    time.sleep(max(0, end - time.time()))
    visits = [json.loads(line) for line in sh("docker", "logs", "netra-live-visitors").stdout.splitlines() if line.startswith("{")]
    sh("docker", "stop", "-t", "1", "netra-live-visitors", *(f"netra-live-{n}" for n in where))
    time.sleep(8)  # the last lines are still on their way

    first = {ip: float(t) for ip, t in clickhouse(
        f"SELECT ip, toUnixTimestamp64Milli(min(event_ts)) / 1000 FROM netra.events WHERE host = 'juice-shop' AND event_ts >= '{began}' GROUP BY ip")}
    rules = {ip: hits for ip, hits in clickhouse(
        "SELECT ip, arrayStringConcat(arraySort(groupUniqArrayArray(JSONExtract(rule_hits, 'Array(String)'))), ', ') "
        f"FROM netra.events WHERE host = 'juice-shop' AND event_ts >= '{began}' GROUP BY ip")}
    alerts = {ip: (float(t), n) for ip, t, n in postgres(
        "SELECT payload->>'ip', extract(epoch FROM min(created_ts)), count(*) FROM incidents "
        f"WHERE model LIKE 'web-%' AND created_ts >= '{began}+00' GROUP BY 1")}
    print(f"{'attack':26s} {'AI alert after':>14s}   rules that fired")
    for name, ip in where.items():
        after = f"{alerts[ip][0] - first[ip]:.0f} s" if ip in alerts and ip in first else "none"
        print(f"{name:26s} {after:>14s}   {rules.get(ip) or 'none'}")
    print(f"\nattack types with an AI alert: {sum(ip in alerts for ip in where.values())} of {len(where)}; "
          f"with a rule: {sum(bool(rules.get(ip)) for ip in where.values())} of {len(where)}")
    shoppers = [ip for ip in first if ip.startswith("172.30.0.") and int(ip.split(".")[3]) >= VISITORS_AT]
    wrong = [ip for ip in shoppers if ip in alerts]
    finished = [v for v in visits if "kind" in v and "end" in v]
    print(f"ordinary visitors: {len(wrong)} of {len(shoppers)} addresses got an AI alert ({len(finished)} visits finished) {wrong or ''}")


if __name__ == "__main__":
    main()
