"""The Cabinet — applications, contacts, interviews CRUD (Section 10)."""

import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse, Response
from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from services import db
from services import paths
from services import tracker_export

router = APIRouter()

logger = logging.getLogger("facet.tracker")

Status = Literal["Saved", "Cut", "Set", "Interviewing", "Rejected", "Offer"]
VALID_STATUSES = set(Status.__args__)

# Constraints belong on the models, not in the handlers.
#
# They were in the handlers, and each one only guarded the field somebody had
# thought about: `if updates.get("status") and ...` let `""` through, because
# an empty string is falsy — so an application could be PATCHed into a status
# no view knows how to render, and the Cabinet's filters would drop the row.
# A score of -5 or 5000 stored just as happily and drew a ring off the end of
# its track. Declared here, one refusal covers create and update, every field
# of the same shape, and any handler written later.
#
# `strip_whitespace` is deliberate: a company of " " is not a company, and
# storing the untrimmed version means two rows for the same employer.
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
OptionalName = Annotated[
    Optional[str], StringConstraints(strip_whitespace=True, max_length=200)
]
# 0–100 because it is a percentage shown as a ring. Outside that it is not a
# score that means anything, whatever produced it.
Score = Annotated[int, Field(ge=0, le=100)]


def _blank_to_none(value: str | None) -> str | None:
    """Optional text that is empty or only whitespace means 'no value'."""
    if value is None or value.strip():
        return value
    return None


def _http_link(value: str | None) -> str | None:
    """A link the Cabinet will render as an anchor must be a web address."""
    if value is None or not value.strip():
        return None
    cleaned = value.strip()
    if not cleaned.lower().startswith(("http://", "https://")):
        raise ValueError("must start with http:// or https://")
    return cleaned


def utc_timestamp(value: str | None) -> str | None:
    """Stores a time as UTC, `YYYY-MM-DDTHH:MM:SS+00:00`. A time with no offset
    is read as UTC, and a trailing Z is accepted."""
    if value is None:
        return None
    text = value.strip()
    if text[-1:] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(
            "scheduled_at must be an ISO 8601 date and time, such as 2026-08-01T10:00:00Z"
        )
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


HttpLink = Annotated[Optional[str], AfterValidator(_http_link)]
UtcTimestamp = Annotated[Optional[str], AfterValidator(utc_timestamp)]


def _changes(body: BaseModel, required: tuple[str, ...], optional: tuple[str, ...]) -> dict:
    """The fields a PATCH actually sent, cleaned for storage.

    A field that is absent is left alone; a field sent as null is cleared. A
    required column sent as null is refused, and blank optional text is stored
    as NULL rather than as an empty string.
    """
    changes = body.model_dump(exclude_unset=True)
    for field in required:
        if field in changes and changes[field] is None:
            raise HTTPException(status_code=400, detail=f"{field} can't be empty")
    for field in optional:
        if field in changes:
            changes[field] = _blank_to_none(changes[field])
    return changes


# ---------- Applications ----------


class ApplicationCreate(BaseModel):
    company: Name
    role_title: Name
    status: Status = "Saved"
    target_role: OptionalName = None
    job_description: Optional[str] = None
    job_url: HttpLink = None
    company_domain: Optional[str] = None
    notes: Optional[str] = None


class ApplicationUpdate(BaseModel):
    company: Optional[Name] = None
    role_title: Optional[Name] = None
    target_role: OptionalName = None
    job_description: Optional[str] = None
    ats_score: Optional[Score] = None
    recruiter_summary: Optional[str] = None
    status: Optional[Status] = None
    job_url: HttpLink = None
    company_domain: Optional[str] = None
    notes: Optional[str] = None

    # resume_path / docx_path / cover_letter_path are deliberately absent.
    #
    # They used to be accepted here, and `_serve_application_file` read
    # whatever they contained straight off disk — so a client could PATCH a
    # path and then GET the file, reading anything the service user could.
    # Harmless on a laptop reading your own files; an arbitrary-read
    # primitive on a host serving other people.
    #
    # Only the cutting pipeline writes these, server-side, with names it
    # generated itself. A client has no legitimate reason to set them, and
    # pydantic ignores unknown fields, so an old client sending them is
    # simply ignored rather than broken.


