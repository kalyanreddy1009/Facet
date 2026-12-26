"""Cabinet export: applications as CSV or JSON, built from rows already read.

Pure functions only: no database, no FastAPI. The router runs three queries
and passes the rows in. Inputs are never mutated; every value written out is
copied into a new structure.

Server file paths (resume_path, docx_path, cover_letter_path) are never
exported; each document is built from an explicit list of fields.
"""

import csv
import io
from datetime import datetime, timezone

CSV_HEADER = [
    "Company", "Role", "Status", "Clarity score", "Target role", "Job link",
    "Added", "Updated", "Next interview", "Contacts", "Notes",
]

#: A text cell starting with one of these is read as a formula by a spreadsheet.
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

APPLICATION_FIELDS = (
    "id", "company", "role_title", "status", "ats_score", "target_role", "job_url",
    "job_description", "recruiter_summary", "notes", "created_at", "updated_at",
)
CONTACT_FIELDS = ("id", "name", "role_title", "email", "phone", "linkedin_url", "notes")
INTERVIEW_FIELDS = ("id", "round_name", "scheduled_at", "outcome", "notes", "contact_id")


def _group_by_application(rows: list[dict]) -> dict[int, list[dict]]:
    """Rows bucketed by their application_id, each bucket in id order."""
    grouped: dict[int, list[dict]] = {}
    for row in sorted(rows, key=lambda row: row["id"]):
        grouped.setdefault(row["application_id"], []).append(row)
    return grouped


def _as_utc(text: str) -> datetime | None:
    """A stored timestamp as an aware UTC datetime. A naive value is read as UTC.
    None for text that is not a date: rows older than the API's date check can
    hold one, and a single bad row must not cost the whole export."""
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _next_interview(interviews: list[dict], now: datetime) -> str | None:
    """The earliest scheduled, not completed interview at or after now, or None."""
    upcoming = [
        (when, row["scheduled_at"])
        for row in interviews
        if row["scheduled_at"]
        and not row["completed"]
        and (when := _as_utc(row["scheduled_at"])) is not None
        and when >= now
    ]
    return min(upcoming)[1] if upcoming else None


def _guard(value: object) -> object:
    """Stops spreadsheet formula injection: a text cell gets a leading quote."""
    if isinstance(value, str) and value.startswith(FORMULA_PREFIXES):
        return "'" + value
    return value


def _csv_cells(
    app: dict, contacts: list[dict], interviews: list[dict], now: datetime
) -> list[object]:
    """One application as the CSV row, in CSV_HEADER order."""
    names = "; ".join(contact["name"] for contact in contacts)
    cells: list[object] = [
        app["company"],
        app["role_title"],
        app["status"],
        app["ats_score"],
        app["target_role"],
        app["job_url"],
        app["created_at"],
        app["updated_at"],
        _next_interview(interviews, now),
        names,
        app["notes"],
    ]
    return [_guard(cell) if cell is not None else "" for cell in cells]


def to_csv(
    applications: list[dict],
    contacts: list[dict],
    interviews: list[dict],
    now: datetime,
) -> str:
    """The applications as CSV text, header first, CRLF line ends, no BOM."""
    contacts_by_app = _group_by_application(contacts)
    interviews_by_app = _group_by_application(interviews)
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(CSV_HEADER)
    for app in applications:
        writer.writerow(_csv_cells(
            app,
            contacts_by_app.get(app["id"], []),
            interviews_by_app.get(app["id"], []),
            now,
        ))
    return buffer.getvalue()


def _pick(row: dict, fields: tuple[str, ...]) -> dict:
    return {field: row[field] for field in fields}


def _contact_document(contact: dict) -> dict:
    return _pick(contact, CONTACT_FIELDS)


def _interview_document(interview: dict) -> dict:
    return {**_pick(interview, INTERVIEW_FIELDS), "completed": bool(interview["completed"])}


def _application_document(
    app: dict, contacts: list[dict], interviews: list[dict]
) -> dict:
    return {
        **_pick(app, APPLICATION_FIELDS),
        "contacts": [_contact_document(contact) for contact in contacts],
        "interviews": [_interview_document(interview) for interview in interviews],
    }


def to_document(
    applications: list[dict],
    contacts: list[dict],
    interviews: list[dict],
    now: datetime,
) -> dict:
    """The applications as the JSON export document."""
    contacts_by_app = _group_by_application(contacts)
    interviews_by_app = _group_by_application(interviews)
    return {
        "exported_at": now.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "applications": [
            _application_document(
                app,
                contacts_by_app.get(app["id"], []),
                interviews_by_app.get(app["id"], []),
            )
            for app in applications
        ],
    }
