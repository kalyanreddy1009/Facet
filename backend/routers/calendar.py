"""Calendar-detected interviews (Section 10's calendar-sync subsection)."""

import asyncio
import logging
import sqlite3
from typing import Optional
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from routers.tracker import require_contact_of, utc_timestamp
from services import db
from services.calendar_sync import (
    SYNC_FAILED,
    delete_calendar_config,
    masked_config,
    run_calendar_sync,
    save_calendar_config,
)

router = APIRouter()

logger = logging.getLogger("facet.calendar")

FEED_URL_HINT = "Paste the calendar's secret address, starting with https://"


class CalendarConfigBody(BaseModel):
    ics_url: str


class ConfirmBody(BaseModel):
    application_id: Optional[int] = None
    contact_id: Optional[int] = None
    round_name: str = "Interview"


def _feed_url(raw: str) -> str:
    """The feed address as it will be fetched: trimmed, webcal:// made https://,
    and only http or https with a host. Anything else is refused, because the
    address is a credential and a file:// or ftp:// one is never a calendar."""
    url = raw.strip()
    if url[:9].lower() == "webcal://":
        url = "https://" + url[9:]
    try:
        parts = urlsplit(url)
    except ValueError:
        raise HTTPException(status_code=400, detail=FEED_URL_HINT)
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise HTTPException(status_code=400, detail=FEED_URL_HINT)
    return url


@router.get("/api/calendar/config")
async def get_calendar_config():
    return masked_config()


@router.post("/api/calendar/config")
async def set_calendar_config(body: CalendarConfigBody):
    save_calendar_config(_feed_url(body.ics_url))
    return masked_config()


@router.delete("/api/calendar/config")
async def remove_calendar_config():
    delete_calendar_config()
    return {"configured": False}


@router.post("/api/calendar/sync")
async def sync_calendar():
    try:
        # Up to 20s of network, so off the event loop. to_thread carries the user
        # ContextVar; run_in_executor would read the wrong database.
        return await asyncio.to_thread(run_calendar_sync)
    except Exception as exc:  # network/parse failures shouldn't crash the app
        # The type only: the message can carry the feed address.
        logger.error("[Facet] calendar sync failed in the router: %s", type(exc).__name__)
        return dict(SYNC_FAILED)


@router.get("/api/calendar/suggestions")
async def list_suggestions():
    return await db.fetch_all(
        "SELECT * FROM suggested_interviews WHERE dismissed = 0 ORDER BY scheduled_at ASC"
    )


@router.post("/api/calendar/suggestions/{suggestion_id}/confirm")
async def confirm_suggestion(suggestion_id: int, body: ConfirmBody):
    suggestion = await db.fetch_one(
        "SELECT * FROM suggested_interviews WHERE id = ?", (suggestion_id,)
    )
    if not suggestion:
        raise HTTPException(status_code=404, detail="Suggestion not found")
    if suggestion["dismissed"]:
        raise HTTPException(status_code=409, detail="This suggestion was already handled")

    # A suggestion's contact belongs to the application it was matched to. If
    # the person picks a different application, that contact must not follow.
    if body.application_id is not None:
        application_id = body.application_id
        same_application = application_id == suggestion["application_id"]
    else:
        application_id = suggestion["application_id"]
        same_application = True
    if application_id is None:
        raise HTTPException(
            status_code=400,
            detail="This suggestion has no matched application - pick one explicitly.",
        )
    application = await db.fetch_one("SELECT 1 FROM applications WHERE id = ?", (application_id,))
    if not application:
        raise HTTPException(status_code=400, detail="No application with that id")

    if body.contact_id is not None:
        contact_id = body.contact_id
    elif same_application:
        contact_id = suggestion["contact_id"]
    else:
        contact_id = None
    await require_contact_of(application_id, contact_id)

    round_name = body.round_name.strip() or "Interview"
    scheduled_at = utc_timestamp(suggestion["scheduled_at"])
    # The claim is inside the INSERT, so the check and the write are one SQL
    # statement. For a suggestion already dismissed, the SELECT yields a NULL
    # application_id, which the NOT NULL column refuses: the transaction rolls
    # back and nothing is written. That refusal is the only reliable signal
    # here, because lastrowid keeps its old value when an INSERT writes no row.
    try:
        interview_id, _ = await db.execute_atomic(
            [
                (
                    """INSERT INTO interviews (application_id, contact_id, round_name, scheduled_at)
                       SELECT CASE WHEN dismissed = 0 THEN ? ELSE NULL END, ?, ?, ?
                       FROM suggested_interviews WHERE id = ?""",
                    (application_id, contact_id, round_name, scheduled_at, suggestion_id),
                ),
                ("UPDATE suggested_interviews SET dismissed = 1 WHERE id = ?", (suggestion_id,)),
            ]
        )
    except sqlite3.IntegrityError:
        current = await db.fetch_one(
            "SELECT dismissed FROM suggested_interviews WHERE id = ?", (suggestion_id,)
        )
        if current and current["dismissed"]:
            raise HTTPException(status_code=409, detail="This suggestion was already handled")
        raise
    return await db.fetch_one("SELECT * FROM interviews WHERE id = ?", (interview_id,))


@router.post("/api/calendar/suggestions/{suggestion_id}/dismiss")
async def dismiss_suggestion(suggestion_id: int):
    suggestion = await db.fetch_one(
        "SELECT * FROM suggested_interviews WHERE id = ?", (suggestion_id,)
    )
    if not suggestion:
        raise HTTPException(status_code=404, detail="Suggestion not found")
    await db.execute(
        "UPDATE suggested_interviews SET dismissed = 1 WHERE id = ?", (suggestion_id,)
    )
    return {"dismissed": True}
