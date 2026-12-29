"""Checks what docs/GATEWAY.md promises, on the running stack, and prints the numbers that are in it.

    make up && make lab                       (or docker compose --profile lab up -d)
    python tools/gateway/live_check.py        (under two minutes; needs Docker and nothing else)
    python tools/gateway/live_check.py --site forge       (the second site: docker compose --profile site2 up -d)

It approves fixes as the analyst through NETRA's own API, and watches from inside the site's network with visitors
that have addresses of their own. It stops NETRA's API for a few seconds in the middle, on purpose, and starts it again.
"""
import argparse
import json
import os
import statistics as st
import subprocess
import time
import urllib.error
import urllib.request

API = os.getenv("NETRA_API", "http://127.0.0.1:8000")
USER, PASSWORD = os.getenv("NETRA_USER", "analyst"), os.getenv("NETRA_PASSWORD", "analyst12345")  # the laptop defaults
SITES = {
    # site: its network, its gateway and the site itself there, a page to ask for, and a protected address or None
    "juice-shop": ("netra_lab-net", "172.30.0.", "gateway", "juice-shop:3000", "/rest/admin/application-version", "172.30.0.100"),
    "forge": ("netra_forge-net", "172.31.0.", "gateway-forge", "forge:3000", "/user/login", None),
}
VISITOR = r"""
import http.client, json, sys, time
host, path, every, seconds = sys.argv[1], sys.argv[2], float(sys.argv[3]), float(sys.argv[4])
end = time.time() + seconds
c = http.client.HTTPConnection(host, timeout=5)
while time.time() < end:
    t = time.time()
    try:
        c.request("GET", path); r = c.getresponse(); r.read(); status = r.status
    except Exception as e:
        c.close(); status = 0
    print(json.dumps([t, status, time.time() - t]), flush=True)
    time.sleep(max(0, every - (time.time() - t)))
"""


