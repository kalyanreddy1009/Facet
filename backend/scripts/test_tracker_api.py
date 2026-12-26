"""The tracker and calendar API, driven the way the Cabinet editor will drive it.

    backend/.venv/Scripts/python.exe scripts/test_tracker_api.py

Every numbered rule in the tracker/calendar contract has at least one check,
and the failure paths have checks too: a refused edit must leave the row
exactly as it was, and a failed transaction must leave nothing behind.

The app under test is a small FastAPI app holding only the tracker and
calendar routers, so the checks reach the real handlers without an identity
layer in the way. The database, exports and calendar config all live in a
scratch directory, redirected before anything reads them.
"""

import asyncio
import csv
import io
import json
import logging
import os
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Redirect the roots BEFORE importing anything that reads them.
_TMP = Path(tempfile.mkdtemp(prefix="facet-tracker-api-"))
os.environ["FACET_DATA_DIR"] = str(_TMP / "data")
os.environ["FACET_WORKSPACE_DIR"] = str(_TMP / "workspace")
os.environ["FACET_QUEUE_DB"] = str(_TMP / "data" / "queue.db")

from fastapi import FastAPI, HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import services.db as db  # noqa: E402
from routers import calendar as calendar_router  # noqa: E402
from routers import tracker  # noqa: E402
from services import calendar_sync, paths, tracker_export  # noqa: E402

for scratch_path in (paths.DB_PATH, paths.EXPORTS_DIR, paths.CALENDAR_CONFIG_PATH):
    assert str(_TMP.resolve()) in str(scratch_path.resolve()), (
        f"{scratch_path} is not inside the scratch directory"
    )

app = FastAPI()
app.include_router(tracker.router)
app.include_router(calendar_router.router)
client = TestClient(app)

checks = 0


def check(condition: bool, label: str) -> None:
    global checks
    assert condition, label
    checks += 1


def rows(query: str, params: tuple = ()) -> list[dict]:
    return asyncio.run(db.fetch_all(query, params))


def one(query: str, params: tuple = ()) -> dict | None:
    found = rows(query, params)
    return found[0] if found else None


def run(query: str, params: tuple = ()) -> int:
    return asyncio.run(db.execute(query, params))


