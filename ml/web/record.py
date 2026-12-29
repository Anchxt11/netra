"""Record the traffic the web model learns from and is tested on: real requests to the lab's shop.

    python ml/web/record.py OUT_FOLDER 1     (30 minutes)
    python ml/web/record.py OUT_FOLDER 2     (32 minutes; --seed N for other random visitors and attack times)
    python ml/web/record.py OUT_FOLDER 3     (32 minutes)

Needs Docker, and the lab stopped (`make down`). It starts only what turns requests into events (Redpanda,
processor, shop, gateway, Vector, normaliser), then:

  part 1  ordinary visitors only, more of them at the same time
  part 2  new visitors, a quarter of them of three unusual kinds, and 16 attack types, 4 runs each, every run from
          an address of its own
  part 3  the same with other visitors and attack times, and 7 more attack types: the exam

What each part is for is in ml/web/train.py. Each is saved on its own: events-N.jsonl (rows of events.enriched),
visits-N.jsonl (who the harmless visitors were) and attacks-N.jsonl (which address ran what, from when to when). Who
is who comes from these last two, never from the traffic itself.
"""
import argparse
import json
import random
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NEEDED = ["redpanda", "topic-init", "processor", "juice-shop", "gateway", "vector", "normalizer"]
CORE = ["web_scan", "brute_force", "credential_stuffing", "sqli", "data_exfiltration", "account_takeover", "ssrf", "http_flood"]
EVASION = ["evasion_low_slow_brute", "evasion_distributed_cred", "evasion_obfuscated_sqli", "evasion_xss_traversal",
           "evasion_slowloris", "evasion_idor_enum", "evasion_slow_exfil", "evasion_account_enum"]
NEW = ["abuse_fake_accounts", "abuse_review_spam", "abuse_coupon_guess", "abuse_basket_hoard", "abuse_reset_guess",
       "abuse_carding", "abuse_scraping"]
ALONE = {"http_flood", "evasion_slowloris"}  # these strain the server: one at a time, at the end
RUNS = 4
NET = "netra_lab-net"


def utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def sh(*cmd, **kw):
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)


def compose(*args):
    r = sh("docker", "compose", "--profile", "lab", *args)
    if r.returncode:
        raise SystemExit(f"docker compose {' '.join(args)} failed:\n{r.stderr[-2000:]}")


def visitors(name: str, first: int, last: int, count: int, unusual: float, seed: int):
    sh("docker", "rm", "-f", name)
    r = sh("docker", "run", "-d", "--name", name, "--network", NET, "--ip", f"172.30.0.{first}", "--cap-add", "NET_ADMIN",
           "-e", f"VISITORS={count}", "-e", f"UNUSUAL={unusual}", "-e", f"SEED={seed}",
           "-e", f"VISITOR_FIRST={first}", "-e", f"VISITOR_LAST={last}", "netra-benign-user")
    if r.returncode:
        raise SystemExit(r.stderr)


def quiet(file: Path, still_s: int = 15, at_most_s: int = 600):
    """Wait until nothing has been added to the file for a while."""
    size, since, start = -1, time.time(), time.time()
    while time.time() - since < still_s and time.time() - start < at_most_s:
        time.sleep(1)
        now = file.stat().st_size
        if now != size:
            size, since = now, time.time()


def shop_state() -> str:
    """When the shop started and whether it ran out of memory: a restart in the middle would spoil the recording."""
    return sh("docker", "inspect", "netra-juice-shop-1", "--format", "{{.State.StartedAt}} running={{.State.Running}} oom={{.State.OOMKilled}}").stdout.strip()


def start_reading(out: Path, part: int):
    """Everything the processor writes from now on goes into events-<part>.jsonl."""
    file = open(out / f"events-{part}.jsonl", "wb")
    # "docker exec", not "docker compose exec": on Windows that one starts a second program, which would go on reading
    # into this file after terminate().
    tap = subprocess.Popen(["docker", "exec", "redpanda", "rpk", "topic", "consume", "events.enriched",
                            "-o", "end", "-f", "%v\\n"], stdout=file, stderr=subprocess.DEVNULL)
    time.sleep(5)
    return file, tap


