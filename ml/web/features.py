"""What the web model looks at: one visitor's last five minutes, as 17 numbers.

The same code runs in training (ml/web/train.py) and live (ml_scorer/web.py), so the two can't drift apart.
A visitor is one source address. Input rows are events.enriched rows of one site.

Left out on purpose, because they would only recognise the lab: the name of the browser or tool, the address,
the time of day, the rules' verdicts and the processor's hand-written score.

Left out as well: everything that says how the server is doing, not what the visitor does. That is response times,
server errors (5xx) and visitors who gave up waiting. With them, one flood made every ordinary visitor look strange.
"""
import math
import re
from collections import Counter, deque
from datetime import datetime
from urllib.parse import unquote_plus

WINDOW_S = 300
MIN_REQUESTS = 5       # fewer than this says too little about anyone
MAX_EVENTS = 5000      # per visitor: a flood can't fill the memory
RARE_BELOW = 0.01      # a place is rare when under 1% of the training visits went there

FEATURES = {
    # name: (what it is in words, shown with a visitor's own number)
    "requests": "{v} requests in 5 minutes",
    "peak": "{v} requests within 10 seconds",
    "refused_share": "{p} of requests refused",
    "failed_logins": "{v} failed logins",
    "accounts": "{v} different accounts tried",
    "places": "{v} different parts of the site visited",
    "rare_places": "{v} parts of the site normal visitors rarely open",
    "rare_share": "{p} of requests to parts normal visitors rarely open",
    "values": "{v} different values tried on one page",
    "focus": "{p} of requests on one page",
    "odd_chars": "{v} code-like characters in one web address",
    "longest": "a web address {v} characters long",
    "bytes_out": "{b} downloaded",
    "write_share": "{p} of requests sending data",
    "agents": "{v} different browsers or programs",
    "steadiness": "evenly timed requests, like a program's",  # or the opposite: see words()
    "broken": "{v} requests malformed or never finished",
}
NAMES = list(FEATURES)
COUNTS = {"requests", "peak", "failed_logins", "accounts", "places", "rare_places", "values", "odd_chars", "longest",
          "bytes_out", "agents", "broken"}  # on a log scale for the model: 10 to 20 matters as much as 100 to 200

_STATIC = re.compile(r"\.(js|css|png|jpe?g|gif|svg|ico|webp|avif|woff2?|ttf|map)$", re.I)
_NUMBER = re.compile(r"(?<=/)\d+(?=/|$)")
_ODD = re.compile(r"""['"<>;(){}\[\]*|\\`$^\x00-\x1f]|\.\.|--|\ufffd""")


def decode(text: str) -> str:
    """Undo URL encoding twice: attackers encode twice to slip past filters."""
    return unquote_plus(unquote_plus(text or "", errors="replace"), errors="replace")


def place(method: str, uri: str) -> tuple[str, str]:
    """(the page behind a request, the value asked of it): /api/Products/7 -> ('GET /api/Products/#', '7')."""
    path, _, query = (uri or "").partition("?")
    path = unquote_plus(path, errors="replace")
    if _STATIC.search(path):  # pictures and scripts count as one place per folder and type
        folder, _, name = path.rpartition("/")
        return f"{method} {folder}/*.{name.rsplit('.', 1)[-1].lower()}", ""
    ids = _NUMBER.findall(path)
    names = "&".join(sorted({p.partition("=")[0] for p in query.split("&") if p}))
    return f"{method} {_NUMBER.sub('#', path)}{'?' + names if names else ''}", ",".join(ids) + "|" + query


def seconds(ts: str) -> float:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()


class Seen:
    """One request, reduced to what the features need."""
    __slots__ = ("t", "id", "place", "value", "refused", "login_failed", "account", "odd", "length", "bytes", "write",
                 "agent", "broken")

    def __init__(self, e: dict):
        method, uri, status = e.get("method") or "", e.get("path") or "", int(e.get("http_status") or 0)
        text = decode(uri)
        login = e.get("event_type") == "login"
        self.t, self.id = seconds(e["event_ts"]), e["event_id"]
        self.place, self.value = place(method, uri)
        self.broken = not method or status in (0, 400, 408)      # what arrived was no proper request
        gave_up = status == 499                                  # nginx's code: the visitor left before the answer came
        self.refused = 400 <= status < 500 and not (self.broken or gave_up)
        self.login_failed = login and e.get("status") == "failure" and status < 500 and not (self.broken or gave_up)
        self.account = e.get("user") if login and e.get("user") not in (None, "", "-") else None
        self.odd, self.length = len(_ODD.findall(text)), len(text)
        self.bytes, self.write = int(e.get("bytes_out") or 0), method not in ("GET", "HEAD", "OPTIONS", "")
        self.agent = e.get("user_agent") or ""