@router.post("/api/applications")
async def create_application(body: ApplicationCreate):
    app_id = await db.execute(
        """INSERT INTO applications
           (company, role_title, status, target_role, job_description, job_url,
            company_domain, notes)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            body.company,
            body.role_title,
            body.status,
            _blank_to_none(body.target_role),
            _blank_to_none(body.job_description),
            body.job_url,
            _blank_to_none(body.company_domain),
            _blank_to_none(body.notes),
        ),
    )
    return await db.fetch_one("SELECT * FROM applications WHERE id = ?", (app_id,))


#: Every application column plus `has_cut`, computed in the same query. It is
#: read-only: the update models do not name it, so a PATCH cannot set it.
_APPLICATION_SQL = """SELECT a.*, EXISTS(
    SELECT 1 FROM application_cuts c WHERE c.application_id = a.id) AS has_cut
  FROM applications a"""


def _as_application(row: dict) -> dict:
    return {**row, "has_cut": bool(row["has_cut"])}


@router.get("/api/applications")
async def list_applications():
    rows = await db.fetch_all(f"{_APPLICATION_SQL} ORDER BY a.created_at DESC")
    return [_as_application(row) for row in rows]


@router.get("/api/applications/{application_id}")
async def get_application(application_id: int):
    row = await db.fetch_one(f"{_APPLICATION_SQL} WHERE a.id = ?", (application_id,))
    if not row:
        raise HTTPException(status_code=404, detail="Application not found")
    return _as_application(row)


@router.patch("/api/applications/{application_id}")
async def update_application(application_id: int, body: ApplicationUpdate):
    existing = await db.fetch_one("SELECT * FROM applications WHERE id = ?", (application_id,))
    if not existing:
        raise HTTPException(status_code=404, detail="Application not found")

    updates = _changes(
        body,
        required=("company", "role_title", "status"),
        optional=("target_role", "job_description", "recruiter_summary", "job_url",
                  "company_domain", "notes"),
    )

    if updates:
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        await db.execute(
            f"UPDATE applications SET {set_clause}, updated_at = datetime('now') WHERE id = ?",
            (*updates.values(), application_id),
        )
    return await db.fetch_one("SELECT * FROM applications WHERE id = ?", (application_id,))


#: The export columns on an application row. Each names a file under exports/.
_EXPORT_COLUMNS = ("resume_path", "docx_path", "cover_letter_path")


def _basename(stored: str) -> str:
    """The filename a stored value names, whichever separator it was written with:
    old rows hold absolute paths (Windows or POSIX), new rows hold bare names."""
    return re.split(r"[\\/]", stored)[-1]


async def _still_referenced(stored: str) -> bool:
    """True when any application row names this file, in any storage form.
    Compared by basename, the conservative reading: it can only protect more."""
    name = _basename(stored)
    rows = await db.fetch_all("SELECT resume_path, docx_path, cover_letter_path FROM applications")
    return any(_basename(value) == name for row in rows for value in row.values() if value)


async def _remove_export_files(application: dict) -> None:
    """Deletes the files a removed application left behind, unless another row
    still names the same file. Runs after the row is gone, so a failed unlink
    is only logged: the application is already deleted."""
    for column in _EXPORT_COLUMNS:
        stored = application[column]
        if not stored:
            continue
        if await _still_referenced(stored):
            continue
        path = resolve_export(stored)
        if path is None:
            continue
        try:
            path.unlink()
        except OSError as exc:
            logger.warning("Could not remove export %s: %s", path.name, type(exc).__name__)


@router.delete("/api/applications/{application_id}")
async def delete_application(application_id: int):
    application = await db.fetch_one("SELECT * FROM applications WHERE id = ?", (application_id,))
    if not application:
        raise HTTPException(status_code=404, detail="Application not found")

    # One transaction: nothing is left half-deleted if any step fails. Links
    # from elsewhere into this application's contacts are cleared first, so
    # the deletes cannot trip a foreign key.
    await db.execute_atomic(
        [
            (
                "UPDATE suggested_interviews SET application_id = NULL, contact_id = NULL WHERE application_id = ?",
                (application_id,),
            ),
            (
                "UPDATE suggested_interviews SET contact_id = NULL WHERE contact_id IN (SELECT id FROM contacts WHERE application_id = ?)",
                (application_id,),
            ),
            (
                "UPDATE interviews SET contact_id = NULL WHERE contact_id IN (SELECT id FROM contacts WHERE application_id = ?)",
                (application_id,),
            ),
            ("DELETE FROM interviews WHERE application_id = ?", (application_id,)),
            ("DELETE FROM contacts WHERE application_id = ?", (application_id,)),
            ("DELETE FROM application_events WHERE application_id = ?", (application_id,)),
            ("DELETE FROM application_cuts WHERE application_id = ?", (application_id,)),
            ("DELETE FROM applications WHERE id = ?", (application_id,)),
        ]
    )
    await _remove_export_files(application)
    return {"deleted": True}


# ---------- Contacts ----------


class ContactCreate(BaseModel):
    application_id: int
    name: Name
    role_title: OptionalName = None
    email: Optional[str] = None
    phone: Optional[str] = None
    linkedin_url: HttpLink = None
    notes: Optional[str] = None


class ContactUpdate(BaseModel):
    """application_id is deliberately absent: a contact stays with the
    application it was made for, and PATCH cannot move it."""

    name: Optional[Name] = None
    role_title: OptionalName = None
    email: Optional[str] = None
    phone: Optional[str] = None
    linkedin_url: HttpLink = None
    notes: Optional[str] = None


@router.post("/api/contacts")
async def create_contact(body: ContactCreate):
    application = await db.fetch_one(
        "SELECT 1 FROM applications WHERE id = ?", (body.application_id,)
    )
    if not application:
        raise HTTPException(status_code=400, detail="No application with that id")

    contact_id = await db.execute(
        """INSERT INTO contacts
           (application_id, name, role_title, email, phone, linkedin_url, notes)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            body.application_id,
            body.name,
            _blank_to_none(body.role_title),
            _blank_to_none(body.email),
            _blank_to_none(body.phone),
            body.linkedin_url,
            _blank_to_none(body.notes),
        ),
    )
    return await db.fetch_one("SELECT * FROM contacts WHERE id = ?", (contact_id,))


