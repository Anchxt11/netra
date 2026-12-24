"""Signing in: guessing is limited, a switched-off account is out at once, and the live feed needs a token.

Runs the API's routes on a real embedded Postgres (`pip install pgserver`; skipped without it)."""
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
asyncpg = pytest.importorskip("asyncpg")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "api"))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402

from app import db  # noqa: E402
from app.login_limit import PER_ACCOUNT, PER_ADDRESS, WINDOW_S, LoginLimit  # noqa: E402
from app.routes import auth, ws  # noqa: E402
from app.settings import Settings  # noqa: E402

PASSWORDS = {"admin": "test-only-admin", "analyst": "test-only-analyst"}


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


# --------------------------------------------------------------------------- the limit itself

def test_five_wrong_passwords_then_a_wait():
    clock = Clock()
    limit = LoginLimit(clock)
    assert [limit.start("1.1.1.1", "admin") for _ in range(PER_ACCOUNT)] == [0] * PER_ACCOUNT
    assert 0 < limit.start("1.1.1.1", "ADMIN") <= WINDOW_S + 1   # another spelling is the same account
    assert limit.start("1.1.1.1", "analyst") == 0                # another account, or the owner elsewhere, is not held up
    assert limit.start("2.2.2.2", "admin") == 0
    clock.now += WINDOW_S
    assert limit.start("1.1.1.1", "admin") == 0


def test_one_address_cannot_go_through_many_accounts():
    limit = LoginLimit(Clock())
    waits = [limit.start("1.1.1.1", f"user{i}") for i in range(PER_ADDRESS + 5)]
    assert waits[:PER_ADDRESS] == [0] * PER_ADDRESS and all(waits[PER_ADDRESS:])


def test_a_right_password_clears_the_count_and_nothing_is_kept():
    clock = Clock()
    limit = LoginLimit(clock)
    for _ in range(100):  # signing in often is fine
        assert limit.start("1.1.1.1", "admin") == 0
        limit.succeeded("1.1.1.1", "admin")
    assert limit.tries == {}


# --------------------------------------------------------------------------- the routes

@pytest.fixture(scope="module")
def pg(tmp_path_factory):
    pgserver = pytest.importorskip("pgserver")
    return pgserver.get_server(str(tmp_path_factory.mktemp("pg")), cleanup_mode="stop").get_uri()


@pytest.fixture
def client(pg, monkeypatch):
    monkeypatch.setattr(db.settings, "admin_password", PASSWORDS["admin"])
    monkeypatch.setattr(db.settings, "analyst_password", PASSWORDS["analyst"])
    monkeypatch.setattr(auth, "limit", LoginLimit())

    @asynccontextmanager
    async def lifespan(app):
        pool = await asyncpg.create_pool(pg, min_size=1, max_size=4)
        monkeypatch.setattr(db, "_pool", pool)
        await pool.execute((ROOT / "api/db/init.sql").read_text(encoding="utf-8"))
        await pool.execute("TRUNCATE users CASCADE")
        await db.seed_users()
        yield
        await pool.close()

    app = FastAPI(lifespan=lifespan)
    app.include_router(auth.router)
    app.include_router(ws.router)
    with TestClient(app) as c:
        c.sql = lambda query, *args: c.portal.call(lambda: db.get_pool().execute(query, *args))
        yield c


def login(client, name="analyst", password=None):
    return client.post("/auth/login", json={"username": name, "password": password or PASSWORDS[name]})


def bearer(answer):
    return {"authorization": f"Bearer {answer.json()['access_token']}"}


def test_guessing_is_stopped_even_with_the_right_password_last(client):
    assert login(client).status_code == 200
    assert [login(client, password="wrong").status_code for _ in range(PER_ACCOUNT)] == [401] * PER_ACCOUNT
    blocked = login(client)
    assert blocked.status_code == 429 and 0 < int(blocked.headers["retry-after"]) <= WINDOW_S + 1
    assert login(client, "admin").status_code == 200


def test_an_unknown_name_costs_the_same_password_check(client, monkeypatch):
    checked = []
    real = auth.verify_password
    monkeypatch.setattr(auth, "verify_password", lambda h, p: checked.append(h[:9]) or real(h, p))
    a, b = login(client, password="wrong"), login(client, "nobody", "wrong")
    assert (a.status_code, a.json()) == (b.status_code, b.json()) == (401, {"detail": "Invalid credentials"})
    assert checked == ["$argon2id"] * 2


def test_a_switched_off_account_is_out_at_once(client):
    headers = bearer(login(client))
    assert client.get("/auth/me", headers=headers).json()["role"] == "analyst"
    assert client.get("/users", headers=headers).status_code == 403
    client.sql("UPDATE users SET role = 'admin' WHERE username = 'analyst'")
    assert client.get("/users", headers=headers).status_code == 200
    client.sql("UPDATE users SET is_active = false WHERE username = 'analyst'")
    assert client.get("/auth/me", headers=headers).status_code == 401
    assert login(client).status_code == 401


def test_the_live_feed_needs_a_token_in_its_first_message(client, monkeypatch):
    token = login(client).json()["access_token"]
    with client.websocket_connect("/ws") as sock:
        sock.send_json({"type": "auth", "token": token})
        hello = sock.receive_json()
        assert hello["type"] == "hello" and hello["data"] == {"username": "analyst", "role": "analyst"}
        sock.send_text("ping")
        assert sock.receive_json()["type"] == "pong"

    def refused(url="/ws", send=None):
        with client.websocket_connect(url) as sock:
            if send is not None:
                sock.send_text(send)
            with pytest.raises(WebSocketDisconnect) as e:
                sock.receive_json()
        return e.value.code

    bad = ["ping", "[]", "null", '{"type": "auth"}', '{"type": "auth", "token": 5}', '{"type": "auth", "token": "x.y.z"}',
           f'{{"type": "hello", "token": "{token}"}}']
    assert [refused(send=m) for m in bad] == [4401] * len(bad)
    monkeypatch.setattr(ws, "AUTH_TIMEOUT_S", 0.05)
    assert refused(f"/ws?token={token}") == 4401                 # the old way in is closed; silence too


def test_a_new_password_in_the_settings_replaces_the_old_one(client, monkeypatch):
    monkeypatch.setattr(db.settings, "admin_password", "test-only-second")
    client.portal.call(db.seed_users)
    assert login(client, "admin").status_code == 401
    assert login(client, "admin", "test-only-second").status_code == 200
    assert login(client).status_code == 200


def test_the_signing_key_is_never_a_known_one(monkeypatch):
    monkeypatch.delenv("JWT_SECRET", raising=False)
    a, b = Settings(_env_file=None).jwt_secret, Settings(_env_file=None).jwt_secret
    assert len(a) == 64 and a != b
    monkeypatch.setenv("JWT_SECRET", "")      # what docker-compose.yaml passes when .env has none
    assert len(Settings(_env_file=None).jwt_secret) == 64
    monkeypatch.setenv("JWT_SECRET", "mine")
    assert Settings(_env_file=None).jwt_secret == "mine"