def measure(window, rare) -> dict[str, float]:
    """The 17 numbers for one visitor's window, in plain units. `rare(place)` says if normal visitors rarely go there."""
    n = len(window)
    places = Counter(s.place for s in window)
    values: dict[str, set] = {}
    for s in window:
        if len(s.value) > 1:
            values.setdefault(s.place, set()).add(s.value)
    odd_places = {p for p in places if rare(p)}
    times = [s.t for s in window]
    peak, first = 0, 0
    for i, t in enumerate(times):
        while t - times[first] > 10:
            first += 1
        peak = max(peak, i - first + 1)
    gaps = [b - a for a, b in zip(times, times[1:])]
    mean = sum(gaps) / len(gaps) if gaps else 0.0
    spread = math.sqrt(sum((g - mean) ** 2 for g in gaps) / len(gaps)) / mean if mean > 0 else 0.0
    return {
        "requests": n,
        "peak": peak,
        "refused_share": sum(s.refused for s in window) / n,
        "failed_logins": sum(s.login_failed for s in window),
        "accounts": len({s.account for s in window if s.account}),
        "places": len(places),
        "rare_places": len(odd_places),
        "rare_share": sum(places[p] for p in odd_places) / n,
        "values": max((len(v) for v in values.values()), default=0),
        "focus": max(places.values()) / n,
        "odd_chars": max(s.odd for s in window),
        "longest": max(s.length for s in window),
        "bytes_out": sum(s.bytes for s in window),
        "write_share": sum(s.write for s in window) / n,
        "agents": len({s.agent for s in window}),
        "steadiness": min(spread, 5.0),
        "broken": sum(s.broken for s in window),
    }


def vector(m: dict[str, float]) -> list[float]:
    return [math.log1p(m[k]) if k in COUNTS else float(m[k]) for k in NAMES]


def words(name: str, v: float) -> str:
    """'14 failed logins', '83% of requests refused', '61.2 MB downloaded'."""
    if name == "steadiness" and v >= 1:  # 1 is what chance alone would give
        return "requests in bursts, with long pauses"
    b = f"{v / 1e6:.1f} MB" if v >= 1e6 else f"{v / 1e3:.0f} kB"
    text = FEATURES[name].format(v=f"{v:.0f}", p=f"{v:.0%}", b=b)
    if text.startswith("1 "):  # "1 failed logins" -> "1 failed login", "1 different accounts" -> "1 account"
        text = text.replace("1 different ", "1 ", 1)
        for many, one in (("logins", "login"), ("requests", "request"), ("accounts", "account"), ("parts", "part"), ("values", "value"),
                          ("browsers or programs", "browser or program"), ("characters", "character")):
            text = text.replace(many, one, 1)
    return text


class Windows:
    """Every visitor's last five minutes, by event time."""

    def __init__(self):
        self.by_ip: dict[str, deque] = {}
        self.now = 0.0

    def add(self, event: dict) -> str | None:
        """Take one enriched event. Returns the visitor's address, or None when the row can't be used."""
        try:
            s = Seen(event)
            ip = event["ip"]
        except (KeyError, TypeError, ValueError, AttributeError):
            return None
        w = self.by_ip.setdefault(ip, deque(maxlen=MAX_EVENTS))
        if w and s.t < w[-1].t:  # a late row: keep the window in time order
            w.append(s)
            ordered = sorted(w, key=lambda x: x.t)
            w.clear()
            w.extend(ordered)
        else:
            w.append(s)
        self.now = max(self.now, s.t)
        return ip

    def window(self, ip: str) -> list[Seen]:
        w = self.by_ip.get(ip)
        if not w:
            return []
        while w and w[0].t < w[-1].t - WINDOW_S:
            w.popleft()
        return list(w)

    def forget_idle(self):
        """Drop visitors who have been quiet for a whole window."""
        for ip in [ip for ip, w in self.by_ip.items() if not w or w[-1].t < self.now - WINDOW_S]:
            del self.by_ip[ip]