@router.get("/api/contacts")
async def list_contacts(application_id: Optional[int] = None):
    if application_id is not None:
        return await db.fetch_all(
            "SELECT * FROM contacts WHERE application_id = ? ORDER BY created_at DESC",
            (application_id,),
        )
    return await db.fetch_all("SELECT * FROM contacts ORDER BY created_at DESC")


@router.patch("/api/contacts/{contact_id}")
async def update_contact(contact_id: int, body: ContactUpdate):
    existing = await db.fetch_one("SELECT 1 FROM contacts WHERE id = ?", (contact_id,))
    if not existing:
        raise HTTPException(status_code=404, detail="Contact not found")

    updates = _changes(
        body,
        required=("name",),
        optional=("role_title", "email", "phone", "linkedin_url", "notes"),
    )
    if updates:
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        await db.execute(
            f"UPDATE contacts SET {set_clause} WHERE id = ?",
            (*updates.values(), contact_id),
        )
    return await db.fetch_one("SELECT * FROM contacts WHERE id = ?", (contact_id,))


@router.delete("/api/contacts/{contact_id}")
async def delete_contact(contact_id: int):
    existing = await db.fetch_one("SELECT 1 FROM contacts WHERE id = ?", (contact_id,))
    if not existing:
        raise HTTPException(status_code=404, detail="Contact not found")

    # The references go first, in the same transaction, so no interview or
    # suggestion is left pointing at a contact that no longer exists.
    await db.execute_atomic(
        [
            ("UPDATE interviews SET contact_id = NULL WHERE contact_id = ?", (contact_id,)),
            ("UPDATE suggested_interviews SET contact_id = NULL WHERE contact_id = ?", (contact_id,)),
            ("DELETE FROM contacts WHERE id = ?", (contact_id,)),
        ]
    )
    return {"deleted": True}