def run_attacks(names: list[str], minutes: float, seed: int, say) -> list[dict]:
    """Every attack RUNS times, each run from an address of its own, spread over the time there is."""
    deadline = time.time() + minutes * 60
    runs, lock = [], threading.Lock()
    plan = [(s, k) for s in names for k in range(RUNS)]
    addresses = {p: f"172.30.0.{30 + i}" for i, p in enumerate(plan)}
    rng = random.Random(seed)

    def attack(scenario: str, k: int, wait: float):
        time.sleep(wait)
        ip, name, start = addresses[(scenario, k)], f"netra-rec-{scenario}-{k}", utc()
        sh("docker", "rm", "-f", name)
        try:
            sh("docker", "run", "--rm", "--name", name, "--network", NET, "--ip", ip, "netra-attacker", "attack-runner", scenario,
               timeout=max(30, deadline - time.time()))
            done = True
        except subprocess.TimeoutExpired:
            sh("docker", "rm", "-f", name)
            done = False  # stopped at the end of the recording
        with lock:
            runs.append({"ip": ip, "scenario": scenario, "run": k, "start": start, "end": utc(), "finished": done})
            say(f"  {scenario} #{k} {'done' if done else 'cut off'}")

    together = [p for p in plan if p[0] not in ALONE]
    slow = {"evasion_low_slow_brute", "evasion_slow_exfil", "evasion_distributed_cred"}
    threads = [threading.Thread(target=attack, args=(s, k, rng.uniform(5, 60) if s in slow else rng.uniform(20, minutes * 30)))
               for s, k in together]
    for t in threads:
        t.start()
    alone_from = deadline - 14 * 60  # 4 slowloris of 2 min and 4 floods of 30 s, with pauses
    time.sleep(max(0, alone_from - time.time()))
    for s in ("evasion_slowloris", "http_flood"):
        for k in range(RUNS):
            attack(s, k, 5)
    for t in threads:
        t.join()
    return runs


def main():
    a = argparse.ArgumentParser()
    a.add_argument("out", type=Path)
    a.add_argument("part", type=int, choices=(1, 2, 3))
    a.add_argument("--minutes", type=float, help="default: 30 for part 1, 32 for the others")
    a.add_argument("--seed", type=int, help="default: the part's number")
    a.add_argument("--visitors", type=int, help="how many at the same time (default: 80 in part 1, 55 in the others)")
    o = a.parse_args()
    o.out.mkdir(parents=True, exist_ok=True)
    alone = o.part == 1  # nobody attacks: the visitors can have the attackers' addresses too
    minutes, seed, count = o.minutes or (30 if alone else 32), o.part if o.seed is None else o.seed, o.visitors or (80 if alone else 55)
    say = lambda s: print(utc(), s, flush=True)

    compose("up", "-d", *NEEDED)
    # `make lab` starts visitors of its own, at the same addresses, and attacks nobody writes down
    sh("docker", "stop", "netra-benign-user-1", "netra-attacker2-1")
    say("pipeline up")
    time.sleep(15)
    shop, began = shop_state(), utc()
    events, tap = start_reading(o.out, o.part)
    name = f"netra-visitors-{o.part}"
    visitors(name, 20 if alone else 124, 249, count, 0.0 if alone else 0.25, seed)  # the attacks have .30 to .121
    say(f"part {o.part}: {'ordinary visitors' if alone else 'new visitors and the attacks'} for {minutes:g} min")
    runs = []
    if alone:
        time.sleep(minutes * 60)
    else:
        runs = run_attacks(CORE + EVASION + (NEW if o.part == 3 else []), minutes, seed, say)
    log = sh("docker", "logs", name).stdout
    sh("docker", "rm", "-f", name)
    quiet(Path(events.name))  # the last flood may still be on its way through the pipeline
    tap.terminate()
    tap.wait()
    events.close()
    with open(o.out / f"visits-{o.part}.jsonl", "w", encoding="utf-8") as f:
        for line in log.splitlines():
            row = json.loads(line) if line.startswith("{") else {}
            if "kind" in row and "start" in row:
                f.write(json.dumps({**row, "part": o.part}) + "\n")
    if o.part > 1:
        (o.out / f"attacks-{o.part}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in runs), encoding="utf-8")
    ok = shop == shop_state()
    (o.out / f"recording-{o.part}.json").write_text(json.dumps(
        {"began": began, "ended": utc(), "minutes": minutes, "visitors": count, "seed": seed, "shop_kept_running": ok}), encoding="utf-8")
    say(f"part {o.part} saved in {o.out}; the shop {'kept running' if ok else 'STOPPED OR RESTARTED: do not use this part'}")


if __name__ == "__main__":
    main()