def sh(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")


def call(method, path, body=None, token=None):
    req = urllib.request.Request(API + path, json.dumps(body).encode() if body is not None else None, method=method)
    req.add_header("content-type", "application/json")
    if token:
        req.add_header("authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


class Visitor:
    """Someone at an address of their own, asking for a page again and again."""

    def __init__(self, network, address, host, path, every, seconds):
        self.name = f"netra-check-{address.replace('.', '-')}"
        sh("docker", "rm", "-f", self.name)
        r = sh("docker", "run", "-d", "--name", self.name, "--network", network, "--ip", address, "--entrypoint", "python",
               "netra-benign-user", "-u", "-c", VISITOR, host, path, str(every), str(seconds))
        assert r.returncode == 0, r.stderr

    def seen(self):
        return [json.loads(x) for x in sh("docker", "logs", self.name).stdout.splitlines()]

    def close(self):
        rows = self.seen()
        sh("docker", "rm", "-f", self.name)
        return rows


def sign_in():
    return call("POST", "/auth/login", {"username": USER, "password": PASSWORD})[1]["access_token"]


def until(condition, what, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        x = condition()
        if x:
            return x
        time.sleep(0.2)
    raise SystemExit(f"FAILED: waited {seconds} s for {what}")


def seconds_of(ts):
    from datetime import datetime
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--site", choices=SITES, default="juice-shop")
    a.add_argument("--rounds", type=int, default=8, help="how many times to time a block")
    o = a.parse_args()
    network, net, gate, direct, path, protected = SITES[o.site]
    token = sign_in()
    approve = lambda address, action, minutes=5: call("POST", "/gateway/fixes", {"site": o.site, "addresses": [address], "action": action, "minutes": minutes}, token)
    fix_of = lambda i: next(f for f in call("GET", "/gateway", token=token)[1]["fixes"] if f["id"] == i)
    say = lambda label, text: print(f"{label:34s} {text}", flush=True)

    # Time from approval to the first refusal, and from undo to the first answer. The API and the visitors run on
    # the same clock (Docker's).
    bad, other = Visitor(network, net + "21", gate, path, 0.05, 600), Visitor(network, net + "22", gate, path, 0.1, 600)
    until(lambda: any(r[1] == 200 for r in bad.seen()), "the visitor to get through")
    into, back = [], []
    for _ in range(o.rounds):
        fix = approve(net + "21", "block")[1]["fixes"][0]
        since = seconds_of(fix["approved_at"])
        first = until(lambda: next((r for r in bad.seen() if r[0] > since and r[1] == 403), None), "the block")
        into.append(first[0] - since)
        until(lambda: fix_of(fix["id"])["in_force_at"], "the gateway to confirm")
        undone = seconds_of(call("DELETE", f"/gateway/fixes/{fix['id']}", token=token)[1]["ended_at"])
        again = until(lambda: next((r for r in bad.seen() if r[0] > undone and r[1] == 200), None), "the undo")
        back.append(again[0] - undone)
    say("approved to first refusal", f"median {st.median(into):.1f} s, longest {max(into):.1f} s ({len(into)} times)")
    say("undone to first answer", f"median {st.median(back):.1f} s, longest {max(back):.1f} s")
    bad.close()

    # Together, with NETRA stopped for a while: a slowed address, a blocked one whose time runs out, and everyone else.
    slow, bad = Visitor(network, net + "23", gate, path, 0.05, 600), Visitor(network, net + "24", gate, path, 0.1, 600)
    slowed, block = approve(net + "23", "slow")[1]["fixes"][0], approve(net + "24", "block", minutes=1)[1]["fixes"][0]
    until(lambda: fix_of(slowed["id"])["in_force_at"] and fix_of(block["id"])["in_force_at"], "both fixes")
    began, ends = seconds_of(fix_of(slowed["id"])["in_force_at"]), seconds_of(block["expires_at"])
    sh("docker", "stop", "-t", "1", "netra-api-1")
    gone = other.seen()[-1][0]  # by the same clock as the rest
    try:
        free = until(lambda: next((r for r in bad.seen() if r[0] > ends - 30 and r[1] == 200), None), "the block to run out", 80)
        during = [r for r in slow.close() if began < r[0] < began + 30]
        held = [r for r in bad.close() if gone + 1 < r[0] < ends - 1]
        others = [r for r in other.seen() if r[0] > gone + 1]
    finally:
        sh("docker", "start", "netra-api-1")
    say("slowed down, in 30 s", f"{sum(r[1] == 200 for r in during)} of {len(during)} requests got through, {sum(r[1] == 429 for r in during)} refused")
    say("NETRA stopped, blocked address", f"{sum(r[1] == 403 for r in held)} of {len(held)} still refused; let in {free[0] - ends:+.1f} s after its end time")
    say("NETRA stopped, everyone else", f"{sum(r[1] == 200 for r in others)} of {len(others)} answered")
    until(_up, "NETRA to come back", 60)
    token = sign_in()  # without a JWT_SECRET of its own, NETRA signs everyone out when it restarts
    call("DELETE", f"/gateway/fixes/{slowed['id']}", token=token)
    rows = other.close()
    say("another visitor, the whole time", f"{sum(r[1] == 200 for r in rows)} of {len(rows)} answered")

    if protected:
        until(lambda: any(s["site"] == o.site and s["status"] == "connected" for s in call("GET", "/gateway", token=token)[1]["sites"]), "the gateway", 30)
        code, answer = approve(protected, "block")
        say("blocking a protected address", f"refused ({code}): {answer.get('detail')}")

    # The delay the gateway adds: the same page through it and straight from the site, in turn.
    both = r"""
import http.client, json, sys, time
path, hosts, out = sys.argv[1], sys.argv[2:], [[], []]
cs = [http.client.HTTPConnection(h, timeout=5) for h in hosts]
for n in range(1000):
    k = n % 2; t = time.perf_counter(); cs[k].request("GET", path); cs[k].getresponse().read(); out[k].append((time.perf_counter() - t) * 1000)
print(json.dumps(out))
"""
    r = sh("docker", "run", "--rm", "--network", network, "--ip", net + "25", "--entrypoint", "python", "netra-benign-user", "-c", both, path, gate, direct)
    through, straight = (sorted(x) for x in json.loads(r.stdout))
    p95 = lambda x: x[int(len(x) * 0.95)]
    say("one page, 500 times each way", f"median {st.median(through):.1f} ms through the gateway, {st.median(straight):.1f} ms without; "
                                         f"95% within {p95(through):.1f} and {p95(straight):.1f} ms")


def _up():
    try:
        return call("GET", "/health")[0] == 200
    except OSError:
        return False


if __name__ == "__main__":
    main()
