"""The web model (ml/web) and its place in ml-scorer (ml_scorer/web.py), on plain rows: no Docker needed.

Needs scikit-learn at the bundle's version (tests/requirements.txt); skipped otherwise."""
import json
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("sklearn")
from ml.web.features import FEATURES, NAMES, Windows, measure, place, vector, words  # noqa: E402

T0 = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)
CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/141.0.0.0"


def row(second: float, ip="172.30.0.77", method="GET", path="/", status=200, **over):
    ts = (T0 + timedelta(seconds=second)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return {"event_id": f"{ip}-{second}", "event_ts": ts, "source": "gateway", "user": "-", "ip": ip,
            "event_type": "http_request", "status": "success" if status < 400 else "failure", "host": "juice-shop",
            "bytes_out": 900, "method": method, "path": path, "http_status": status, "user_agent": CHROME,
            "response_ms": 20, "rule_hits": [], **over}


def failed_login(second: float, ip="172.30.0.77", user="admin@juice-sh.op", **over):
    return row(second, ip, "POST", "/rest/user/login", 401, event_type="login", user=user, bytes_out=26, **over)


def shopper(ip="172.30.0.120", start=0.0):
    """An ordinary visit, like lab/visitors makes: a page with its files, then a few searches and products."""
    out = [row(start, ip)]
    t = start
    for p in ["/main.js", "/styles.css", "/polyfills.js", "/rest/admin/application-version", "/rest/admin/application-configuration",
              "/rest/languages", "/assets/i18n/en.json", "/api/Quantitys/", "/rest/products/search?q="]:
        t += 0.08
        out.append(row(t, ip, path=p, bytes_out=30_000))
    for k, p in enumerate(["/rest/products/search?q=apple", "/rest/products/1/reviews", "/rest/user/whoami",
                           "/rest/products/search?q=lemon", "/rest/products/24/reviews", "/rest/captcha/"]):
        t += [4.0, 9.0, 0.2, 14.0, 5.5, 21.0][k]
        out.append(row(t, ip, path=p, bytes_out=4_000))
    return out


def test_requests_for_the_same_page_count_as_one_place():
    assert place("GET", "/api/Products/7") == ("GET /api/Products/#", "7|")
    assert place("GET", "/api/Products/8")[0] == place("GET", "/api/Products/7")[0]
    assert place("GET", "/rest/products/search?q=apple")[0] == "GET /rest/products/search?q"
    assert place("GET", "/assets/public/images/products/apple.jpg")[0] == "GET /assets/public/images/products/*.jpg"
    assert place("GET", "/assets/public/images/products/apple-1x.avif")[0] == "GET /assets/public/images/products/*.avif"


def test_what_is_measured():
    w = Windows()
    for k in range(6):
        w.add(failed_login(k * 20, user=f"u{k % 2}@x"))
    w.add(row(121, path="/rest/products/search?q=1%2527+OR+1%3D1--"))
    m = measure(w.window("172.30.0.77"), rare=lambda p: "search" in p)
    assert list(m) == NAMES == list(FEATURES)
    assert (m["requests"], m["failed_logins"], m["accounts"], m["places"], m["rare_places"]) == (7, 6, 2, 2, 1)
    assert m["odd_chars"] == 2  # the quote, encoded twice, and the comment dashes
    assert m["refused_share"] == pytest.approx(6 / 7)
    assert len(vector(m)) == len(NAMES)
    assert words("failed_logins", 6) == "6 failed logins" and words("failed_logins", 1) == "1 failed login"


def test_the_servers_own_trouble_does_not_count_against_the_visitor():
    """While a flood breaks the shop, everyone gets errors: 503, or 499 when they give up waiting."""
    w = Windows()
    for k, status in enumerate((200, 503, 499, 500, 200)):
        w.add(row(k, http_status=status))
    w.add(failed_login(6, http_status=503))
    m = measure(w.window("172.30.0.77"), rare=lambda p: False)
    assert (m["refused_share"], m["failed_logins"], m["broken"], m["requests"]) == (0, 0, 0, 6)


def test_the_window_is_five_minutes_of_event_time_whatever_order_rows_arrive_in():
    w = Windows()
    for s in (0, 200, 100, 350):
        w.add(row(s))
    assert [round(x.t - T0.timestamp()) for x in w.window("172.30.0.77")] == [100, 200, 350]
    w.add(row(2000, ip="172.30.0.78"))
    w.forget_idle()
    assert set(w.by_ip) == {"172.30.0.78"}


def test_broken_rows_are_left_out():
    w = Windows()
    for bad in ({}, {"ip": "1.2.3.4"}, row(0, event_ts="yesterday"), row(0, http_status="many"), row(0, event_ts=None)):
        assert w.add(bad) is None
    assert not w.by_ip


# ------------------------------------------------------------------ the saved model

@pytest.fixture(scope="module")
def model():
    pytest.importorskip("joblib")
    from ml.web.model import BUNDLE, WebModel
    if not (BUNDLE / "web_model.joblib").exists():
        pytest.skip("no trained web model in ml/web/bundle")
    return WebModel()


@pytest.fixture
def scorer(model):
    from ml_scorer.web import WebScorer
    return WebScorer(model)


def play(scorer, rows):
    """Second by second, like the service does."""
    alerts, scores, now = [], [], T0.timestamp()
    by_second: dict[int, list] = {}
    for r in rows:
        by_second.setdefault(int((datetime.fromisoformat(r["event_ts"].replace("Z", "+00:00")) - T0).total_seconds()), []).append(r)
    for s in sorted(by_second):
        a, b = scorer.batch(by_second[s], now + s)
        alerts, scores = alerts + a, scores + b
    return alerts, scores


def test_the_dashboard_gets_the_exam_results(model):
    from ml_scorer.web import exam_results
    r = exam_results(model.bundle)
    assert r and 0 <= r["recall"] <= 1 and 0 <= r["false_alarms"] <= 1 and r["rows"] > 100


def test_an_ordinary_visit_raises_nothing(scorer):
    alerts, scores = play(scorer, shopper())
    assert scores and not alerts
    assert all(s["is_anomaly"] == 0 and 0 <= s["anomaly_score"] < 0.5 for s in scores)


def test_slow_password_guessing_under_the_rule_is_flagged_with_its_reasons(scorer):
    """Four tries a minute: the brute_force rule needs five."""
    rows = [failed_login(minute * 75 + k * 4) for minute in range(5) for k in range(4)]
    alerts, _ = play(scorer, rows)
    assert alerts
    a = alerts[-1]
    assert a["rule_id"] is None and a["model"].startswith("web-") and a["class"] == "anomaly" and a["severity"] == "low"
    assert a["ip"] == "172.30.0.77" and a["event_ids"] and 0.5 < a["anomaly_score"] <= 1
    assert 1 <= len(a["reasons"]) <= 3 and all(set(r) == {"feature", "value", "baseline", "contribution", "sentence"} for r in a["reasons"])
    json.dumps(a)


def test_reasons_read_like_something_a_person_would_say():
    assert words("failed_logins", 14) == "14 failed logins" and words("failed_logins", 1) == "1 failed login"
    assert words("accounts", 1) == "1 account tried" and words("accounts", 3) == "3 different accounts tried"
    assert words("refused_share", 0.83) == "83% of requests refused" and words("bytes_out", 61.2e6) == "61.2 MB downloaded"
    assert words("steadiness", 0.28) == "evenly timed requests, like a program's"
    assert words("steadiness", 2.3) == "requests in bursts, with long pauses"


def test_at_most_one_alert_a_minute_per_visitor(scorer):
    alerts, _ = play(scorer, [failed_login(k * 0.5) for k in range(200)])  # 100 seconds of guessing
    assert len(alerts) == 2


def test_only_the_site_it_was_trained_on_is_judged(scorer):
    for other in ({"host": "forge"}, {"source": "web"}):  # another site, and the simulator
        assert play(scorer, [failed_login(k, **other) for k in range(50)]) == ([], [])


def test_a_slow_server_does_not_make_a_visitor_look_strange():
    fast, slow = Windows(), Windows()
    for k in range(6):
        fast.add(row(k))
        slow.add(row(k, response_ms=4000))
    assert measure(fast.window("172.30.0.77"), rare=lambda p: False) == measure(slow.window("172.30.0.77"), rare=lambda p: False)


def test_too_few_requests_are_not_judged(scorer):
    assert play(scorer, [failed_login(k) for k in range(4)]) == ([], [])


def test_an_alert_says_when_a_rule_flagged_the_same_event(scorer):
    rows = [failed_login(k * 0.5, rule_hits=["brute_force"] if k >= 4 else []) for k in range(60)]
    alerts, scores = play(scorer, rows)
    assert alerts[-1]["rule_flagged"] is True and scores[-1]["rule_flagged"] == 1


def test_a_flood_is_judged_quickly(scorer):
    import time
    start = time.perf_counter()
    play(scorer, [row(k / 400) for k in range(4000)])  # 10 seconds at 400 requests a second
    assert time.perf_counter() - start < 5