# ---------- Interviews ----------


class InterviewCreate(BaseModel):
    application_id: int
    contact_id: Optional[int] = None
    round_name: OptionalName = None
    scheduled_at: UtcTimestamp = None
    notes: Optional[str] = None


class InterviewUpdate(BaseModel):
    contact_id: Optional[int] = None
    round_name: Optional[str] = None
    scheduled_at: UtcTimestamp = None
    completed: Optional[bool] = None
    outcome: Optional[str] = None
    notes: Optional[str] = None


async def require_contact_of(application_id: int, contact_id: int | None) -> None:
    """A contact may only be linked to an interview of its own application."""
    if contact_id is None:
        return
    contact = await db.fetch_one("SELECT application_id FROM contacts WHERE id = ?", (contact_id,))
    if not contact:
        raise HTTPException(status_code=400, detail="No contact with that id")
    if contact["application_id"] != application_id:
        raise HTTPException(status_code=400, detail="That contact belongs to another application")


@router.post("/api/interviews")
async def create_interview(body: InterviewCreate):
    application = await db.fetch_one(
        "SELECT 1 FROM applications WHERE id = ?", (body.application_id,)
    )
    if not application:
        raise HTTPException(status_code=400, detail="No application with that id")
    await require_contact_of(body.application_id, body.contact_id)

    interview_id = await db.execute(
        """INSERT INTO interviews
           (application_id, contact_id, round_name, scheduled_at, notes)
           VALUES (?, ?, ?, ?, ?)""",
        (
            body.application_id,
            body.contact_id,
            _blank_to_none(body.round_name),
            body.scheduled_at,
            _blank_to_none(body.notes),
        ),
    )
    return await db.fetch_one("SELECT * FROM interviews WHERE id = ?", (interview_id,))


@router.get("/api/interviews")
async def list_interviews(application_id: Optional[int] = None):
    if application_id is not None:
        return await db.fetch_all(
            "SELECT * FROM interviews WHERE application_id = ? ORDER BY scheduled_at",
            (application_id,),
        )
    return await db.fetch_all("SELECT * FROM interviews ORDER BY scheduled_at")


@router.patch("/api/interviews/{interview_id}")
async def update_interview(interview_id: int, body: InterviewUpdate):
    existing = await db.fetch_one("SELECT * FROM interviews WHERE id = ?", (interview_id,))
    if not existing:
        raise HTTPException(status_code=404, detail="Interview not found")

    updates = _changes(
        body,
        required=("completed",),
        optional=("round_name", "outcome", "notes"),
    )
    if "completed" in updates:
        updates["completed"] = int(updates["completed"])
    if updates.get("contact_id") is not None:
        await require_contact_of(existing["application_id"], updates["contact_id"])

    if updates:
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        await db.execute(
            f"UPDATE interviews SET {set_clause}, updated_at = datetime('now') WHERE id = ?",
            (*updates.values(), interview_id),
        )
    return await db.fetch_one("SELECT * FROM interviews WHERE id = ?", (interview_id,))


@router.delete("/api/interviews/{interview_id}")
async def delete_interview(interview_id: int):
    existing = await db.fetch_one("SELECT 1 FROM interviews WHERE id = ?", (interview_id,))
    if not existing:
        raise HTTPException(status_code=404, detail="Interview not found")
    await db.execute("DELETE FROM interviews WHERE id = ?", (interview_id,))
    return {"deleted": True}


_DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def resolve_export(stored: str) -> Path | None:
    """Turn a stored path into a real file inside this instance's exports.

    Everything served here must live under `paths.EXPORTS_DIR`, whatever the
    database says. Accepts both forms:

    - a bare filename, which is what the pipeline writes now, so an instance
      keeps working when its data directory moves;
    - an absolute path, which is what rows written before this change hold.

    Either way the result is resolved and checked against the exports root,
    so `..`, a symlink out, or an absolute path somewhere else all fail. That
    check is the point — not the shape of the input.

    Returns None rather than raising, so callers answer 404 and never confirm
    whether an out-of-bounds file exists.
    """
    root = paths.EXPORTS_DIR.resolve()
    candidate = Path(stored)
    resolved = (candidate if candidate.is_absolute() else root / candidate).resolve()

    if resolved != root and root not in resolved.parents:
        return None
    if not resolved.is_file():
        return None
    return resolved


#: The unique token the pipeline appends to export names, just before the
#: optional `-cover-letter` and the extension. Only the last token is matched.
_EXPORT_TOKEN_RE = re.compile(r"-[0-9a-f]{8}(?=(?:-cover-letter)?\.[A-Za-z0-9]+$)")


def _download_name(stored_name: str) -> str:
    """The name a browser should save an export under: the stored name without
    its unique token, and ASCII-only so it is safe inside a header. Legacy
    names with no token pass through unchanged."""
    without_token = _EXPORT_TOKEN_RE.sub("", stored_name, count=1)
    return "".join(
        char if (" " <= char <= "~" and char != '"') else "_" for char in without_token
    )


#: The PDF columns, which a Word export can stand in for when they are missing.
_PDF_COLUMNS = ("resume_path", "cover_letter_path")


def _missing_file_detail(column: str, has_docx: bool) -> str:
    """Why a requested export is absent. A PDF that never rendered (WeasyPrint
    missing, say) still leaves the Word file, and the user should be told that."""
    if column in _PDF_COLUMNS and has_docx:
        return "PDF isn't available for this application, but the Word file is"
    return "No Facet cut for this application yet"


async def _serve_application_file(application_id: int, column: str, media_type: str):
    application = await db.fetch_one(
        f"SELECT {column}, docx_path FROM applications WHERE id = ?", (application_id,)
    )
    if not application:
        raise HTTPException(status_code=404, detail="No Facet cut for this application yet")
    if not application[column]:
        detail = _missing_file_detail(column, has_docx=bool(application["docx_path"]))
        raise HTTPException(status_code=404, detail=detail)

    path = resolve_export(application[column])
    if path is None:
        raise HTTPException(status_code=404, detail="File missing on disk")

    return Response(
        content=path.read_bytes(),
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{_download_name(path.name)}"'},
    )


def demo() -> None:
    """Self-check:  backend/.venv/bin/python -m routers.tracker

    The export resolver is a trust boundary — every file this app hands back
    goes through it — so it gets its own checks rather than relying on the
    endpoints above being called correctly.
    """
    import tempfile

    root = Path(tempfile.mkdtemp())
    # EXPORTS_DIR is derived, so redirect the root rather than assigning the
    # derived name — assigning it would shadow __getattr__ for every user.
    original_data = paths.DATA_DIR
    paths.DATA_DIR = root
    try:
        _demo_exports(root)
    finally:
        paths.DATA_DIR = original_data
    _demo_download_names()


