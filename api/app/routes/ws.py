import asyncio
import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..deps import CurrentUser, user_from_token
from ..util import dumps, now_iso
from ..ws import manager

router = APIRouter()

AUTH_TIMEOUT_S = 10


async def _signed_in(ws: WebSocket) -> CurrentUser | None:
    """The first message must be {"type": "auth", "token": "<JWT>"}. Not in the address (/ws?token=...):
    servers and proxies write addresses to their logs, and a token in a log is a way in."""
    try:
        msg = json.loads(await asyncio.wait_for(ws.receive_text(), AUTH_TIMEOUT_S))
        token = msg["token"] if msg["type"] == "auth" else None
    except (asyncio.TimeoutError, ValueError, KeyError, TypeError):
        return None
    return await user_from_token(token)


@router.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    try:
        user = await _signed_in(ws)
    except WebSocketDisconnect:
        return
    if user is None:
        await ws.close(code=4401, reason="invalid or expired token")
        return

    client = manager.add(user.username, user.role)
    manager.push(client, dumps({
        "type": "hello",
        "data": {"username": user.username, "role": user.role},
        "server_ts": now_iso(),
    }))

    async def sender():
        while True:
            await ws.send_text(await client.q.get())

    async def receiver():
        while True:
            msg = await ws.receive_text()
            if msg.strip().lower() == "ping":
                manager.push(client, dumps({"type": "pong", "server_ts": now_iso()}))

    tasks = [asyncio.create_task(sender()), asyncio.create_task(receiver())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        manager.remove(client)
