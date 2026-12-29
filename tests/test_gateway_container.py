"""The real gateway container (gateway/), between a stand-in site and a stand-in NETRA. Needs Docker; skipped without.

Visitors from different addresses are played through X-Forwarded-For, which the gateway believes here because this
machine is on its trusted list. That is also how it works behind a company's own load balancer."""
import http.client
import json
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
KEY = "test-gateway-key"
SECRET = "correct-horse-battery"
HERE = "127.0.0.1" if sys.platform in ("win32", "darwin") else "0.0.0.0"  # Docker Desktop reaches 127.0.0.1


def docker(*args, **kw):
    return subprocess.run(["docker", *args], capture_output=True, text=True, encoding="utf-8", **kw)


def docker_runs():
    try:
        return bool(shutil.which("docker")) and docker("info", timeout=15).returncode == 0
    except subprocess.TimeoutExpired:
        return False


pytestmark = pytest.mark.skipif(not docker_runs(), reason="Docker is not running")


class Site(BaseHTTPRequestHandler):
    """The company's site. A failed sign-in answers 200 with the form again, as many real sites do."""
    protocol_version = "HTTP/1.1"
    seen = []

    def _answer(self):
        body = self.rfile.read(int(self.headers.get("content-length") or 0))
        Site.seen.append((self.command, self.path, dict(self.headers), body))
        worked = SECRET.encode() in body
        self.send_response(303 if self.path.startswith("/login") and worked else 200)
        text = b"hello from the site"
        self.send_header("content-length", str(len(text)))
        self.end_headers()
        self.wfile.write(text)

    do_GET = do_POST = _answer

    def log_message(self, *_):
        pass


class Netra(BaseHTTPRequestHandler):
    """NETRA's side of POST /gateway/sync: hands out `fixes` and keeps every report."""
    protocol_version = "HTTP/1.1"
    fixes, reports, wrong_keys, down = [], [], 0, False

    def do_POST(self):
        report = json.loads(self.rfile.read(int(self.headers["content-length"])))
        if self.headers.get("authorization") != f"Bearer {KEY}":
            Netra.wrong_keys += 1
            code, answer = 401, {}
        elif Netra.down:
            code, answer = 503, {}
        else:
            Netra.reports.append(report)
            code, answer = 200, {"fixes": Netra.fixes}
        text = json.dumps(answer).encode()
        self.send_response(code)
        self.send_header("content-length", str(len(text)))
        self.end_headers()
        self.wfile.write(text)

    def log_message(self, *_):
        pass


def wait(condition, what, seconds=12):
    end = time.time() + seconds
    while time.time() < end:
        found = condition()
        if found:
            return found
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for: {what}")


@pytest.fixture(scope="module")
def gateway():
    built = docker("build", "-q", "-t", "netra-gateway-test", str(ROOT / "gateway"))
    assert built.returncode == 0, built.stderr
    where = docker("run", "--rm", "--add-host=host.docker.internal:host-gateway", "--entrypoint", "getent",
                   "netra-gateway-test", "ahostsv4", "host.docker.internal").stdout.split()[0]
    servers = [ThreadingHTTPServer((HERE, 0), Site), ThreadingHTTPServer((HERE, 0), Netra)]
    for s in servers:
        threading.Thread(target=s.serve_forever, daemon=True).start()
    site, netra = (f"http://{where}:{s.server_address[1]}" for s in servers)
    settings = {"SITE": "test-site", "SITE_ADDRESS": site, "NETRA_URL": netra, "NETRA_KEY": KEY, "NETRA_EVERY": "1s",
                "SIGN_IN_PATH": "/login", "SIGN_IN_ACCOUNT": "user_name,email", "SIGN_IN_OK": "303",
                "NEVER_TOUCH": "203.0.113.200,198.51.100.0/24", "TRUSTED_PROXIES": "0.0.0.0/0"}
    name = "netra-gateway-test"
    docker("rm", "-f", name)
    run = docker("run", "-d", "--name", name, "-p", "127.0.0.1::80",
                 *(x for k, v in settings.items() for x in ("-e", f"{k}={v}")), "netra-gateway-test")
    assert run.returncode == 0, run.stderr
    port = int(docker("port", name, "80").stdout.strip().rsplit(":", 1)[1])
    try:
        wait(lambda: Netra.reports, "the gateway's first call to NETRA")
        yield port
    finally:
        docker("rm", "-f", name)
        for s in servers:
            s.shutdown()


