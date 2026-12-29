#!/usr/bin/env python3
"""Ordinary visitors for the lab's shop, each from an address of their own.

Real HTTP requests to Juice Shop through the gateway, like the attackers', so the web model (ml/web) can learn what
normal looks like and the live lab has some. The behaviour is scripted by us: it is not recorded from people,
and docs/ML_WEB.md says so next to every number.

Everyday visitors:
  shopper   a browser: loads pages with their files, searches, opens products, reads the terms
  customer  signs in (sometimes mistyping the password first), looks at their own basket, adds to it
  app       a phone app: only the API, no page files
  partner   a price feed: the product list, then a run of products by number
  monitor   an uptime check: the same two pages, like clockwork

Unusual but harmless (UNUSUAL sets their share):
  office     several people behind one address
  crawler    a search engine reading page after page
  forgetful  a customer who gets their password wrong again and again, then tries to reset it

Prints one JSON line per finished visit: who, from which address, from when to when.

  VISITORS     how many at the same time (default 8)
  UNUSUAL      share of visits from the second group, 0 to 1 (default 0)
  SEED         same seed, same choices (default: random)
"""
import http.client
import json
import os
import random
import re
import subprocess
import threading
import time
from collections import deque
from datetime import datetime, timezone
from urllib.parse import quote

HOST = os.getenv("SHOP_HOST", "gateway")
VISITORS = int(os.getenv("VISITORS", "8"))
UNUSUAL = float(os.getenv("UNUSUAL", "0"))
SEED = int(os.environ["SEED"]) if os.getenv("SEED") else None
NET = os.getenv("VISITOR_NET", "172.30.0.")
FIRST, LAST = int(os.getenv("VISITOR_FIRST", "100")), int(os.getenv("VISITOR_LAST", "249"))
REST_S = 330  # an address rests longer than the model's 5 minute window before someone else gets it
ACCOUNTS = 40
PASSWORD = "Lab-visitor-1"  # test accounts that exist only inside the lab's shop

BROWSERS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.4 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64; rv:142.0) Gecko/20100101 Firefox/142.0",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1",
    "Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Mobile Safari/537.36",
]
SEARCHES = ["apple", "juice", "lemon", "banana", "green smoothie", "t-shirt", "mug", "orange", "eggfruit", "raspberry",
            "melon bike", "sticker", "o'saft", "carrot", "hoodie", "100% juice", "pomace", "woodruff", "strawberry", "apple & pear"]

stop = threading.Event()


def utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class Client:
    """One device at one address. Keeps what a browser would cache."""

    def __init__(self, ip: str, agent: str):
        self.ip, self.agent, self.conn = ip, agent, None
        self.token, self.basket = None, None
        self.cached: set[str] = set()

    def call(self, method: str, path: str, body: dict | None = None) -> tuple[int, bytes]:
        headers = {"User-Agent": self.agent, "Accept": "*/*"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data = None
        if body is not None:
            data = json.dumps(body)
            headers["Content-Type"] = "application/json"
        for _ in range(2):  # the server may have closed an idle connection: open a new one once
            try:
                if self.conn is None:
                    self.conn = http.client.HTTPConnection(HOST, 80, timeout=20, source_address=(self.ip, 0))
                self.conn.request(method, path, data, headers)
                r = self.conn.getresponse()
                return r.status, r.read()
            except (OSError, http.client.HTTPException):
                self.close()
        return 0, b""

    def get(self, path: str) -> tuple[int, bytes]:
        return self.call("GET", path)

    def json(self, path: str):
        status, body = self.get(path)
        try:
            return json.loads(body).get("data") if status == 200 else None
        except (ValueError, AttributeError):
            return None

    def file(self, path: str):
        """A page file: fetched once, then from the cache."""
        if path not in self.cached:
            self.cached.add(path)
            self.get(path)

    def close(self):
        if self.conn:
            self.conn.close()
        self.conn = None


class Visit:
    """What one person (or program) does until their time is up."""

    def __init__(self, ip: str, rng: random.Random):
        self.ip, self.rng = ip, rng
        self.end = time.time() + rng.uniform(90, 420)

    def over(self) -> bool:
        return stop.is_set() or time.time() >= self.end

    def think(self, median: float = 6.0):
        """Mostly a few seconds, sometimes a long pause."""
        stop.wait(max(0.5, min(60.0, self.rng.lognormvariate(0, 0.9) * median)))

    # ------------------------------------------------ what a page load is made of

    def page(self, c: Client):
        _, html = c.get("/")
        for path in re.findall(r'(?:src|href)="([^":]+\.(?:js|css|ico|png))"', html.decode("utf-8", "replace")):
            c.file("/" + path.lstrip("/"))
        for path in ("/rest/admin/application-version", "/rest/admin/application-configuration", "/rest/languages",
                     "/assets/i18n/en.json", "/api/Quantitys/"):
            c.get(path)
        return self.search(c, "")

    def search(self, c: Client, words: str) -> list[dict]:
        found = c.json(f"/rest/products/search?q={quote(words)}") or []
        shown = found[:self.rng.choice([4, 8, 12])]
        for p in shown:  # a browser shows pictures; the app loads fewer
            if p.get("image") and not str(p["image"]).startswith("http"):
                c.file("/assets/public/images/products/" + quote(str(p["image"])))
        return found

    def product(self, c: Client, p: dict):
        c.get(f"/rest/products/{p['id']}/reviews")
        if self.rng.random() < 0.4:
            c.get("/rest/user/whoami")

    def sign_in(self, c: Client, email: str, wrong: int = 0) -> bool:
        for k in range(wrong + 1):
            right = k == wrong
            status, body = c.call("POST", "/rest/user/login",
                                  {"email": email, "password": PASSWORD if right else PASSWORD[:-1] + self.rng.choice("23qw")})
            if status == 200:
                auth = json.loads(body).get("authentication", {})
                c.token, c.basket = auth.get("token"), auth.get("bid")
                c.get("/rest/user/whoami")
                return True
            self.think(5)
        return False

    def look_around(self, c: Client, products: list[dict]):
        """One thing a person might do next."""
        what = self.rng.random()
        if what < 0.35:
            products[:] = self.search(c, self.rng.choice(SEARCHES)) or products
        elif what < 0.75 and products:
            self.product(c, self.rng.choice(products))
        elif what < 0.82:  # the About page, which links the terms
            c.get("/api/Feedbacks/")
            if self.rng.random() < 0.5:
                c.get("/ftp/legal.md")
        elif what < 0.88:
            c.get("/rest/captcha/")
        elif what < 0.94:
            c.get("/rest/memories/")
        else:
            self.page(c)

    # ------------------------------------------------ everyday visitors

    def shopper(self, agent: str | None = None):
        c = Client(self.ip, agent or self.rng.choice(BROWSERS))
        products = self.page(c)
        while not self.over():
            self.think()
            self.look_around(c, products)
        c.close()

    def customer(self, agent: str | None = None):
        c = Client(self.ip, agent or self.rng.choice(BROWSERS))
        products = self.page(c)
        self.think()
        self.sign_in(c, account(self.rng.randrange(ACCOUNTS)), self.rng.choices([0, 1, 2], [75, 18, 7])[0])
        while not self.over():
            self.think()
            what = self.rng.random()
            if c.basket and what < 0.25:
                c.get(f"/rest/basket/{c.basket}")
            elif c.basket and products and what < 0.4:
                c.call("POST", "/api/BasketItems/", {"ProductId": self.rng.choice(products)["id"], "BasketId": str(c.basket), "quantity": 1})
                c.get(f"/rest/basket/{c.basket}")
            else:
                self.look_around(c, products)
        c.close()

    def app(self):
        c = Client(self.ip, f"okhttp/{self.rng.choice(['4.12.0', '5.1.0'])}")
        if self.rng.random() < 0.5:
            self.sign_in(c, account(self.rng.randrange(ACCOUNTS)), self.rng.choices([0, 1], [85, 15])[0])
        products = c.json("/api/Products") or []
        while not self.over():
            self.think(9)
            for _ in range(self.rng.randint(1, 4)):
                if products and self.rng.random() < 0.7:
                    p = self.rng.choice(products)["id"]
                    c.get(f"/api/Products/{p}")
                    c.get(f"/rest/products/{p}/reviews")
                else:
                    products = c.json(f"/rest/products/search?q={quote(self.rng.choice(SEARCHES))}") or products
        c.close()

    def partner(self):
        c = Client(self.ip, self.rng.choice(["PriceFeed/2.3", "python-requests/2.32.4", "Java/21.0.4"]))
        pace = self.rng.uniform(0.3, 2.0)
        while not self.over():
            ids = [p["id"] for p in c.json("/api/Products") or []]
            start = self.rng.randrange(max(1, len(ids)))
            for i in ids[start:start + self.rng.randint(6, 18)]:
                if self.over():
                    break
                c.get(f"/api/Products/{i}")
                stop.wait(pace * self.rng.uniform(0.8, 1.2))
            stop.wait(self.rng.uniform(30, 90))
        c.close()

    def monitor(self):
        c = Client(self.ip, "UptimeCheck/1.0")
        every = self.rng.choice([5, 10, 15, 30])
        while not self.over():
            c.get("/")
            c.get("/rest/admin/application-version")
            stop.wait(every)
        c.close()

    # ------------------------------------------------ unusual but harmless

    def office(self):
        people = []
        for _ in range(self.rng.randint(3, 6)):
            v = Visit(self.ip, random.Random(self.rng.random()))
            v.end = self.end
            people.append(threading.Thread(target=self.rng.choice([v.shopper, v.customer]), daemon=True))
        for t in people:
            t.start()
            stop.wait(self.rng.uniform(2, 25))
        for t in people:
            t.join()

    def crawler(self):
        c = Client(self.ip, "Mozilla/5.0 (compatible; ShopIndexBot/2.1)")
        pages = ["/robots.txt", "/sitemap.xml", "/", "/ftp/legal.md", "/assets/public/favicon_js.ico", "/api/Feedbacks/"]
        pages += [f"/rest/products/{i}/reviews" for i in range(1, 36)]
        pages += [f"/api/Products/{i}" for i in range(1, 36)]
        pages += [f"/rest/products/search?q={quote(w)}" for w in SEARCHES]
        pages += [f"/{p}" for p in ("about", "contact", "blog/2019/summer-juice", "old-shop/index.html", "press", "careers")]
        first, rest = pages[:2], pages[2:]
        self.rng.shuffle(rest)
        pace = self.rng.uniform(1, 4)
        for p in first + rest:
            if self.over():
                break
            c.get(p)
            stop.wait(pace * self.rng.uniform(0.7, 1.3))
        c.close()

    def forgetful(self):
        c = Client(self.ip, self.rng.choice(BROWSERS))
        products = self.page(c)
        self.think()
        email = account(self.rng.randrange(ACCOUNTS))
        tries = self.rng.randint(3, 6)
        for _ in range(tries):
            c.call("POST", "/rest/user/login", {"email": email, "password": self.rng.choice(["Juice2024", "lab-visitor", "Password1", "juice!"])})
            self.think(8)
        c.get(f"/rest/user/security-question?email={quote(email)}")
        self.think(8)
        if self.rng.random() < 0.6:
            c.call("POST", "/rest/user/reset-password", {"email": email, "answer": "Rex", "new": "x", "repeat": "x"})
            self.think(8)
        self.sign_in(c, email)
        while not self.over():
            self.think()
            self.look_around(c, products)
        c.close()


EVERYDAY = {"shopper": 38, "customer": 32, "app": 14, "partner": 9, "monitor": 7}
STRANGERS = {"office": 1, "crawler": 1, "forgetful": 1}


def account(n: int) -> str:
    return f"visitor{n:02d}@lab.test"


def open_accounts():
    """The customers' accounts, made once (a second try answers 400: they exist), each from its own address."""
    c = Client(f"{NET}{FIRST}", BROWSERS[0])
    while not stop.is_set() and c.get("/rest/admin/application-version")[0] != 200:
        c.close()
        stop.wait(2)
    c.close()
    for n in range(ACCOUNTS):
        c = Client(f"{NET}{FIRST + 1 + n % (LAST - FIRST)}", BROWSERS[n % len(BROWSERS)])
        c.call("POST", "/api/Users/", {"email": account(n), "password": PASSWORD, "passwordRepeat": PASSWORD,
                                       "securityQuestion": {"id": 1}, "securityAnswer": "none"})
        c.close()


def take_addresses():
    """Give this container every visitor address (needs NET_ADMIN; the lab network is internal, so nothing leaves it)."""
    dev = subprocess.run("ip -o -4 addr show | grep -F '" + NET + "' | awk '{print $2}' | head -1", shell=True,
                         capture_output=True, text=True, check=True).stdout.strip()
    for n in range(FIRST, LAST + 1):
        subprocess.run(["ip", "addr", "add", f"{NET}{n}/24", "dev", dev], capture_output=True)


def main():
    take_addresses()
    open_accounts()
    rng = random.Random(SEED)
    free = deque((0.0, f"{NET}{n}") for n in range(FIRST + 1, LAST + 1))
    lock = threading.Lock()

    def visit(ip: str, kind: str, seed: float):
        start = utc()
        try:
            getattr(Visit(ip, random.Random(seed)), kind)()
        except Exception as e:  # one broken visit must not stop the others
            print(json.dumps({"error": repr(e)[:200], "ip": ip, "kind": kind}), flush=True)
        print(json.dumps({"ip": ip, "kind": kind, "start": start, "end": utc()}), flush=True)
        with lock:
            free.append((time.time() + REST_S, ip))
            busy.release()

    busy = threading.Semaphore(VISITORS)
    print(json.dumps({"ready": utc(), "visitors": VISITORS, "unusual": UNUSUAL, "seed": SEED}), flush=True)
    while True:
        busy.acquire()
        with lock:
            ready_at, ip = free.popleft()
        time.sleep(max(0.0, ready_at - time.time()))
        group = STRANGERS if rng.random() < UNUSUAL else EVERYDAY
        kind = rng.choices(list(group), list(group.values()))[0]
        threading.Thread(target=visit, args=(ip, kind, rng.random()), daemon=True).start()
        time.sleep(rng.uniform(0.2, 1.5))  # people don't all arrive at once


if __name__ == "__main__":
    main()