def _demo_exports(root: Path) -> None:
    paths.EXPORTS_DIR.mkdir(parents=True)
    (paths.EXPORTS_DIR / "stripe.pdf").write_bytes(b"%PDF fake")
    (paths.EXPORTS_DIR / "sub").mkdir()
    (paths.EXPORTS_DIR / "sub" / "nested.pdf").write_bytes(b"%PDF fake")
    secret = root / "secret.txt"
    secret.write_text("not yours", encoding="utf-8")

    # What should work: the bare filename the pipeline writes now, and the
    # absolute paths rows written before this change still hold.
    assert resolve_export("stripe.pdf") == (paths.EXPORTS_DIR / "stripe.pdf").resolve()
    assert resolve_export(str(paths.EXPORTS_DIR / "stripe.pdf")) is not None
    assert resolve_export("sub/nested.pdf") is not None, "subdirectories are inside"

    # What must not: every way out of the exports directory.
    for hostile in (
        "../secret.txt",                 # traversal
        "a/../../secret.txt",            # traversal via a fake segment
        str(secret),                     # absolute, elsewhere
        "/etc/passwd",                   # the classic
        "C:/Windows/win.ini",
        str(root),                       # the parent directory itself
        "sub/../../secret.txt",
    ):
        assert resolve_export(hostile) is None, f"escaped with {hostile!r}"

    # Missing files are None, not an exception — the caller answers 404 and
    # never reveals whether an out-of-bounds path exists.
    assert resolve_export("absent.pdf") is None
    assert resolve_export("") is None

    # The exports root itself is a directory, not a file, so it is refused
    # even though it is trivially "inside" itself.
    assert resolve_export(str(paths.EXPORTS_DIR)) is None

    # A client cannot set these columns any more; the model must ignore them
    # rather than accept them.
    update = ApplicationUpdate(**{"company": "Acme", "resume_path": "/etc/passwd"})
    assert not hasattr(update, "resume_path"), "path fields must not be settable"
    assert update.company == "Acme", "ordinary fields still work"

    print("tracker: all checks passed (export resolver holds the boundary)")


def _demo_download_names() -> None:
    assert _missing_file_detail("resume_path", has_docx=True) == (
        "PDF isn't available for this application, but the Word file is"
    )
    assert _missing_file_detail("cover_letter_path", has_docx=True).startswith("PDF isn't")
    assert _missing_file_detail("resume_path", has_docx=False) == "No Facet cut for this application yet"
    assert _missing_file_detail("docx_path", has_docx=False) == "No Facet cut for this application yet"
    assert _download_name("acme-backend-3fa9c1d2-cover-letter.pdf") == "acme-backend-cover-letter.pdf"
    assert _download_name("acme-backend-3fa9c1d2.pdf") == "acme-backend.pdf"
    assert _download_name("acme-backend-3fa9c1d2.docx") == "acme-backend.docx"
    assert _download_name("stripe.pdf") == "stripe.pdf", "legacy names pass through"
    assert _download_name("acme-3fa9c1d2-x.pdf") == "acme-3fa9c1d2-x.pdf", "only the final token goes"
    assert _download_name("café-3fa9c1d2.pdf") == "caf_.pdf", "non-ASCII is replaced"
    assert _download_name('a"b-3fa9c1d2.pdf') == "a_b.pdf", "double quotes are replaced"
    print("tracker: download names are clean and ASCII-safe")


@router.get("/api/applications/{application_id}/resume-file")
async def get_resume_file(application_id: int):
    """Serves the stored resume PDF back — used by the Apply-Assist
    extension (Task 11) to attach it to a file input via the DataTransfer
    API, and by the tailor result page's download link."""
    return await _serve_application_file(application_id, "resume_path", "application/pdf")


@router.get("/api/applications/{application_id}/docx-file")
async def get_docx_file(application_id: int):
    return await _serve_application_file(application_id, "docx_path", _DOCX_MEDIA_TYPE)


@router.get("/api/applications/{application_id}/cover-letter-file")
async def get_cover_letter_file(application_id: int):
    return await _serve_application_file(application_id, "cover_letter_path", "application/pdf")


#: The pipeline, in order. Rejected is deliberately absent: it is an outcome
#: that can arrive at any stage, not a stage of its own, and ranking it would
#: make a rejection at screening look like progress past an interview.
STAGES = ("Saved", "Cut", "Set", "Interviewing", "Offer")
_STAGE_RANK = {name: i for i, name in enumerate(STAGES)}


def _furthest_stage(statuses: list[str]) -> str | None:
    """The furthest point an application reached, from its recorded history
    plus its current status. None when nothing recognisable was seen — which
    is what a row rejected before history existed looks like, and it is
    reported as unknown rather than guessed at."""
    ranks = [_STAGE_RANK[s] for s in statuses if s in _STAGE_RANK]
    return STAGES[max(ranks)] if ranks else None