def ask(port, address, path="/", method="GET", body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request(method, path, body, {"X-Forwarded-For": address, **(headers or {})})
    r = c.getresponse()
    text = r.read().decode()
    c.close()
    return r.status, text, r


def approve(*fixes):
    """What NETRA hands out from now on; returns once the gateway says it is in force."""
    Netra.fixes = [{"id": i, "address": a, "action": what, "seconds_left": s} for i, a, what, s in fixes]
    wait(lambda: sorted(Netra.reports[-1]["active"]) == sorted(f[0] for f in fixes), "the fixes to be in force")


def lines():
    out = docker("exec", "netra-gateway-test", "cat", "/var/log/netra/netra-test-site.json").stdout
    return [json.loads(line) for line in out.splitlines()]


def test_requests_pass_through_unchanged_with_the_visitors_own_address(gateway):
    status, text, _ = ask(gateway, "203.0.113.5", "/a%20b?q=1&x=%2F", headers={"Host": "shop.example:81"})
    assert (status, text) == (200, "hello from the site")
    method, path, headers, _ = Site.seen[-1]
    assert (method, path, headers["Host"]) == ("GET", "/a%20b?q=1&x=%2F", "shop.example:81")
    assert headers["X-Forwarded-For"] == headers["X-Real-IP"] == "203.0.113.5"


def test_a_block_stops_that_address_only_and_is_counted_not_logged(gateway):
    approve((12, "203.0.113.7", "block", 60))
    before = len(Site.seen)
    for _ in range(5):
        status, text, _ = ask(gateway, "203.0.113.7", "/blocked-now")
        assert status == 403 and "number: 12" in text
    assert len(Site.seen) == before, "a blocked request reached the site"
    assert ask(gateway, "203.0.113.8")[0] == 200
    wait(lambda: Netra.reports[-1]["stopped"].get("12") == 5, "the count of stopped requests")
    assert not [x for x in lines() if x["uri"] == "/blocked-now"], "a stopped request was sent on to NETRA"
    # Undone: the address is back at once, and the count was not lost on the way.
    approve()
    assert ask(gateway, "203.0.113.7")[0] == 200


def test_slow_down_lets_some_through_and_answers_the_rest_politely(gateway):
    approve((13, "203.0.113.9", "slow", 60))
    answers = [ask(gateway, "203.0.113.9") for _ in range(60)]
    passed = [a for a in answers if a[0] == 200]
    refused = [a for a in answers if a[0] == 429]
    assert len(passed) + len(refused) == 60 and 30 <= len(passed) <= 35  # 30 at once, then 30 a minute
    assert refused[0][2].getheader("retry-after") == "10"
    assert all(ask(gateway, "203.0.113.10")[0] == 200 for _ in range(60)), "another visitor was slowed too"
    approve()


def test_the_sites_never_touch_list_beats_netra(gateway):
    approve((14, "203.0.113.200", "block", 60), (15, "198.51.100.77", "block", 60), (16, "203.0.113.11", "block", 60))
    assert ask(gateway, "203.0.113.200")[0] == 200  # one address
    assert ask(gateway, "198.51.100.77")[0] == 200  # inside a range
    assert ask(gateway, "203.0.113.11")[0] == 403
    approve()


def test_dockers_own_address_is_never_touched(gateway):
    """Docker Desktop gives every visitor from outside this one address: a block on it would stop everybody."""
    dockers = docker("inspect", "netra-gateway-test", "--format", "{{.NetworkSettings.Networks.bridge.Gateway}}").stdout.strip()
    assert Netra.reports[-1]["never_touch"] == ["203.0.113.200", "198.51.100.0/24", dockers]
    approve((21, dockers, "block", 60))
    assert ask(gateway, dockers)[0] == 200
    approve()


def test_a_fix_ends_by_itself_even_when_netra_is_gone_and_the_site_keeps_running(gateway):
    approve((17, "203.0.113.12", "block", 4))
    Netra.down = True
    try:
        assert ask(gateway, "203.0.113.12")[0] == 403  # still in force without NETRA
        assert ask(gateway, "203.0.113.13")[0] == 200  # everyone else: the site as usual
        wait(lambda: ask(gateway, "203.0.113.12")[0] == 200, "the fix to end at its own time")
    finally:
        Netra.down = False
        approve()


def test_an_order_it_does_not_know_is_ignored(gateway):
    Netra.fixes = [{"id": 18, "address": "203.0.113.14", "action": "redirect", "seconds_left": 60},
                   {"id": 19, "address": "203.0.113.15", "action": "block", "seconds_left": -5},
                   {"id": 20, "address": "203.0.113.16", "action": "block", "seconds_left": 60}]
    wait(lambda: Netra.reports[-1]["active"] == [20], "only the valid fix to be in force")
    assert ask(gateway, "203.0.113.14")[0] == ask(gateway, "203.0.113.15")[0] == 200
    approve()


def test_a_sign_in_gives_its_account_and_result_and_never_the_password(gateway):
    form = {"content-type": "application/x-www-form-urlencoded"}
    ask(gateway, "203.0.113.20", "/login", "POST", f"user_name=ana%40example.com&password={SECRET}", form)
    ask(gateway, "203.0.113.20", "/Login/", "POST", "user_name=ana%40example.com&password=wrong-guess", form)
    ask(gateway, "203.0.113.20", "/login", "POST", json.dumps({"email": "bo@example.com", "password": "wrong-guess"}),
        {"content-type": "application/json"})
    ask(gateway, "203.0.113.20", "/login")  # opening the page is not a sign-in
    ask(gateway, "203.0.113.20", "/reset?token=abcdef123456&q=%27%20or%201=1")
    mine = wait(lambda: [x for x in lines() if x["ip"] == "203.0.113.20"][4:] and [x for x in lines() if x["ip"] == "203.0.113.20"],
                "the five lines")
    assert [(x["sign_in"], x["account"], x["status"]) for x in mine[:4]] == [
        ("ok", "ana@example.com", 303), ("failed", "ana@example.com", 200), ("failed", "bo@example.com", 200), ("", "-", 200)]
    assert mine[4]["uri"].startswith("/reset?token=***&q=")
    written = docker("exec", "netra-gateway-test", "sh", "-c", "cat /var/log/netra/*.json").stdout + docker("logs", "netra-gateway-test").stdout
    assert SECRET not in written and "wrong-guess" not in written and "abcdef123456" not in written


def test_a_wrong_key_gets_nothing_and_changes_nothing(gateway):
    seen = Netra.wrong_keys
    c = http.client.HTTPConnection("127.0.0.1", gateway, timeout=10)  # the outside can't reach the gateway's own port
    c.request("GET", "/health", headers={"X-Forwarded-For": "203.0.113.30"})
    assert c.getresponse().read() == b"hello from the site"
    c.close()
    assert Netra.wrong_keys == seen
