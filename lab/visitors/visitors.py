#!/usr/bin/env python3
"""Ordinary visitors for the lab's shop, each from an address of their own.

Real HTTP requests to Juice Shop through the gateway, like the attackers', so the web model (ml/web) can learn what
normal looks like and the live lab has some. What people do, and when, is scripted by us, not recorded from people:
docs/ML_WEB.md says so next to every number. What each step asks the shop for was copied from a real Chrome.

Everyday visitors:
  shopper   a browser: looks at products, searches, opens the other pages, sometimes sends feedback
  customer  a browser: signs in (sometimes mistyping the password first) or opens an account, fills a basket;
            some change it, write a review, try a discount code or order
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
import gzip
import http.client
import json
import os
import random
import re
import socket
import struct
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
OPINIONS = ["Tastes fine.", "Would buy again!", "A bit too sweet for me.", "Arrived warm, but good.", "My kids love it.",
            "Not worth the price (sorry).", "Best one so far :-)", "Exactly as described, thank you."]
CODE = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

stop = threading.Event()


def utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class Client:
    """One device at one address."""

    def __init__(self, ip: str, agent: str):
        self.ip, self.agent, self.conn = ip, agent, None
        self.token, self.basket, self.etag = None, None, None

    def connect(self):
        return http.client.HTTPConnection(HOST, 80, timeout=20, source_address=(self.ip, 0))

    def call(self, method: str, path: str, body: dict | str | None = None, **headers) -> tuple[int, bytes]:
        headers = {"User-Agent": self.agent, "Accept": "*/*", "Accept-Encoding": "gzip"} | {k.replace("_", "-"): v for k, v in headers.items()}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if isinstance(body, dict):
            body, headers["Content-Type"] = json.dumps(body), "application/json"
        for _ in range(2):  # the server may have closed an idle connection: open a new one once
            try:
                self.conn = self.conn or self.connect()
                self.conn.request(method, path, body, headers)
                r = self.conn.getresponse()
                answer, self.etag = r.read(), r.getheader("ETag")
                return r.status, gzip.decompress(answer) if r.getheader("Content-Encoding") == "gzip" else answer
            except (OSError, http.client.HTTPException):
                self.hang_up()
        return 0, b""

    def get(self, path: str) -> tuple[int, bytes]:
        return self.call("GET", path)

    def answer(self, method: str, path: str, body: dict | None = None) -> dict:
        """The JSON in the answer, or {} when there is none."""
        _, text = self.get(path) if method == "GET" else self.call(method, path, body)
        try:
            found = json.loads(text)
            return found if isinstance(found, dict) else {}
        except ValueError:
            return {}

    def data(self, path: str):
        return self.answer("GET", path).get("data")

    def signed_in(self):
        self.get("/rest/user/whoami")

    def hang_up(self):
        if self.conn:
            self.conn.close()
        self.conn = None

    close = hang_up


class Browser(Client):
    """The shop in a browser. Each page asks for what a real Chrome asked for there. What it already has, it asks for
    again with "only if it changed", which the shop answers with 304 and nothing else."""

    def __init__(self, ip: str, agent: str, rng: random.Random):
        super().__init__(ip, agent)
        self.rng, self.kept, self.socket, self.font = rng, {}, None, None
        self.sharp = "-2x" if "Mobile" in agent else rng.choice(["-1x", "-1x", "-2x"])

    def get(self, path: str) -> tuple[int, bytes]:
        version, body = self.kept.get(path, (None, b""))
        status, new = self.call("GET", path, **({"If_None_Match": version} if version else {}))
        if status == 304:
            return 200, body
        if status == 200 and self.etag:
            self.kept[path] = (self.etag, new if len(new) < 100_000 else b"")  # programs and pictures aren't read again
        return status, new

    def open(self):
        """The first page, or a reload."""
        self.leave()
        _, html = self.get("/")
        for file in dict.fromkeys(re.findall(r'(?:src|href)="([^":]+\.(?:js|css|ico|png))"', html.decode("utf-8", "replace"))):
            _, text = self.get("/" + file.lstrip("/"))
            if file.endswith(".css") and (font := re.search(rb"media/material-icons-\w+\.woff2", text)):
                self.font = "/" + font[0].decode()
        tag = lambda: "".join(self.rng.choices("abcdefghijklmnopqrstuvwxyz0123456789", k=8))
        _, hello = self.get(f"/socket.io/?EIO=4&transport=polling&t={tag()}")
        for path in ["/assets/i18n/en.json"] + ["/rest/admin/application-version"] * 2 + ["/rest/admin/application-configuration"] * self.rng.randint(4, 6):
            self.get(path)
        self.get("/assets/public/images/JuiceShop_Logo.png")
        if sid := re.search(rb'"sid":"([\w-]+)"', hello):
            sid = sid[1].decode()
            self.call("POST", f"/socket.io/?EIO=4&transport=polling&t={tag()}&sid={sid}", "40", Content_Type="text/plain;charset=UTF-8")
            if self.font:
                self.get(self.font)
            self.get(f"/socket.io/?EIO=4&transport=polling&t={tag()}&sid={sid}")
            self.listen(f"/socket.io/?EIO=4&transport=websocket&sid={sid}")
        self.get("/rest/languages")
        if self.token:
            self.get("/rest/user/whoami?fields=email")
            self.get("/rest/user/whoami")
            self.get(f"/rest/basket/{self.basket}")
        if self.rng.random() < 0.35:
            self.news(self.rng.randint(1, 10))
        for _ in range(2):
            self.get("/api/Challenges/?name=Score%20Board")

    def listen(self, path: str):
        """The shop sends news to open pages over a connection that stays open (a WebSocket)."""
        try:
            self.socket = self.connect()
            self.socket.request("GET", path, headers={"User-Agent": self.agent, "Connection": "Upgrade", "Upgrade": "websocket",
                                                      "Sec-WebSocket-Version": "13", "Sec-WebSocket-Key": "bGFiLXZpc2l0b3ItMDAwMQ=="})
            self.socket.getresponse()
            for word in ("2probe", "5"):  # the shop's way of saying "this connection works, use it"
                self.socket.sock.sendall(bytes([0x81, 0x80 | len(word)]) + bytes(4) + word.encode())
        except (OSError, http.client.HTTPException, AttributeError):
            self.leave()

    def news(self, n: int = 1):
        """The shop is a training ground: it tells every open page when someone solved one of its puzzles."""
        for _ in range(n):
            self.get("/rest/continue-code")

    def leave(self):
        if self.socket:
            self.socket.close()
        self.socket = None

    def close(self):
        self.leave()
        self.hang_up()

    def products(self, words: str = "") -> list[dict]:
        """The page with the products. Searching happens in the browser: the shop isn't told the words."""
        found = self.data("/rest/products/search?q=") or []
        self.get("/api/Quantitys/")
        shown = [p for p in found if words.lower() in f"{p.get('name')} {p.get('description')}".lower()][:15]
        again = self.rng.random() < 0.3  # does the browser ask about pictures it has?
        for p in shown:
            picture = "/assets/public/images/products/" + quote(str(p.get("image")).rpartition(".")[0]) + self.sharp + ".avif"
            if not str(p.get("image")).startswith("http") and (again or picture not in self.kept):
                self.get(picture)
        return found

    def product(self, p: dict):
        self.get(f"/rest/products/{p['id']}/reviews")
        if self.token:
            self.get("/rest/user/whoami?fields=email")

    def about(self):
        self.get("/rest/admin/application-configuration")
        self.get("/api/Feedbacks/")
        for picture in self.rng.sample(["1.jpg", "2.jpg", "3.jpg", "4.jpg", "5.png", "6.jpg", "7.jpg"], self.rng.randint(2, 6)):
            self.get("/assets/public/images/carousel/" + picture)
        if self.rng.random() < 0.4:
            self.get("/ftp/legal.md")  # the terms

    def privacy_policy(self):
        self.get("/assets/public/images/padding/81px.png")
        self.get("/rest/admin/application-configuration")

    def photo_wall(self):
        self.get("/rest/admin/application-configuration")
        self.get("/assets/public/images/products/no-results.png")
        for m in self.data("/rest/memories/") or []:
            path = "/" + quote(str(m.get("imagePath")).partition("#")[0], safe="/!$&'()*+,;=:@[]|^~")
            if path not in self.kept:
                self.get(path)

    def signed_in(self):
        for path in ("/rest/user/whoami?fields=email", "/rest/user/whoami") * 2:
            self.get(path)
        self.get(f"/rest/basket/{self.basket}")

    def in_basket(self) -> dict[int, dict]:
        """Product number -> its line in the basket."""
        found = self.data(f"/rest/basket/{self.basket}") or {}
        return {p["id"]: p["BasketItem"] for p in found.get("Products", [])}

    def show_basket(self) -> dict[int, dict]:
        self.get("/rest/user/whoami?fields=email")
        return self.in_basket()

    def set_quantity(self, item: dict, quantity: int):
        self.get(f"/api/BasketItems/{item['id']}")
        self.call("PUT", f"/api/BasketItems/{item['id']}", {"quantity": quantity})
        self.in_basket()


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

    def times(self, chance: float, most: int) -> int:
        """How often this person does something that only some people do."""
        return self.rng.randint(1, most) if self.rng.random() < chance else 0

    # ------------------------------------------------ what people do in the shop

    def sign_in(self, c: Client, email: str, wrong: int = 0) -> bool:
        for k in range(wrong + 1):
            right = k == wrong
            auth = c.answer("POST", "/rest/user/login",
                            {"email": email, "password": PASSWORD if right else PASSWORD[:-1] + self.rng.choice("23qw")}).get("authentication")
            if auth:
                c.token, c.basket = auth.get("token"), auth.get("bid")
                c.signed_in()
                return True
            self.think(5)
        return False

    def sign_up(self, b: Browser) -> str:
        email = f"new{self.rng.randrange(10**8)}@lab.test"
        b.get("/api/SecurityQuestions/")
        self.think(15)
        new = b.answer("POST", "/api/Users/", new_account(email)).get("data") or {}
        b.call("POST", "/api/SecurityAnswers/", {"UserId": new.get("id"), "answer": "none", "SecurityQuestionId": 1})
        self.think(3)
        return email

    def add(self, b: Browser, products: list[dict]):
        if not products:
            return
        p = self.rng.choice(products)["id"]
        inside = b.in_basket()
        if p in inside:
            b.set_quantity(inside[p], inside[p]["quantity"] + 1)
        else:
            b.call("POST", "/api/BasketItems/", {"ProductId": p, "BasketId": str(b.basket), "quantity": 1})
        b.get(f"/api/Products/{p}?d={quote(datetime.now().strftime('%a %b %d %Y'))}")
        b.in_basket()

    def change_basket(self, b: Browser, products: list[dict]):
        """The + button, pressed a few times, or the bin."""
        inside = list(b.show_basket().values())
        self.think(3)
        if not inside:
            return
        item = self.rng.choice(inside)
        if self.rng.random() < 0.25:
            b.call("DELETE", f"/api/BasketItems/{item['id']}")
            b.in_basket()
            return
        for more in range(1, 1 + self.rng.randint(1, 3)):
            b.set_quantity(item, item["quantity"] + more)
            stop.wait(self.rng.uniform(0.4, 1.5))

    def try_code(self, b: Browser, products: list[dict]):
        """A discount code from a friend or a website. Most have run out."""
        b.call("PUT", f"/rest/basket/{b.basket}/coupon/{''.join(self.rng.choices(CODE, k=10))}", {})

    def review(self, b: Browser, products: list[dict]):
        if products:
            p = self.rng.choice(products)
            b.product(p)
            self.think(15)
            b.call("PUT", f"/rest/products/{p['id']}/reviews", {"message": self.rng.choice(OPINIONS), "author": "visitor"})
            b.get(f"/rest/products/{p['id']}/reviews")

    def contact(self, b: Browser, products: list[dict]):
        b.get("/rest/user/whoami?fields=id,email")
        puzzle = b.answer("GET", "/rest/captcha/")
        if self.rng.random() < 0.3:
            self.think(20)
            b.call("POST", "/api/Feedbacks/", {"captchaId": puzzle.get("captchaId"), "captcha": puzzle.get("answer"),
                                               "comment": self.rng.choice(OPINIONS), "rating": self.rng.randint(1, 5)})
            b.get("/rest/captcha/")

    def order(self, b: Browser, products: list[dict]):
        """Address, delivery, a test card, and pay."""
        if not b.show_basket():
            self.add(b, products)
        self.think(4)
        known = b.data("/api/Addresss") or []
        if not known:
            self.think(20)
            b.call("POST", "/api/Addresss/", {"country": "India", "fullName": "Lab Visitor", "mobileNum": 9876543210, "zipCode": "560001",
                                              "streetAddress": "1 Lab Road", "city": "Bengaluru", "state": "Karnataka"})
            known = b.data("/api/Addresss") or [{}]
        address = known[0].get("id")
        self.think(3)
        b.get("/api/Deliverys")
        b.get(f"/api/Addresss/{address}")
        self.think(4)
        delivery = self.rng.randint(1, 3)
        for path in (f"/api/Deliverys/{delivery}", "/rest/admin/application-configuration", "/rest/wallet/balance"):
            b.get(path)
        cards = b.data("/api/Cards") or []
        if not cards:
            self.think(15)
            b.call("POST", "/api/Cards/", {"fullName": "Lab Visitor", "cardNum": 4111111111111111, "expMonth": "12", "expYear": "2099"})
            cards = b.data("/api/Cards") or [{}]
        self.think(5)
        b.show_basket()
        for path in (f"/api/Deliverys/{delivery}", f"/api/Cards/{cards[0].get('id')}", f"/api/Addresss/{address}"):
            b.get(path)
        self.think(5)
        done = b.answer("POST", f"/rest/basket/{b.basket}/checkout", {"couponData": "bnVsbA==", "orderDetails": {
            "paymentId": str(cards[0].get("id")), "addressId": str(address), "deliveryMethodId": str(delivery)}})
        for path in (f"/rest/track-order/{done.get('orderConfirmation')}", "/rest/admin/application-configuration",
                     f"/rest/basket/{b.basket}", f"/api/Addresss/{address}"):
            b.get(path)
        if self.rng.random() < 0.3:
            self.think()
            b.get("/rest/order-history")
            b.get("/assets/public/images/products/no-results.png")

    def look_around(self, b: Browser, products: list[dict]):
        """One thing a person might do next."""
        what = self.rng.random()
        if what < 0.28:
            products[:] = b.products(self.rng.choice(SEARCHES)) or products
        elif what < 0.72 and products:
            b.product(self.rng.choice(products))
        elif what < 0.79:
            b.about()
        elif what < 0.85:
            self.contact(b, products)
        elif what < 0.89:
            b.photo_wall()
        elif what < 0.92:  # the sign-in page, and the one behind it
            b.get("/rest/admin/application-configuration")
            b.get("/api/SecurityQuestions/")
        elif what < 0.94:
            b.privacy_policy()
        elif what < 0.96:
            b.news()
        else:
            b.open()
            products[:] = b.products() or products

    # ------------------------------------------------ everyday visitors

    def browser(self) -> tuple[Browser, list[dict]]:
        b = Browser(self.ip, self.rng.choice(BROWSERS), self.rng)
        b.open()
        return b, b.products()

    def shopper(self):
        b, products = self.browser()
        while not self.over():
            self.think()
            self.look_around(b, products)
        b.close()

    def customer(self):
        b, products = self.browser()
        self.think()
        b.get("/rest/admin/application-configuration")
        email = self.sign_up(b) if self.rng.random() < 0.2 else account(self.rng.randrange(ACCOUNTS))
        self.sign_in(b, email, self.rng.choices([0, 1, 2], [75, 18, 7])[0])
        errands = ([self.add] * self.rng.randint(1, 5) + [self.change_basket] * self.times(0.4, 3) + [self.try_code] * self.times(0.15, 4)
                   + [self.review] * self.times(0.25, 3))
        self.rng.shuffle(errands)
        errands += [self.order] * self.times(0.4, 1)
        while not self.over():
            self.think()
            if b.basket and errands and self.rng.random() < 0.4:
                errands.pop(0)(b, products)
            elif b.basket and self.rng.random() < 0.1:
                b.show_basket()
            else:
                self.look_around(b, products)
        b.close()

    def app(self):
        c = Client(self.ip, f"okhttp/{self.rng.choice(['4.12.0', '5.1.0'])}")
        if self.rng.random() < 0.5:
            self.sign_in(c, account(self.rng.randrange(ACCOUNTS)), self.rng.choices([0, 1], [85, 15])[0])
        products = c.data("/api/Products") or []
        while not self.over():
            self.think(9)
            for _ in range(self.rng.randint(1, 4)):
                if c.basket and products and self.rng.random() < 0.15:
                    c.call("POST", "/api/BasketItems/", {"ProductId": self.rng.choice(products)["id"], "BasketId": str(c.basket), "quantity": 1})
                    c.get(f"/rest/basket/{c.basket}")
                elif products and self.rng.random() < 0.7:
                    p = self.rng.choice(products)["id"]
                    c.get(f"/api/Products/{p}")
                    c.get(f"/rest/products/{p}/reviews")
                else:
                    products = c.data(f"/rest/products/search?q={quote(self.rng.choice(SEARCHES))}") or products
        c.close()

    def partner(self):
        c = Client(self.ip, self.rng.choice(["PriceFeed/2.3", "python-requests/2.32.4", "Java/21.0.4"]))
        pace = self.rng.uniform(0.3, 2.0)
        while not self.over():
            ids = [p["id"] for p in c.data("/api/Products") or []]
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
        b, products = self.browser()
        self.think()
        b.get("/rest/admin/application-configuration")
        email = account(self.rng.randrange(ACCOUNTS))
        for _ in range(self.rng.randint(3, 6)):
            b.call("POST", "/rest/user/login", {"email": email, "password": self.rng.choice(["Juice2024", "lab-visitor", "Password1", "juice!"])})
            self.think(8)
        b.get(f"/rest/user/security-question?email={quote(email)}")
        self.think(8)
        for pet in self.rng.sample(["Rex", "Bella", "Max", "Luna"], self.rng.choice([0, 1, 1, 2, 3])):
            b.call("POST", "/rest/user/reset-password", {"email": email, "answer": pet, "new": "x", "repeat": "x"})
            self.think(8)
        self.sign_in(b, email)
        while not self.over():
            self.think()
            self.look_around(b, products)
        b.close()