@router.get("/api/dashboard/summary")
async def dashboard_summary():
    """Precomputes the Cabinet's three-view numbers server-side in one call
    (Section 10), so the frontend never recalculates aggregates from a full
    row dump on every render.

    THE FUNNEL READS HISTORY NOW, NOT JUST THE CURRENT STATUS.

    This used to work from `applications.status` alone, which meant it could
    only *infer* that anything currently 'Offer' must once have been 'Set',
    and had to drop rejections from the maths entirely — a rejected row could
    not say which stage it was rejected from, so counting it anywhere would
    have been a guess. That excluded exactly the outcome people most want to
    understand.

    `application_events` records every status change (by trigger, so no write
    path can forget), and the furthest stage an application reached is the
    highest-ranked status across its history *and* its current value. Taking
    the maximum of both is what lets rows backfilled with a single event —
    everything created before this table existed — still count correctly:
    their current status is their furthest known stage.

    A rejection now lands in the funnel at the stage it actually reached.
    Where that is genuinely unknown, it is reported under `unknown` instead of
    being assigned somewhere convenient.
    """
    applications = await db.fetch_all("SELECT * FROM applications")
    events = await db.fetch_all(
        "SELECT application_id, status, occurred_at FROM application_events ORDER BY occurred_at, id"
    )

    history: dict[int, list[str]] = {}
    # When each application was first sent: its first event at 'Set' or beyond.
    first_sent: dict[int, str] = {}
    for event in events:
        history.setdefault(event["application_id"], []).append(event["status"])
        if _STAGE_RANK.get(event["status"], -1) >= _STAGE_RANK["Set"]:
            first_sent.setdefault(event["application_id"], event["occurred_at"])

    # Furthest stage per application, from history + where it sits today.
    furthest: dict[int, str | None] = {
        a["id"]: _furthest_stage(history.get(a["id"], []) + [a["status"]])
        for a in applications
    }
    rejected = [a for a in applications if a["status"] == "Rejected"]

    def reached(stage: str) -> list[dict]:
        floor = _STAGE_RANK[stage]
        return [
            a
            for a in applications
            if (best := furthest[a["id"]]) is not None and _STAGE_RANK[best] >= floor
        ]

    reached_set = reached("Set")
    reached_interviewing = reached("Interviewing")

    # Rejections are included in both sides now: an application that was sent
    # and then rejected did reach 'Set', and pretending otherwise flattered
    # the response rate by removing its worst outcomes from the denominator.
    response_rate = len(reached_interviewing) / len(reached_set) if reached_set else None

    # Where rejections actually happened. `unknown` is the honest bucket for
    # rows whose history predates this table and that were already rejected,
    # so nothing ever knew what stage they died at.
    rejected_from: dict[str, int] = {}
    for application in rejected:
        stage = _furthest_stage(history.get(application["id"], []))
        rejected_from[stage or "unknown"] = rejected_from.get(stage or "unknown", 0) + 1

    cut_now = [a for a in applications if a["status"] == "Cut"]

    # Silence is counted from when the application was last sent, not from its
    # last edit: editing a note must not hide an application that has gone quiet.
    # `updated_at` is the fallback for a row with no 'Set' event on record.
    followups = await db.fetch_all(
        """SELECT * FROM (
             SELECT a.*, COALESCE(
               (SELECT e.occurred_at FROM application_events e
                 WHERE e.application_id = a.id AND e.status = 'Set'
                 ORDER BY e.occurred_at DESC, e.id DESC LIMIT 1),
               a.updated_at) AS sent_at
             FROM applications a
             WHERE a.status = 'Set'
           )
           WHERE julianday('now') - julianday(sent_at) >= 5
           ORDER BY sent_at ASC"""
    )

    clarity_trend = await db.fetch_all(
        """SELECT id, company, role_title, ats_score, created_at
           FROM applications
           WHERE ats_score IS NOT NULL
           ORDER BY created_at ASC"""
    )

    return {
        "response_rate": response_rate,
        "funnel": {
            "Cut": len(reached("Cut")),
            "Set": len(reached_set),
            "Interviewing": len(reached_interviewing),
            "Offer": len(reached("Offer")),
        },
        "rejected_count": len(rejected),
        "rejected_from": rejected_from,
        "sent_dates": sorted(first_sent.values()),
        "needs_followup": followups,
        # `cut_vs_set` used to live here and has been removed rather than left
        # unused. Its `gap` was `len(cut_now) - len(reached_set)`, which
        # subtracts a *current-status* count from a *cumulative-reached* one:
        # two facets waiting against six ever sent gave -4, and the Cabinet
        # rendered "you've sent more than you've cut — nothing waiting in the
        # wings" directly above the list of the two waiting facets. The number
        # was never repairable, because the two quantities do not belong in the
        # same subtraction. `cut_not_sent_yet` below is the honest answer to the
        # only question it was trying to ask, and it is a list, so it cannot
        # disagree with itself.
        "cut_not_sent_yet": cut_now,
        "clarity_score_trend": clarity_trend,
    }


