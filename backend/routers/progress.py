"""Read models for the first-run checklist and the skill gaps across cuts.

GET /api/onboarding tells a new person what to do next, from four cheap
existence checks. GET /api/skill-gaps lists the missing skills that keep
coming up across saved cuts. Neither writes anything except the dismissal,
which is a setting.
"""

import logging

from fastapi import APIRouter
from pydantic import BaseModel

from services import db, paths, profile_schema, settings_store, skill_gaps

logger = logging.getLogger("facet")

router = APIRouter()

DISMISSED_KEY = "onboarding_dismissed"
SENT_STATUSES = ("Set", "Interviewing", "Offer")

_STEPS_SQL = f"""SELECT
  EXISTS(SELECT 1 FROM seen_postings) AS postings,
  EXISTS(SELECT 1 FROM application_cuts) OR EXISTS(
    SELECT 1 FROM applications
    WHERE (docx_path IS NOT NULL AND docx_path <> '')
       OR (resume_path IS NOT NULL AND resume_path <> '')) AS cut,
  EXISTS(SELECT 1 FROM application_events
    WHERE status IN ({", ".join("?" for _ in SENT_STATUSES)})) AS sent"""

_CUTS_SQL = """SELECT c.application_id, c.fields, a.company, a.role_title
    FROM application_cuts c JOIN applications a ON a.id = c.application_id
    ORDER BY c.application_id"""


class OnboardingPatch(BaseModel):
    dismissed: bool


def _stone_done() -> bool:
    """A profile that loads, names the person, and has a role or a skill."""
    if not paths.PROFILE_PATH.exists():
        return False
    try:
        profile = profile_schema.load_profile()
    except (OSError, ValueError) as exc:
        logger.info("[Facet] onboarding: profile is not usable yet: %s", exc)
        return False
    return bool(str(profile.get("name", "")).strip()) and bool(profile.get("roles") or profile.get("skills"))


def _load_profile_or_none() -> dict | None:
    """The current profile for the support check, or None when there is no valid one."""
    if not paths.PROFILE_PATH.exists():
        return None
    try:
        return profile_schema.load_profile()
    except (OSError, ValueError) as exc:
        logger.info("[Facet] skill gaps: no valid profile, nothing is left out: %s", exc)
        return None


async def _onboarding_state() -> dict:
    row = await db.fetch_one(_STEPS_SQL, SENT_STATUSES)
    steps = [
        {"id": "stone", "done": _stone_done()},
        # A cut is a job description read, synced or pasted: either finishes this step.
        {"id": "postings", "done": bool(row["postings"]) or bool(row["cut"])},
        {"id": "cut", "done": bool(row["cut"])},
        {"id": "sent", "done": bool(row["sent"])},
    ]
    return {
        "steps": steps,
        "complete": all(step["done"] for step in steps),
        "dismissed": bool(settings_store.load_settings().get(DISMISSED_KEY)),
    }


@router.get("/api/onboarding")
async def get_onboarding():
    return await _onboarding_state()


@router.put("/api/onboarding")
async def put_onboarding(body: OnboardingPatch):
    settings_store.save_settings({DISMISSED_KEY: body.dismissed})
    return await _onboarding_state()


@router.get("/api/skill-gaps")
async def get_skill_gaps():
    rows = await db.fetch_all(_CUTS_SQL)
    return {
        "based_on": len(rows),
        "gaps": skill_gaps.aggregate(rows, _load_profile_or_none()),
    }