EVERYDAY = {"shopper": 38, "customer": 32, "app": 14, "partner": 9, "monitor": 7}
STRANGERS = {"office": 1, "crawler": 1, "forgetful": 1}


def account(n: int) -> str:
    return f"visitor{n:02d}@lab.test"


def new_account(email: str) -> dict:
    return {"email": email, "password": PASSWORD, "passwordRepeat": PASSWORD, "securityQuestion": {"id": 1}, "securityAnswer": "none"}


def open_accounts(addresses: list[str]):
    """The customers' accounts, made once (a second try answers 400: they exist), each from an address of its own."""
    c = Client(f"{NET}{FIRST}", BROWSERS[0])
    while not stop.is_set() and c.get("/rest/admin/application-version")[0] != 200:
        c.close()
        stop.wait(2)
    c.close()
    for n in range(ACCOUNTS):
        c = Client(addresses[n % len(addresses)], BROWSERS[n % len(BROWSERS)])
        c.call("POST", "/api/Users/", new_account(account(n)))
        c.close()


def take_addresses():
    """Give this container every visitor address (needs NET_ADMIN; the lab network is internal, so nothing leaves it)."""
    dev = subprocess.run("ip -o -4 addr show | grep -F '" + NET + "' | awk '{print $2}' | head -1", shell=True,
                         capture_output=True, text=True, check=True).stdout.strip()
    # Tell the others on the network where these addresses are now (ARP). They may remember an earlier container, and
    # would send their answers there for ten seconds before asking again.
    with socket.socket(socket.AF_PACKET, socket.SOCK_RAW) as wire:
        wire.bind((dev, 0))
        mac = wire.getsockname()[4]
        for n in range(FIRST, LAST + 1):
            subprocess.run(["ip", "addr", "add", f"{NET}{n}/24", "dev", dev], capture_output=True)
            ip = socket.inet_aton(f"{NET}{n}")
            wire.send(b"\xff" * 6 + mac + b"\x08\x06" + struct.pack("!HHBBH", 1, 0x0800, 6, 4, 1) + mac + ip + bytes(6) + ip)


def main():
    take_addresses()
    addresses = [f"{NET}{n}" for n in range(FIRST + 1, LAST + 1)]
    used = addresses[-ACCOUNTS:]
    open_accounts(used)
    rng = random.Random(SEED)
    free = deque((time.time() + REST_S if ip in used else 0.0, ip) for ip in addresses)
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
