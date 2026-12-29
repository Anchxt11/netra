"""The gateway's routes (contracts/LIVE_API.md 4.8): approve, undo and watch the two fixes NETRA carries out itself,
and the one call the gateways make."""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from .. import gateway
from ..clickhouse import query_dicts
from ..deps import CurrentUser, analyst_or_admin
from ..settings import settings

router = APIRouter(prefix="/gateway", tags=["gateway"])
_bearer = HTTPBearer(auto_error=False)

Site = Annotated[str, Field(pattern=r"^[a-z0-9-]{1,60}$")]
Id = Annotated[int, Field(ge=1, le=2**62)]


class Approval(BaseModel):
    site: Site
    addresses: list[Annotated[str, Field(max_length=64)]] = Field(min_length=1, max_length=50)
    action: Literal["slow", "block"]
    minutes: int = Field(60, ge=1, le=gateway.LONGEST_MINUTES)
    incident_id: Id | None = None             # the alert row this answers
    suggested_by: str | None = Field(None, max_length=80)  # the model that recommended it; null: the analyst's own choice


class Report(BaseModel):
    """What a gateway says on every call."""
    site: Site
    version: str = Field(max_length=40)
    never_touch: list[Annotated[str, Field(max_length=64)]] = Field([], max_length=1000)
    slow_rate: str | None = Field(None, max_length=20)
    active: list[Id] = Field([], max_length=1100)
    stopped: dict[Id, Annotated[int, Field(ge=0, le=2**62)]] = Field({}, max_length=1100)


async def from_a_gateway(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> None:
    if creds is None or not gateway.key_is_right(creds.credentials):
        raise HTTPException(401, "Not a gateway's key", headers={"WWW-Authenticate": "Bearer"})


@router.get("")
async def state(_: CurrentUser = Depends(analyst_or_admin)):
    return await gateway.current()


@router.get("/effect")
async def effect(
    site: Annotated[str, Query(pattern=r"^[a-z0-9-]{1,60}$")],
    address: Annotated[list[str], Query(min_length=1, max_length=50)],
    _: CurrentUser = Depends(analyst_or_admin),
):
    """Before approving: what these addresses did at this site in the last 24 hours. `accounts` are people who
    signed in from there and would be slowed or blocked too, because one address can be many people."""
    try:
        rows = await query_dicts(
            f"""SELECT count() AS requests, countIf(status = 'failure') AS failed,
                       uniqExactIf(user, event_type = 'login' AND status = 'success' AND user NOT IN ('', '-')) AS accounts,
                       countIf(event_ts > now64(3) - INTERVAL 5 MINUTE) AS last_5_min
                FROM {settings.clickhouse_table}
                WHERE host = {{site:String}} AND ip IN {{address:Array(String)}} AND event_ts > now64(3) - INTERVAL 24 HOUR""",
            {"site": site, "address": address})
    except Exception as e:
        raise HTTPException(503, f"ClickHouse unavailable: {type(e).__name__}")
    return {"hours": 24, **{k: int(v) for k, v in rows[0].items()}}


@router.post("/fixes", status_code=201)
async def approve(body: Approval, user: CurrentUser = Depends(analyst_or_admin)):
    try:
        done = await gateway.approve(body.site, body.addresses, body.action, body.minutes, user.username,
                                     body.incident_id, body.suggested_by)
    except gateway.Refused as e:
        raise HTTPException(409, str(e))
    if not done["fixes"]:
        raise HTTPException(409, " ".join(r["why"] for r in done["refused"]))
    return done


@router.delete("/fixes/{fix_id}")
async def undo(fix_id: int, user: CurrentUser = Depends(analyst_or_admin)):
    row = await gateway.undo(fix_id, user.username)
    if row is None:
        raise HTTPException(404, "That fix is not in force any more.")
    return row


@router.post("/sync", dependencies=[Depends(from_a_gateway)])
async def sync(r: Report):
    return {"fixes": await gateway.sync(r.site, r.version, r.never_touch, r.slow_rate, r.active, r.stopped)}