def new_app(company: str, role: str = "Engineer", **extra) -> int:
    response = client.post(
        "/api/applications", json={"company": company, "role_title": role, **extra}
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


def new_contact(application_id: int, name: str = "Alex Recruiter", **extra) -> int:
    response = client.post(
        "/api/contacts", json={"application_id": application_id, "name": name, **extra}
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


def new_interview(application_id: int, **extra) -> int:
    response = client.post("/api/interviews", json={"application_id": application_id, **extra})
    assert response.status_code == 200, response.text
    return response.json()["id"]


def insert_suggestion(uid: str, application_id, contact_id, scheduled_at: str) -> int:
    return run(
        """INSERT INTO suggested_interviews
           (uid, application_id, contact_id, confidence, event_title, scheduled_at)
           VALUES (?, ?, ?, 'high', 'Phone screen', ?)""",
        (uid, application_id, contact_id, scheduled_at),
    )


def detail_of(response) -> str:
    return response.json().get("detail", "")


# ---------------------------------------------------------------- the database

def check_execute_atomic() -> None:
    ids = asyncio.run(
        db.execute_atomic(
            [
                ("INSERT INTO applications (company, role_title) VALUES (?, ?)", ("Atomic Co", "Engineer")),
                ("INSERT INTO applications (company, role_title) VALUES (?, ?)", ("Atomic Two", "Engineer")),
            ]
        )
    )
    check(len(ids) == 2 and all(isinstance(i, int) for i in ids), "execute_atomic returns each lastrowid")
    check(one("SELECT id FROM applications WHERE id = ?", (ids[0],)) is not None, "first row committed")

    failed = False
    try:
        asyncio.run(
            db.execute_atomic(
                [
                    ("INSERT INTO applications (company, role_title) VALUES (?, ?)", ("Rolled Back Co", "Engineer")),
                    # interviews.application_id is NOT NULL, so this statement fails.
                    ("INSERT INTO interviews (application_id) VALUES (?)", (None,)),
                ]
            )
        )
    except sqlite3.IntegrityError:
        failed = True
    check(failed, "a failing statement re-raises")
    check(one("SELECT 1 FROM applications WHERE company = 'Rolled Back Co'") is None,
          "a failed transaction rolls back its earlier statements")
    print("  db:         execute_atomic commits once, rolls back and re-raises")


# ---------------------------------------------------------------- applications

def check_create_accepts_status_and_notes() -> None:
    response = client.post(
        "/api/applications",
        json={"company": "Status Co", "role_title": "Engineer", "status": "Interviewing", "notes": "  "},
    )
    check(response.status_code == 200, f"create with status: {response.text}")
    body = response.json()
    check(body["status"] == "Interviewing", "create takes the given status")
    check(body["notes"] is None, "blank notes on create are stored as NULL")

    response = client.post(
        "/api/applications",
        json={"company": "Default Co", "role_title": "Engineer", "notes": "Met at a meetup"},
    )
    check(response.json()["status"] == "Saved", "status defaults to Saved")
    check(response.json()["notes"] == "Met at a meetup", "notes are stored on create")

    response = client.post(
        "/api/applications", json={"company": "Bad Co", "role_title": "Engineer", "status": "Nonsense"}
    )
    check(response.status_code == 422, "an unknown status on create is refused")

    events = rows(
        "SELECT status FROM application_events WHERE application_id = ? ORDER BY id",
        (body["id"],),
    )
    check([e["status"] for e in events] == ["Interviewing"], "the create status is recorded in history")
    print("  create:     status and notes accepted on POST /api/applications")


def check_patch_clears_and_refuses_required_nulls() -> None:
    app_id = new_app(
        "Clear Co", target_role="Lead", notes="to clear", job_url="https://clear.example/job", ats_score=50
    )

    response = client.patch(f"/api/applications/{app_id}", json={"notes": None})
    check(response.status_code == 200 and response.json()["notes"] is None, "null clears an optional field")

    response = client.patch(f"/api/applications/{app_id}", json={"target_role": "   "})
    check(response.json()["target_role"] is None, "whitespace-only optional text is stored as NULL")

    response = client.patch(f"/api/applications/{app_id}", json={"job_url": ""})
    check(response.json()["job_url"] is None, "empty job_url is stored as NULL")

    response = client.patch(f"/api/applications/{app_id}", json={"ats_score": None})
    check(response.json()["ats_score"] is None, "null clears the score")

    for field in ("company", "role_title", "status"):
        before = one("SELECT * FROM applications WHERE id = ?", (app_id,))
        response = client.patch(f"/api/applications/{app_id}", json={field: None})
        check(response.status_code == 400, f"null {field} is refused with 400")
        check(detail_of(response) == f"{field} can't be empty", f"null {field} names the field")
        after = one("SELECT * FROM applications WHERE id = ?", (app_id,))
        check(before == after, f"a refused null {field} leaves the row unchanged")

    response = client.patch(f"/api/applications/{app_id}", json={"company": "   "})
    check(response.status_code == 422, "a whitespace-only company is still refused")

    run("UPDATE applications SET updated_at = '2000-01-01 00:00:00' WHERE id = ?", (app_id,))
    client.patch(f"/api/applications/{app_id}", json={"notes": "fresh"})
    stamp = one("SELECT updated_at FROM applications WHERE id = ?", (app_id,))["updated_at"]
    check(stamp != "2000-01-01 00:00:00", "a successful PATCH still changes updated_at")

    missing = client.patch("/api/applications/999999", json={"notes": "x"})
    check(missing.status_code == 404, "PATCH on a missing application is 404")
    print("  patch:      nulls clear optional fields, required nulls are refused with 400")


def check_job_url_must_be_http() -> None:
    for bad in ("ftp://jobs.example/1", "javascript:alert(1)", "jobs.example/1"):
        response = client.post(
            "/api/applications", json={"company": "Link Co", "role_title": "Engineer", "job_url": bad}
        )
        check(response.status_code == 422, f"create refuses job_url {bad!r}")

    response = client.post(
        "/api/applications",
        json={"company": "Link Co", "role_title": "Engineer", "job_url": "HTTPS://Jobs.example/1"},
    )
    check(response.status_code == 200, "an upper-case HTTPS job_url is accepted")

    app_id = response.json()["id"]
    response = client.patch(f"/api/applications/{app_id}", json={"job_url": "http:/broken"})
    check(response.status_code == 422, "PATCH refuses a malformed job_url")
    check(one("SELECT job_url FROM applications WHERE id = ?", (app_id,))["job_url"]
          == "HTTPS://Jobs.example/1", "a refused job_url leaves the stored one")

    response = client.patch(f"/api/applications/{app_id}", json={"job_url": "   "})
    check(response.json()["job_url"] is None, "a blank job_url clears to NULL")
    print("  links:      job_url must be http(s), enforced on create and PATCH")


# ---------------------------------------------------------------- contacts

def check_contacts_edit_and_delete() -> None:
    app_id = new_app("Contact Co")
    other_id = new_app("Other Contact Co")
    contact_id = new_contact(
        app_id, email="alex@contact.example", linkedin_url="https://linkedin.example/in/alex"
    )

    response = client.patch(
        f"/api/contacts/{contact_id}",
        json={"role_title": "Recruiter", "email": None, "phone": "555 0100", "application_id": other_id},
    )
    check(response.status_code == 200, f"PATCH contact: {response.text}")
    body = response.json()
    check(body["role_title"] == "Recruiter", "PATCH updates a contact field")
    check(body["email"] is None, "null clears a contact field")
    check(body["phone"] == "555 0100", "PATCH stores a new contact field")
    check(body["application_id"] == app_id, "application_id cannot be changed by PATCH")

    response = client.patch(f"/api/contacts/{contact_id}", json={"name": None})
    check(response.status_code == 400 and detail_of(response) == "name can't be empty",
          "a null name is refused with 400")
    response = client.patch(f"/api/contacts/{contact_id}", json={"name": ""})
    check(response.status_code == 422, "an empty name is refused")

    response = client.patch(f"/api/contacts/{contact_id}", json={"linkedin_url": "ftp://x.example"})
    check(response.status_code == 422, "PATCH refuses a non-http linkedin_url")
    response = client.post(
        "/api/contacts",
        json={"application_id": app_id, "name": "Bad Link", "linkedin_url": "ftp://x.example"},
    )
    check(response.status_code == 422, "create refuses a non-http linkedin_url")

    response = client.patch("/api/contacts/999999", json={"notes": "x"})
    check(response.status_code == 404, "PATCH on a missing contact is 404")
    print("  contacts:   PATCH edits and clears, name required, application_id fixed")


def check_contact_delete_unlinks_references() -> None:
    app_id = new_app("Unlink Co")
    contact_id = new_contact(app_id)
    interview_id = new_interview(app_id, contact_id=contact_id, round_name="Screen")
    suggestion_id = insert_suggestion("tracker-test-contact-del@facet-test", app_id, contact_id, "2026-09-01T10:00:00+00:00")

    response = client.delete(f"/api/contacts/{contact_id}")
    check(response.status_code == 200 and response.json() == {"deleted": True}, "DELETE contact returns deleted")
    check(one("SELECT 1 FROM contacts WHERE id = ?", (contact_id,)) is None, "the contact row is gone")
    interview = one("SELECT * FROM interviews WHERE id = ?", (interview_id,))
    check(interview is not None and interview["contact_id"] is None,
          "the interview survives with its contact cleared")
    suggestion = one("SELECT * FROM suggested_interviews WHERE id = ?", (suggestion_id,))
    check(suggestion["contact_id"] is None, "the suggestion's contact is cleared")

    check(client.delete(f"/api/contacts/{contact_id}").status_code == 404, "a second DELETE is 404")
    print("  contacts:   DELETE clears interview and suggestion references first")


def check_interview_delete() -> None:
    app_id = new_app("Interview Delete Co")
    interview_id = new_interview(app_id, round_name="Onsite")
    response = client.delete(f"/api/interviews/{interview_id}")
    check(response.status_code == 200 and response.json() == {"deleted": True}, "DELETE interview returns deleted")
    check(one("SELECT 1 FROM interviews WHERE id = ?", (interview_id,)) is None, "the interview row is gone")
    check(client.delete(f"/api/interviews/{interview_id}").status_code == 404, "a second DELETE is 404")
    print("  interviews: DELETE removes the row, 404 when missing")


# ---------------------------------------------------------------- interviews

def check_interview_contact_belongs_to_application() -> None:
    app_a = new_app("Contact Owner A")
    app_b = new_app("Contact Owner B")
    contact_a = new_contact(app_a)
    contact_b = new_contact(app_b)

    response = client.post(
        "/api/interviews", json={"application_id": app_a, "contact_id": contact_b}
    )
    check(response.status_code == 400 and detail_of(response) == "That contact belongs to another application",
          "create refuses a contact from another application")

    response = client.post(
        "/api/interviews", json={"application_id": app_a, "contact_id": 999999}
    )
    check(response.status_code == 400 and detail_of(response) == "No contact with that id",
          "create refuses an unknown contact")

    interview_id = new_interview(app_a, contact_id=contact_a)
    response = client.patch(f"/api/interviews/{interview_id}", json={"contact_id": contact_b})
    check(response.status_code == 400 and detail_of(response) == "That contact belongs to another application",
          "PATCH refuses a contact from another application")
    check(one("SELECT contact_id FROM interviews WHERE id = ?", (interview_id,))["contact_id"] == contact_a,
          "a refused contact change leaves the link alone")

    response = client.patch(f"/api/interviews/{interview_id}", json={"contact_id": None})
    check(response.status_code == 200 and response.json()["contact_id"] is None, "null clears the contact")
    print("  interviews: a contact must belong to the interview's application")


def check_interview_scheduled_at_is_utc() -> None:
    app_id = new_app("Time Co")
    cases = {
        "2026-08-01T10:00:00Z": "2026-08-01T10:00:00+00:00",
        "2026-08-01T12:00:00+02:00": "2026-08-01T10:00:00+00:00",
        "2026-08-01T10:00:00": "2026-08-01T10:00:00+00:00",
    }
    for given, stored in cases.items():
        response = client.post(
            "/api/interviews", json={"application_id": app_id, "scheduled_at": given}
        )
        check(response.status_code == 200, f"create accepts {given!r}: {response.text}")
        check(response.json()["scheduled_at"] == stored, f"{given!r} is stored as {stored!r}")

    interview_id = new_interview(app_id, scheduled_at="2026-08-01T10:00:00Z")
    response = client.patch(
        f"/api/interviews/{interview_id}", json={"scheduled_at": "2026-08-01T09:30:00"}
    )
    check(response.json()["scheduled_at"] == "2026-08-01T09:30:00+00:00", "PATCH normalises too")

    response = client.patch(f"/api/interviews/{interview_id}", json={"scheduled_at": "next tuesday"})
    check(response.status_code == 422, "a time that does not parse is refused")
    check(one("SELECT scheduled_at FROM interviews WHERE id = ?", (interview_id,))["scheduled_at"]
          == "2026-08-01T09:30:00+00:00", "a refused time leaves the stored one")

    response = client.patch(f"/api/interviews/{interview_id}", json={"scheduled_at": None})
    check(response.json()["scheduled_at"] is None, "null clears scheduled_at")
    print("  interviews: scheduled_at parses ISO 8601, stores UTC, refuses junk")


def check_interview_completed_and_text_clears() -> None:
    app_id = new_app("Complete Co")
    interview_id = new_interview(app_id, round_name="Screen", outcome="Waiting", notes="n")

    response = client.patch(f"/api/interviews/{interview_id}", json={"completed": True})
    check(response.json()["completed"] == 1, "completed can be set")

    response = client.patch(f"/api/interviews/{interview_id}", json={"completed": None})
    check(response.status_code == 400 and detail_of(response) == "completed can't be empty",
          "a null completed is refused with 400")

    response = client.patch(
        f"/api/interviews/{interview_id}", json={"outcome": None, "round_name": "  ", "notes": ""}
    )
    body = response.json()
    check(body["outcome"] is None and body["round_name"] is None and body["notes"] is None,
          "null and blank optional text clear to NULL")
    print("  interviews: completed refuses null, optional text clears")


# ---------------------------------------------------------------- deleting applications

def check_delete_application_removes_dependents() -> None:
    app_id = new_app("Doomed Co")
    contact_id = new_contact(app_id)
    new_interview(app_id, contact_id=contact_id)
    suggestion_id = insert_suggestion(
        "tracker-test-app-del@facet-test", app_id, contact_id, "2026-09-02T10:00:00+00:00"
    )
    check(one("SELECT 1 FROM application_events WHERE application_id = ?", (app_id,)) is not None,
          "the application has history before it is deleted")

    response = client.delete(f"/api/applications/{app_id}")
    check(response.status_code == 200 and response.json() == {"deleted": True}, f"DELETE application: {response.text}")
    for table in ("applications", "contacts", "interviews", "application_events"):
        column = "id" if table == "applications" else "application_id"
        check(one(f"SELECT 1 FROM {table} WHERE {column} = ?", (app_id,)) is None,
              f"{table} rows for the application are gone")
    suggestion = one("SELECT * FROM suggested_interviews WHERE id = ?", (suggestion_id,))
    check(suggestion is not None, "the suggestion itself is kept")
    check(suggestion["application_id"] is None and suggestion["contact_id"] is None,
          "the suggestion is unlinked from the deleted application and contact")

    check(client.get(f"/api/applications/{app_id}").status_code == 404, "the deleted application is 404")
    check(client.delete(f"/api/applications/{app_id}").status_code == 404, "a second DELETE is 404")
    print("  applications: DELETE removes dependents and unlinks suggestions")


def check_delete_application_removes_export_files() -> None:
    exports = paths.EXPORTS_DIR
    exports.mkdir(parents=True, exist_ok=True)
    (exports / "acme-1a2b3c4d.pdf").write_bytes(b"%PDF")
    (exports / "acme-1a2b3c4d.docx").write_bytes(b"docx")
    (exports / "acme-cover-5e6f7a8b.pdf").write_bytes(b"%PDF")

    app_id = new_app("Export Co")
    run(
        "UPDATE applications SET resume_path = ?, docx_path = ?, cover_letter_path = ? WHERE id = ?",
        ("acme-1a2b3c4d.pdf", "acme-1a2b3c4d.docx", "acme-cover-5e6f7a8b.pdf", app_id),
    )
    client.delete(f"/api/applications/{app_id}")
    for name in ("acme-1a2b3c4d.pdf", "acme-1a2b3c4d.docx", "acme-cover-5e6f7a8b.pdf"):
        check(not (exports / name).exists(), f"{name} is removed with its application")

    shared = exports / "shared-11111111.pdf"
    shared.write_bytes(b"%PDF")
    first = new_app("Shared One")
    second = new_app("Shared Two")
    run("UPDATE applications SET resume_path = ? WHERE id IN (?, ?)", ("shared-11111111.pdf", first, second))
    client.delete(f"/api/applications/{first}")
    check(shared.exists(), "a file another application still references is kept")
    client.delete(f"/api/applications/{second}")
    check(not shared.exists(), "the file goes once no application references it")

    outside = _TMP / "outside-keep.pdf"
    outside.write_bytes(b"%PDF")
    app_id = new_app("Outside Co")
    run("UPDATE applications SET resume_path = ? WHERE id = ?", (str(outside), app_id))
    client.delete(f"/api/applications/{app_id}")
    check(outside.exists(), "a path outside the exports directory is never removed")

    stuck = exports / "stuck-22222222.pdf"
    stuck.write_bytes(b"%PDF")
    app_id = new_app("Stuck Co")
    run("UPDATE applications SET resume_path = ? WHERE id = ?", ("stuck-22222222.pdf", app_id))
    with mock.patch.object(Path, "unlink", side_effect=PermissionError("locked")), \
            mock.patch.object(tracker, "logger") as logger:
        response = client.delete(f"/api/applications/{app_id}")
    check(response.status_code == 200 and response.json() == {"deleted": True},
          "a failed unlink does not fail the request")
    check(logger.warning.called, "a failed unlink is logged as a warning")
    print("  exports:    files go with their application, only inside the exports root")


# ---------------------------------------------------------------- dashboard

def check_followup_uses_last_set_event() -> None:
    silent = new_app("Silent Co")
    client.patch(f"/api/applications/{silent}", json={"status": "Set"})
    run(
        "UPDATE application_events SET occurred_at = datetime('now', '-10 days') WHERE application_id = ?",
        (silent,),
    )

    older = new_app("Older Co")
    client.patch(f"/api/applications/{older}", json={"status": "Set"})
    run(
        "UPDATE application_events SET occurred_at = datetime('now', '-20 days') WHERE application_id = ?",
        (older,),
    )

    recent = new_app("Recent Co")
    client.patch(f"/api/applications/{recent}", json={"status": "Set"})
    run(
        "UPDATE application_events SET occurred_at = datetime('now', '-1 hours') WHERE application_id = ?",
        (recent,),
    )
    run("UPDATE applications SET updated_at = datetime('now', '-10 days') WHERE id = ?", (recent,))

    # Set first: the status change writes an event, and this row needs none.
    no_events = new_app("No Events Co")
    client.patch(f"/api/applications/{no_events}", json={"status": "Set"})
    run("DELETE FROM application_events WHERE application_id = ?", (no_events,))
    run("UPDATE applications SET updated_at = datetime('now', '-7 days') WHERE id = ?", (no_events,))

    def followups() -> list[dict]:
        response = client.get("/api/dashboard/summary")
        assert response.status_code == 200, response.text
        ids = {silent, older, recent, no_events}
        return [row for row in response.json()["needs_followup"] if row["id"] in ids]

    listed = followups()
    check([row["id"] for row in listed] == [older, silent, no_events],
          f"needs_followup lists silent applications, oldest sent first: {[r['id'] for r in listed]}")
    check(all("sent_at" in row for row in listed), "each follow-up row carries sent_at")
    check(listed[0]["sent_at"] < listed[1]["sent_at"], "sent_at is in ascending order")
    check(listed[2]["sent_at"] == one("SELECT updated_at FROM applications WHERE id = ?", (no_events,))["updated_at"],
          "with no Set event, sent_at falls back to updated_at")

    client.patch(f"/api/applications/{silent}", json={"notes": "edited just now"})
    check(silent in [row["id"] for row in followups()],
          "editing a note does not hide a silent application")
    print("  dashboard:  follow-up silence counts from the Set event, not updated_at")


# ---------------------------------------------------------------- calendar

def saved_feed() -> str | None:
    path = paths.CALENDAR_CONFIG_PATH
    return json.loads(path.read_text(encoding="utf-8"))["ics_url"] if path.exists() else None


def check_calendar_config_validation() -> None:
    response = client.post(
        "/api/calendar/config", json={"ics_url": "  webcal://calendar.example/priv/abc.ics  "}
    )
    check(response.status_code == 200, f"a webcal address is accepted: {response.text}")
    check(saved_feed() == "https://calendar.example/priv/abc.ics",
          "webcal:// is stored as https:// and the address is trimmed")
    check("abc.ics" not in response.text, "the response never carries the secret path")

    client.post("/api/calendar/config", json={"ics_url": "http://plain.example/x.ics"})
    check(saved_feed() == "http://plain.example/x.ics", "an http address is accepted")

    for bad in ("file:///etc/hosts", "ftp://x.example/a.ics", "https://", "webcal://", "", "   "):
        response = client.post("/api/calendar/config", json={"ics_url": bad})
        check(response.status_code == 400, f"{bad!r} is refused with 400")
        check(detail_of(response) == "Paste the calendar's secret address, starting with https://",
              f"{bad!r} gets the paste hint")
    check(saved_feed() == "http://plain.example/x.ics", "refused addresses leave the saved one alone")
    print("  calendar:   config accepts https/http/webcal with a host, refuses the rest")


def check_calendar_config_delete() -> None:
    client.post("/api/calendar/config", json={"ics_url": "https://calendar.example/priv/abc.ics"})
    response = client.delete("/api/calendar/config")
    check(response.status_code == 200 and response.json() == {"configured": False}, "DELETE returns configured false")
    check(not paths.CALENDAR_CONFIG_PATH.exists(), "the config file is removed")
    response = client.delete("/api/calendar/config")
    check(response.status_code == 200 and response.json() == {"configured": False},
          "DELETE is fine when nothing is configured")
    check(client.get("/api/calendar/config").json() == {"configured": False}, "GET agrees")
    print("  calendar:   DELETE removes only the config and is safe when absent")


def check_calendar_sync_failure_hides_the_secret() -> None:
    secret_url = "http://127.0.0.1:9/secret-token-xyz.ics"
    calendar_sync.save_calendar_config(secret_url)

    captured: list[logging.LogRecord] = []

    class Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            captured.append(record)

    handler = Capture()
    logger = logging.getLogger("facet.calendar_sync")
    logger.addHandler(handler)
    try:
        expected = {"error": "Calendar sync failed", "hint": "Check that the address is still valid, then try again."}
        response = client.post("/api/calendar/sync")
        check(response.json() == expected, f"a failed sync answers the fixed error: {response.text}")
        check("secret-token" not in response.text and "127.0.0.1" not in response.text,
              "the failed sync response carries no part of the URL")
        check(calendar_sync.run_calendar_sync() == expected, "the service answers the same fixed error")
    finally:
        logger.removeHandler(handler)

    check(captured, "the failure is logged")
    check(all("secret-token" not in record.getMessage() for record in captured),
          "the log never carries the URL")
    check(all(record.exc_info is None for record in captured),
          "the log carries the exception type, not a traceback with its message")

    with mock.patch.object(calendar_router, "run_calendar_sync", side_effect=RuntimeError("boom secret-token-xyz")):
        response = client.post("/api/calendar/sync")
    check(response.json() == expected and "secret-token" not in response.text,
          "an unexpected sync exception is also answered with the fixed error")
    paths.CALENDAR_CONFIG_PATH.unlink(missing_ok=True)
    print("  calendar:   a failed sync never echoes the secret address")


# ---------------------------------------------------------------- confirming suggestions

def check_confirm_suggestion() -> None:
    app_a = new_app("Confirm A")
    app_b = new_app("Confirm B")
    contact_a = new_contact(app_a)
    contact_b = new_contact(app_b)
    when = "2026-09-01T10:00:00+00:00"

    first = insert_suggestion("tracker-test-confirm-1@facet-test", app_a, contact_a, when)
    response = client.post(f"/api/calendar/suggestions/{first}/confirm", json={"application_id": app_b})
    check(response.status_code == 200, f"confirm to another application: {response.text}")
    check(response.json()["application_id"] == app_b, "the interview goes to the chosen application")
    check(response.json()["contact_id"] is None,
          "a contact from the suggestion is not carried to a different application")
    check(one("SELECT dismissed FROM suggested_interviews WHERE id = ?", (first,))["dismissed"] == 1,
          "the suggestion is dismissed in the same step")

    response = client.post(f"/api/calendar/suggestions/{first}/confirm", json={})
    check(response.status_code == 409 and detail_of(response) == "This suggestion was already handled",
          "confirming a handled suggestion is 409")
    check(len(rows("SELECT id FROM interviews WHERE application_id = ?", (app_b,))) == 1,
          "a 409 writes no second interview to the chosen application")
    check(rows("SELECT id FROM interviews WHERE application_id = ?", (app_a,)) == [],
          "a 409 writes no interview to the suggestion's own application either")
    response = client.post(f"/api/calendar/suggestions/{first}/dismiss")
    check(response.status_code == 200, "dismissing still works")

    second = insert_suggestion("tracker-test-confirm-2@facet-test", app_a, contact_a, when)
    response = client.post(f"/api/calendar/suggestions/{second}/confirm", json={"round_name": "   "})
    check(response.status_code == 200, f"confirm with blank round: {response.text}")
    check(response.json()["round_name"] == "Interview", "a blank round name becomes Interview")
    check(response.json()["contact_id"] == contact_a, "the suggestion's contact is kept for the same application")

    third = insert_suggestion("tracker-test-confirm-3@facet-test", app_a, contact_a, when)
    response = client.post(f"/api/calendar/suggestions/{third}/confirm", json={"application_id": 999999})
    check(response.status_code == 400 and detail_of(response) == "No application with that id",
          "an unknown application is refused")
    check(one("SELECT dismissed FROM suggested_interviews WHERE id = ?", (third,))["dismissed"] == 0,
          "a refused confirm leaves the suggestion pending")

    response = client.post(f"/api/calendar/suggestions/{third}/confirm", json={"contact_id": contact_b})
    check(response.status_code == 400 and detail_of(response) == "That contact belongs to another application",
          "a contact from another application is refused on confirm")

    unmatched = insert_suggestion("tracker-test-confirm-4@facet-test", None, None, when)
    response = client.post(f"/api/calendar/suggestions/{unmatched}/confirm", json={})
    check(response.status_code == 400, "an unmatched suggestion needs an application")

    response = client.post("/api/calendar/suggestions/999999/confirm", json={})
    check(response.status_code == 404, "a missing suggestion is 404")
    print("  suggestions: confirm validates, never reuses a foreign contact, dismisses atomically")


def check_sent_dates_come_from_history() -> None:
    before = len(client.get("/api/dashboard/summary").json()["sent_dates"])

    def make(status: str) -> int:
        body = {"company": "Sent Co", "role_title": "Engineer", "status": status}
        return client.post("/api/applications", json=body).json()["id"]

    make("Saved")
    make("Cut")
    sent = make("Set")
    make("Interviewing")
    client.patch(f"/api/applications/{sent}", json={"status": "Rejected"})
    dates = client.get("/api/dashboard/summary").json()["sent_dates"]
    check(len(dates) == before + 2, "only applications that reached Set count as sent, once each")
    check(dates == sorted(dates), "sent dates are oldest first")
    print("  sent dates: read from status history, a later rejection still counts")


def check_offset_times_are_stored_as_utc() -> None:
    app_id = new_app("Offset Co")
    sid = insert_suggestion("tracker-test-offset-confirm@facet-test", None, None, "2026-09-01T15:30:00+05:30")
    response = client.post(f"/api/calendar/suggestions/{sid}/confirm", json={"application_id": app_id})
    check(response.status_code == 200, f"confirm a +05:30 suggestion: {response.text}")
    check(response.json()["scheduled_at"] == "2026-09-01T10:00:00+00:00",
          "a suggestion's offset time is stored as UTC, as interview create does")

    # Sync normalises too: a feed event in Asia/Kolkata (+05:30) is stored as UTC.
    ics = _TMP / "offset.ics"
    # Bytes, not write_text: text mode on Windows turns CRLF into CRCRLF, which
    # the iCalendar parser reads as broken lines and silently drops the event.
    ics.write_bytes(
        (
            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//facet test//EN\r\n"
            "BEGIN:VEVENT\r\nUID:tracker-test-offset-sync@facet-test\r\n"
            "DTSTART;TZID=Asia/Kolkata:20270301T153000\r\n"
            "SUMMARY:Phone interview\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
        ).encode("utf-8")
    )
    calendar_sync.save_calendar_config(f"file:///{ics.as_posix()}")
    calendar_sync.run_calendar_sync()
    stored = one(
        "SELECT scheduled_at FROM suggested_interviews WHERE uid = ?",
        ("tracker-test-offset-sync@facet-test",),
    )
    check(stored is not None and stored["scheduled_at"] == "2027-03-01T10:00:00+00:00",
          f"sync stores a feed time as UTC: {stored}")
    paths.CALENDAR_CONFIG_PATH.unlink(missing_ok=True)
    print("  offsets:    +05:30 times are stored as UTC on confirm and on sync")


def check_masked_url_drops_credentials() -> None:
    secret = "https://user:hunter2@calendar.example:8443/priv/abc.ics"
    response = client.post("/api/calendar/config", json={"ics_url": secret})
    check(response.status_code == 200, f"a URL with userinfo is accepted: {response.text}")
    shown = client.get("/api/calendar/config").json()
    check(shown == {"configured": True, "masked_url": "https://calendar.example:8443/••••••••"},
          f"only scheme, host and port are shown: {shown}")
    check("hunter2" not in response.text and "user:" not in response.text,
          "the password never reaches a response")
    client.delete("/api/calendar/config")
    print("  calendar:   the masked address drops userinfo, keeps host and port")


async def _confirm_once(suggestion_id: int):
    try:
        return await calendar_router.confirm_suggestion(suggestion_id, calendar_router.ConfirmBody())
    except HTTPException as exc:
        return exc


def check_double_confirm_writes_one_interview() -> None:
    app_id = new_app("Race Co")
    sid = insert_suggestion("tracker-test-race@facet-test", app_id, None, "2026-09-03T10:00:00+00:00")

    async def both():
        db._lock = asyncio.Lock()  # a fresh lock, bound to this event loop
        return await asyncio.gather(_confirm_once(sid), _confirm_once(sid))

    results = asyncio.run(both())
    winners = [r for r in results if isinstance(r, dict)]
    losers = [r for r in results if isinstance(r, HTTPException)]
    check(len(winners) == 1 and len(losers) == 1, f"exactly one concurrent confirm wins: {results}")
    check(losers[0].status_code == 409 and losers[0].detail == "This suggestion was already handled",
          "the losing concurrent confirm is 409")
    check(len(rows("SELECT id FROM interviews WHERE application_id = ?", (app_id,))) == 1,
          "two concurrent confirms write one interview")
    print("  race:       two concurrent confirms of one suggestion write one interview")


def check_failed_transactions_change_nothing() -> None:
    quiet = TestClient(app, raise_server_exceptions=False)

    # A confirm that fails after its interview insert has been written.
    app_id = new_app("Partway Confirm Co")
    sid = insert_suggestion("tracker-test-partway-confirm@facet-test", app_id, None, "2026-09-04T10:00:00+00:00")
    run(
        "CREATE TRIGGER tmp_fail_suggestion_update BEFORE UPDATE ON suggested_interviews "
        "BEGIN SELECT RAISE(ABORT, 'forced failure'); END"
    )
    try:
        response = quiet.post(f"/api/calendar/suggestions/{sid}/confirm", json={})
    finally:
        run("DROP TRIGGER IF EXISTS tmp_fail_suggestion_update")
    check(response.status_code == 500, f"a failed confirm is a 500, not a success: {response.status_code}")
    check(rows("SELECT id FROM interviews WHERE application_id = ?", (app_id,)) == [],
          "the interview written before the failure is rolled back")
    check(one("SELECT dismissed FROM suggested_interviews WHERE id = ?", (sid,))["dismissed"] == 0,
          "the suggestion stays pending after a failed confirm")

    # An application delete that fails after three of its five statements ran.
    app_id = new_app("Partway Delete Co")
    contact_id = new_contact(app_id)
    interview_id = new_interview(app_id, contact_id=contact_id)
    sid = insert_suggestion("tracker-test-partway-delete@facet-test", app_id, contact_id, "2026-09-05T10:00:00+00:00")
    run(
        "CREATE TRIGGER tmp_fail_event_delete BEFORE DELETE ON application_events "
        "BEGIN SELECT RAISE(ABORT, 'forced failure'); END"
    )
    try:
        response = quiet.delete(f"/api/applications/{app_id}")
    finally:
        run("DROP TRIGGER IF EXISTS tmp_fail_event_delete")
    check(response.status_code == 500, f"a failed delete is a 500: {response.status_code}")
    check(one("SELECT 1 FROM applications WHERE id = ?", (app_id,)) is not None, "the application survives")
    check(one("SELECT 1 FROM contacts WHERE id = ?", (contact_id,)) is not None, "its contact survives")
    check(one("SELECT 1 FROM interviews WHERE id = ?", (interview_id,)) is not None, "its interview survives")
    suggestion = one("SELECT application_id, contact_id FROM suggested_interviews WHERE id = ?", (sid,))
    check(suggestion == {"application_id": app_id, "contact_id": contact_id},
          "the suggestion keeps its links after a failed delete")
    print("  atomic:     a failed confirm or delete leaves every row as it was")


def check_has_cut_on_applications() -> None:
    # --- has_cut: a JSON boolean from list and single reads, and never writable
    plain = new_app("HasCut Plain")
    with_cut = new_app("HasCut Cut")
    run("INSERT INTO application_cuts (application_id, fields, claim_issues, truthfulness_mode) "
        "VALUES (?, '{}', '[]', 'strict')", (with_cut,))
    listing = {row["id"]: row for row in client.get("/api/applications").json()}
    check(listing[plain]["has_cut"] is False and listing[with_cut]["has_cut"] is True,
          "has_cut: the list says which applications have a cut, as booleans")
    single_on = client.get(f"/api/applications/{with_cut}").json()
    single_off = client.get(f"/api/applications/{plain}").json()
    check(single_on["has_cut"] is True and single_off["has_cut"] is False,
          "has_cut: a single read agrees with the list")
    client.patch(f"/api/applications/{plain}", json={"has_cut": True})
    check(client.get(f"/api/applications/{plain}").json()["has_cut"] is False,
          "has_cut: a PATCH cannot write it")


def export_csv_rows(response) -> list[list[str]]:
    """The CSV body with its BOM removed, parsed by the csv module itself."""
    assert response.content.startswith(b"\xef\xbb\xbf"), "CSV body must start with a BOM"
    text = response.content.decode("utf-8")[1:]
    return list(csv.reader(io.StringIO(text, newline="")))


def json_keys(node) -> set[str]:
    """Every object key anywhere in a JSON value."""
    if isinstance(node, dict):
        return set(node) | set().union(*(json_keys(value) for value in node.values()))
    if isinstance(node, list):
        return set().union(*(json_keys(value) for value in node)) if node else set()
    return set()


def check_export_csv() -> None:
    export_a = new_app("Export Acme, Inc.", "Engineer", notes='Line one\nline "two", café')
    client.patch(f"/api/applications/{export_a}", json={"ats_score": 72})
    export_b = new_app("=Export Beta", "Designer", notes="@ping me")
    new_contact(export_a, "Alex Recruiter")
    new_contact(export_a, "Bea Hiring")
    new_contact(export_b, "Dana Other")
    new_interview(export_a, scheduled_at="2020-01-01T10:00:00Z")
    done = new_interview(export_a, scheduled_at="2099-03-01T10:00:00Z")
    client.patch(f"/api/interviews/{done}", json={"completed": True})
    new_interview(export_a, scheduled_at="2099-05-01T10:00:00Z")
    new_interview(export_a, scheduled_at="2099-02-01T10:00:00Z")

    response = client.get("/api/tracker/export")
    check(response.status_code == 200, f"CSV export answers 200: {response.text}")
    check(response.headers["content-type"] == "text/csv; charset=utf-8", "CSV media type")
    check(response.headers["cache-control"] == "no-store", "export is not cached")
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    check(response.headers["content-disposition"]
          == f'attachment; filename="facet-applications-{stamp}.csv"', "CSV filename is dated UTC")

    rows = export_csv_rows(response)
    check(rows[0] == ["Company", "Role", "Status", "Clarity score", "Target role", "Job link",
                      "Added", "Updated", "Next interview", "Contacts", "Notes"], "CSV header")
    by_company = {row[0]: row for row in rows[1:]}
    row_a = by_company["Export Acme, Inc."]
    row_b = by_company["'=Export Beta"]
    check(rows.index(row_b) < rows.index(row_a), "newest application comes first")
    check(row_a[2] == "Saved" and row_a[3] == "72", "status is stored, score is an integer cell")
    check(row_a[8] == "2099-02-01T10:00:00+00:00", "next interview skips past and completed")
    check(row_b[8] == "" and row_b[5] == "" and row_b[3] == "", "blank cells stay empty")
    check(row_a[9] == "Alex Recruiter; Bea Hiring", "contacts joined in id order")
    check(row_b[9] == "Dana Other" and "Dana Other" not in row_a[9], "contacts stay with their own application")
    check(row_a[10] == 'Line one\nline "two", café', "comma, newline and accent round-trip")
    check(row_b[10] == "'@ping me", "a formula-looking note is quoted")
    check(row_b[0] == "'=Export Beta", "a formula-looking company is quoted")
    check(all(len(row) == 11 for row in rows), "every row has eleven cells")

    empty = tracker_export.to_csv([], [], [], datetime.now(timezone.utc))
    check(list(csv.reader(io.StringIO(empty, newline=""))) == [rows[0]], "empty tracker is header only")

    response = client.get("/api/tracker/export?format=csv")
    check(response.status_code == 200, "format=csv is accepted")
    print("  export: CSV header, order, blanks, quoting, next interview, contacts")


def check_export_json() -> None:
    response = client.get("/api/tracker/export?format=json")
    check(response.status_code == 200, f"JSON export answers 200: {response.text}")
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    check(response.headers["content-disposition"]
          == f'attachment; filename="facet-applications-{stamp}.json"', "JSON filename is dated UTC")
    check(response.headers["cache-control"] == "no-store", "JSON export is not cached")

    document = response.json()
    check(set(document) == {"exported_at", "applications"}, "document has two top-level keys")
    check(document["exported_at"].endswith("+00:00") and "." not in document["exported_at"],
          "exported_at is UTC ISO to the second")
    apps = document["applications"]
    ids = [app["id"] for app in apps]
    check(ids == sorted(ids, reverse=True), "JSON applications are newest first")
    check(not any(key.endswith("_path") for key in json_keys(document)),
          "no server file path appears in the export")

    app_a = next(app for app in apps if app["company"] == "Export Acme, Inc.")
    check(set(app_a) == {"id", "company", "role_title", "status", "ats_score", "target_role",
                         "job_url", "job_description", "recruiter_summary", "notes",
                         "created_at", "updated_at", "contacts", "interviews"},
          "application keys are the documented set")
    check(set(app_a["contacts"][0]) == {"id", "name", "role_title", "email", "phone",
                                        "linkedin_url", "notes"}, "contact keys")
    check(set(app_a["interviews"][0]) == {"id", "round_name", "scheduled_at", "completed",
                                          "outcome", "notes", "contact_id"}, "interview keys")
    check(all(isinstance(i["completed"], bool) for i in app_a["interviews"]), "completed is a bool")
    check([c["name"] for c in app_a["contacts"]] == ["Alex Recruiter", "Bea Hiring"],
          "contacts belong to their application")
    app_b = next(app for app in apps if app["company"] == "=Export Beta")
    check([c["name"] for c in app_b["contacts"]] == ["Dana Other"], "no contact leaks across applications")
    print("  export: JSON shape, no path keys, contacts stay with their application")


def check_export_filters_and_formats() -> None:
    response = client.get("/api/tracker/export?format=xml")
    check(response.status_code == 422, "an unknown format is a 422")
    response = client.get("/api/tracker/export?format=json")
    check(response.status_code == 200, "format=json is accepted")
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    interview = {"id": 1, "scheduled_at": "next Tuesday", "completed": 0}
    later = {"id": 2, "scheduled_at": "2026-02-01T10:00:00+00:00", "completed": 0}
    check(tracker_export._next_interview([interview, later], now) == later["scheduled_at"],
          "an unreadable old interview date is skipped, not fatal")
    print("  export: unknown format is refused")


def main() -> int:
    check_has_cut_on_applications()
    check_export_csv()
    check_export_json()
    check_export_filters_and_formats()
    check_execute_atomic()
    check_create_accepts_status_and_notes()
    check_patch_clears_and_refuses_required_nulls()
    check_job_url_must_be_http()
    check_contacts_edit_and_delete()
    check_contact_delete_unlinks_references()
    check_interview_delete()
    check_interview_contact_belongs_to_application()
    check_interview_scheduled_at_is_utc()
    check_interview_completed_and_text_clears()
    check_delete_application_removes_dependents()
    check_delete_application_removes_export_files()
    check_followup_uses_last_set_event()
    check_sent_dates_come_from_history()
    check_calendar_config_validation()
    check_calendar_config_delete()
    check_calendar_sync_failure_hides_the_secret()
    check_confirm_suggestion()
    check_offset_times_are_stored_as_utc()
    check_masked_url_drops_credentials()
    check_double_confirm_writes_one_interview()
    check_failed_transactions_change_nothing()
    print(f"tracker api: all {checks} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