@router.get("/api/applications/{application_id}/events")
async def application_events(application_id: int):
    """The status history of one application, oldest first.

    Ordered by `occurred_at, id` rather than `occurred_at` alone: two changes
    inside the same second are ordinary (a cut that immediately marks itself
    'Cut'), `datetime('now')` has one-second resolution, and without the id
    tiebreak the pair would come back in arbitrary order.
    """
    if not await db.fetch_one("SELECT 1 FROM applications WHERE id = ?", (application_id,)):
        raise HTTPException(status_code=404, detail="Application not found")
    return await db.fetch_all(
        """SELECT id, status, occurred_at, note FROM application_events
           WHERE application_id = ? ORDER BY occurred_at, id""",
        (application_id,),
    )


@router.get("/api/interviews/{interview_id}/detail")
async def get_interview_detail(interview_id: int):
    """An interview card's full context: contact, and the exact Facet used —
    pulled from applications, never duplicated (Section 10)."""
    interview = await db.fetch_one("SELECT * FROM interviews WHERE id = ?", (interview_id,))
    if not interview:
        raise HTTPException(status_code=404, detail="Interview not found")

    application = await db.fetch_one(
        "SELECT * FROM applications WHERE id = ?", (interview["application_id"],)
    )
    contact = None
    if interview["contact_id"] is not None:
        contact = await db.fetch_one(
            "SELECT * FROM contacts WHERE id = ?", (interview["contact_id"],)
        )

    return {"interview": interview, "application": application, "contact": contact}


#: UTF-8 byte order mark, so Excel reads accented text as UTF-8.
_CSV_BOM = "\ufeff"


@router.get("/api/tracker/export")
async def export_applications(
    export_format: Literal["csv", "json"] = Query("csv", alias="format"),
):
    """The whole Cabinet as a download: CSV for a spreadsheet, JSON with
    every detail. Saved cuts, status history and files are not in it.
    Read-only. Three queries in total, however many applications there are."""
    now = datetime.now(timezone.utc)
    applications = await db.fetch_all(
        f"{_APPLICATION_SQL} ORDER BY a.created_at DESC, a.id DESC"
    )
    contacts = await db.fetch_all("SELECT * FROM contacts ORDER BY id")
    interviews = await db.fetch_all("SELECT * FROM interviews ORDER BY id")

    stamp = now.strftime("%Y-%m-%d")
    headers = {
        "Content-Disposition": f'attachment; filename="facet-applications-{stamp}.{export_format}"',
        "Cache-Control": "no-store",
    }
    if export_format == "csv":
        body = _CSV_BOM + tracker_export.to_csv(applications, contacts, interviews, now)
        return Response(
            content=body.encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers=headers,
        )
    document = tracker_export.to_document(applications, contacts, interviews, now)
    return JSONResponse(content=document, headers=headers)


if __name__ == "__main__":
    demo()
