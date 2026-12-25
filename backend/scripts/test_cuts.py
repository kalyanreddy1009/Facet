"""The saved facet of each application: persist, load, edit, preview, regenerate.

    backend/.venv/Scripts/python.exe scripts/test_cuts.py

Every numbered rule in the cut-persistence contract has at least one check, and
the failure paths have checks too: a lost race leaves the files and the
applications row exactly as they were, a failed transaction leaves nothing
behind, and a user's own edit is kept even when it is flagged.

The AI call is replaced by a fake that records the instruction and the staged
inputs, the PDF renderers are replaced by fakes, and the DOCX is rendered for
real and read back out of the zip. Everything lives in a scratch directory,
redirected before anything reads it.
"""

import asyncio
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Redirect the roots BEFORE importing anything that reads them.
_TMP = Path(tempfile.mkdtemp(prefix="facet-cuts-"))
os.environ["FACET_DATA_DIR"] = str(_TMP / "data")
os.environ["FACET_WORKSPACE_DIR"] = str(_TMP / "workspace")
os.environ["FACET_QUEUE_DB"] = str(_TMP / "data" / "queue.db")

import html  # noqa: E402

from fastapi import FastAPI, HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import services.db as db  # noqa: E402
from routers import cuts, tailor, tracker  # noqa: E402
from services import cut_store, docgen, jobs, paths  # noqa: E402
from services.docgen import PdfUnavailable  # noqa: E402

assert str(_TMP.resolve()) in str(paths.DB_PATH.resolve()), f"not a scratch database: {paths.DB_PATH}"
assert str(_TMP.resolve()) in str(paths.PROFILE_PATH.resolve()), f"not a scratch workspace: {paths.PROFILE_PATH}"
assert str(_TMP.resolve()) in str(jobs.QUEUE_DB.resolve()), f"not a scratch queue: {jobs.QUEUE_DB}"

import main  # noqa: E402

checks = 0
STALE_MESSAGE = "This facet changed in another tab - reload to see the latest"
DROPPED_PREFIX = "This rewrite was dropped because your Stone doesn't support it"


def check(condition: bool, label: str) -> None:
    global checks
    assert condition, label
    checks += 1


PROFILE = {
    "name": "Jordan Example",
    "contact": {"email": "jordan@example.com", "phone": "555 0100"},
    "summary_base": "Backend engineer.",
    "skills": ["Python", "PostgreSQL", "JavaScript"],
    "keywords": ["REST APIs"],
    "roles": [
        {"id": "role_1", "company": "Acme", "title": "Engineer", "start": "2018-03",
         "end": "2021-02", "bullets": ["Built Flask APIs on PostgreSQL"]},
        {"id": "role_2", "company": "Beta", "title": "Developer", "start": "2015",
         "end": "2018", "bullets": ["Set up CI/CD pipelines"]},
    ],
    "education": [{"school": "Riverside University", "degree": "BSc", "year": "2014"}],
    "projects": [],
    "certifications": [],
}


class FakeAgy:
    """Stands in for run_agy: records the instruction and staged inputs."""

    def __init__(self) -> None:
        self.reply = "{}"
        self.instruction = ""
        self.staged: dict[str, str] = {}

    async def __call__(self, instruction: str, output_filename: str, work_dir: Path) -> str:
        self.instruction = instruction
        self.staged = {
            p.name: p.read_text(encoding="utf-8") for p in Path(work_dir).iterdir() if p.is_file()
        }
        return self.reply


class FakePdfs:
    """Replaces the PDF renderers. `error` makes both of them raise."""

    def __init__(self) -> None:
        self.error: Exception | None = None

    def resume(self, context: dict, template_id: str | None = None) -> bytes:
        if self.error is not None:
            raise self.error
        return f"%PDF-fake resume {context['name']}".encode("utf-8")

    def letter(self, context: dict) -> bytes:
        if self.error is not None:
            raise self.error
        return b"%PDF-fake letter"


FAKE_AGY = FakeAgy()
FAKE_PDF = FakePdfs()
tailor.run_agy = FAKE_AGY
tailor.render_resume_pdf = FAKE_PDF.resume
tailor.render_cover_letter_pdf = FAKE_PDF.letter

HANDLERS = {"tailor": tailor.run_tailor_job, "regenerate_section": cuts.run_regenerate_job}

app = FastAPI()
for router in (tailor.router, cuts.router, tracker.router):
    app.include_router(router)
client = TestClient(app)


def run(coro):
    return asyncio.run(coro)


def write_profile(profile: dict) -> None:
    paths.PROFILE_PATH.parent.mkdir(parents=True, exist_ok=True)
    paths.PROFILE_PATH.write_text(json.dumps(profile, indent=2), encoding="utf-8")


def docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
    return " ".join(html.unescape(run_) for run_ in re.findall(r"<w:t[^>]*>([^<]*)</w:t>", xml))


def export_names() -> set[str]:
    return {p.name for p in paths.EXPORTS_DIR.iterdir()} if paths.EXPORTS_DIR.exists() else set()


def payload(**overrides) -> dict:
    base = {
        "company": "Acme",
        "role_title": "Engineer",
        "job_description": "We need Python and PostgreSQL engineers for REST APIs.",
        "truthfulness_mode": "strict",
        "resume_template": "chicago",
    }
    base.update(overrides)
    return base


def good_reply(**overrides) -> dict:
    reply = {
        "match_score": 72,
        "matching_skills": ["Python", "PostgreSQL"],
        "inferred_skills": [],
        "missing_but_true": [],
        "missing_and_absent": [],
        "tailored_summary": "Backend engineer who builds Python APIs on PostgreSQL.",
        "tailored_skills_order": ["Python", "PostgreSQL"],
        "role_bullets": {"role_1": ["Built Flask APIs on PostgreSQL"]},
        "cover_letter_body": "I build reliable APIs.\n\nI would like to join Acme.",
        "recruiter_summary": "Python backend engineer with PostgreSQL experience.",
    }
    reply.update(overrides)
    return reply


def run_queued(job_id: int) -> dict:
    """Claim and execute the next queued job through the queue's own path."""

    async def go():
        job = await jobs._run(jobs._claim)
        await jobs._execute(job, HANDLERS)
        return await jobs.get(job_id)

    return run(go())


def cut(reply: dict, **overrides) -> dict:
    """Queue a tailor job through the endpoint and run it. Returns its result."""
    FAKE_AGY.reply = json.dumps(reply)
    response = client.post("/api/tailor", json=payload(**overrides))
    assert response.status_code == 202, response.text
    finished = run_queued(response.json()["job_id"])
    assert finished["status"] == "done", finished.get("error")
    return finished["result"]


def get_cut(app_id: int):
    return client.get(f"/api/applications/{app_id}/cut")


def current_version(app_id: int) -> int:
    return get_cut(app_id).json()["version"]


def set_status(app_id: int, status: str) -> None:
    run(db.execute("UPDATE applications SET status = ? WHERE id = ?", (status, app_id)))


def application_row(app_id: int) -> dict:
    return run(db.fetch_one("SELECT * FROM applications WHERE id = ?", (app_id,)))


def write_profile_and_reset() -> None:
    write_profile(PROFILE)
    FAKE_PDF.error = None


def check_tailor_writes_both_rows() -> int:
    # --- R2: one job writes the application and its cut, with version and roles
    result = cut(good_reply(), company="Acme", role_title="Engineer")
    app1 = result["application"]["id"]
    check(result["version"] == 1, "R2: a first cut is version 1")
    check(result["resume_template"] == "chicago", "R2: the result names the template used")
    check(
        result["roles"] == [
            {"id": "role_1", "title": "Engineer", "company": "Acme"},
            {"id": "role_2", "title": "Developer", "company": "Beta"},
        ],
        f"R2: roles come from the profile: {result['roles']}",
    )
    stored = run(db.fetch_one("SELECT application_id, version FROM application_cuts WHERE application_id = ?", (app1,)))
    check(stored is not None and stored["version"] == 1, "R2: the cut row is stored under the new application id")

    # A second new application must get its own cut row, not the first one's id.
    result2 = cut(good_reply(tailored_summary="Second application summary"), company="Beta", role_title="Dev")
    app2 = result2["application"]["id"]
    check(app2 != app1, "R2: a new application gets a fresh id")
    check(get_cut(app2).json()["tailored_fields"]["tailored_summary"] == "Second application summary",
          "R2: the second cut is stored under the second application, not the first")
    check(get_cut(app1).json()["tailored_fields"]["tailored_summary"] == "Backend engineer who builds Python APIs on PostgreSQL.",
          "R2: the first cut is unchanged by the second")
    count_cuts = run(db.fetch_one("SELECT COUNT(*) AS n FROM application_cuts"))["n"]
    count_apps = run(db.fetch_one("SELECT COUNT(*) AS n FROM applications"))["n"]
    check(count_cuts == count_apps, "R2: one cut row per application")

    # --- R2: a re-cut upserts and increments the version, same application
    re_cut = cut(good_reply(tailored_summary="Re-cut summary"), application_id=app1)
    check(re_cut["application"]["id"] == app1, "R2: a re-cut keeps the application id")
    check(re_cut["version"] == 2, "R2: a re-cut increments the version")
    check(run(db.fetch_one("SELECT COUNT(*) AS n FROM applications"))["n"] == count_apps,
          "R2: a re-cut creates no application")
    return app1, app2


def check_status_rules(app1: int, app2: int) -> None:
    # --- R3: a re-cut moves Saved to Cut, and never moves a later status back
    set_status(app1, "Set")
    cut(good_reply(), application_id=app1)
    check(application_row(app1)["status"] == "Set", "R3: re-cutting a Set application keeps it Set")
    set_status(app2, "Saved")
    cut(good_reply(), application_id=app2)
    check(application_row(app2)["status"] == "Cut", "R3: re-cutting a Saved application makes it Cut")
    set_status(app2, "Interviewing")
    cut(good_reply(), application_id=app2)
    check(application_row(app2)["status"] == "Interviewing", "R3: re-cutting an Interviewing application keeps it")


def check_atomic_failure() -> None:
    # --- R2: a failed transaction leaves no row and no file behind
    before_files = export_names()
    before_apps = run(db.fetch_one("SELECT COUNT(*) AS n FROM applications"))["n"]
    FAKE_AGY.reply = json.dumps(good_reply())
    response = client.post("/api/tailor", json=payload(application_id=987654))
    check(response.status_code == 404, "R3: an unknown application id is refused before queueing")
    check(response.json()["detail"] == "Application not found", "R3: the 404 names the application")

    # Bypass the endpoint to make the transaction itself fail.
    async def go():
        job_id = await jobs.enqueue("tailor", payload(application_id=987654))
        job = await jobs._run(jobs._claim)
        await jobs._execute(job, HANDLERS)
        return await jobs.get(job_id)

    finished = run(go())
    check(finished["status"] == "failed", "R2: a cut against a missing application fails")
    check(finished["error"] == "This application was deleted before the job finished",
          f"review 6: a deleted application says so: {finished['error']!r}")
    check(export_names() == before_files, "R2: a failed cut removes the files it wrote")
    check(run(db.fetch_one("SELECT COUNT(*) AS n FROM applications"))["n"] == before_apps,
          "R2: a failed cut leaves no application row")


def check_get_shape(app1: int) -> None:
    # --- R4: GET returns the job result's shape
    response = get_cut(app1)
    check(response.status_code == 200, "R4: GET returns the saved facet")
    check(
        set(response.json()) == {"weak_match", "truthfulness_mode", "tailored_fields", "claim_issues",
                                 "application", "version", "resume_template", "roles", "roles_key"},
        f"R4: GET shape: {sorted(response.json())}",
    )
    empty = run(db.execute("INSERT INTO applications (company, role_title, status) VALUES ('Gamma', 'Lead', 'Saved')", ()))
    missing = get_cut(empty)
    check(missing.status_code == 404, "R4: no saved facet gives 404")
    check(missing.json()["detail"] == "No saved facet for this application yet", "R4: the 404 message")
    check(get_cut(987654).status_code == 404, "R4: an unknown application has no facet either")


def check_edit_rules(app1: int) -> None:
    # --- R5/R6: validation and the version guard
    url = f"/api/applications/{app1}/cut"
    version = current_version(app1)
    check(client.patch(url, json={"version": version, "tailored_skills_order": ["x"] * 101}).status_code == 422,
          "R5: more than 100 skills is refused")
    check(client.patch(url, json={"version": version, "role_bullets": {"role_9": ["x"]}}).status_code == 400,
          "R5: an unknown role id is refused")
    check(client.patch(url, json={"version": version, "resume_template": "nope"}).status_code == 400,
          "R5: an unknown template is refused")
    stale = client.patch(url, json={"version": version - 1, "tailored_summary": "x"})
    check(stale.status_code == 409 and stale.json()["detail"] == STALE_MESSAGE, "R6: a stale version is refused")

    # --- R5/R6: merge; the edit is kept and flagged, blanks and duplicates dropped
    before = get_cut(app1).json()
    edit = {
        "version": version,
        "tailored_summary": "Edited summary",
        "recruiter_summary": "Edited pitch",
        "tailored_skills_order": ["Python", "Terraform", "Python", "  ", "PostgreSQL"],
        "role_bullets": {"role_1": [], "role_2": ["Set up CI/CD pipelines with Terraform"]},
        "resume_template": "meridian",
    }
    response = client.patch(url, json=edit)
    check(response.status_code == 200, f"R6: a valid edit is saved: {response.text[:200]}")
    data = response.json()
    check(data["version"] == version + 1, "R6: the version goes up by one")
    check(data["tailored_fields"]["tailored_skills_order"] == ["Python", "Terraform", "PostgreSQL"],
          f"R5: blanks and duplicates dropped: {data['tailored_fields']['tailored_skills_order']}")
    check(data["tailored_fields"]["role_bullets"]["role_1"] == [],
          "R6: a role edited to no bullets stores no bullets")
    check(data["tailored_fields"]["role_bullets"]["role_2"] == ["Set up CI/CD pipelines with Terraform"],
          "R6: an unsupported bullet is stored exactly as edited")
    check(data["tailored_fields"]["tailored_summary"] == "Edited summary", "R6: the summary is merged")
    check(data["resume_template"] == "meridian", "R5: the template is stored")
    check(data["application"]["status"] == before["application"]["status"], "R6: a PATCH never changes status")
    check(data["application"]["recruiter_summary"] == "Edited pitch", "R6: the application pitch is updated")
    check(data["claim_issues"] and all(i["kind"] == "check_text" for i in data["claim_issues"]),
          "R6: every issue is reported as check_text")
    check(any(i.get("text") == "Terraform" for i in data["claim_issues"]),
          "R6: an unsupported skill the person kept is flagged")
    check(data["application"]["resume_path"] != before["application"]["resume_path"],
          "R6: the resume is re-rendered to a new file")
    check(not (paths.EXPORTS_DIR / before["application"]["resume_path"]).exists(),
          "R6: the superseded file is removed once no row references it")
    check("Built Flask APIs" not in docx_text(paths.EXPORTS_DIR / data["application"]["docx_path"]),
          "R6: a role edited to no bullets renders with none")


def check_lost_race(app1: int) -> None:
    # --- R6: a lost race is 409, leaves no new file and the applications row unchanged
    version = current_version(app1)
    before_row = application_row(app1)
    before_files = export_names()
    real_write = tailor.write_exports

    def racing_write(stem, *args):
        names = real_write(stem, *args)
        conn = db._get_connection()
        conn.execute("UPDATE application_cuts SET version = version + 1 WHERE application_id = ?", (app1,))
        conn.commit()
        return names

    tailor.write_exports = racing_write
    try:
        response = client.patch(f"/api/applications/{app1}/cut", json={"version": version, "tailored_summary": "Lost"})
    finally:
        tailor.write_exports = real_write
    check(response.status_code == 409 and response.json()["detail"] == STALE_MESSAGE, "R6: a lost race is a 409")
    check(export_names() == before_files, "R6: a lost race removes the new files")
    check(application_row(app1) == before_row, "R6: a lost race leaves the applications row unchanged")


def check_pdf_unavailable(app1: int) -> None:
    # --- R6: a missing PDF library never costs the Word file
    FAKE_PDF.error = PdfUnavailable("no pango in this test")
    try:
        response = client.patch(f"/api/applications/{app1}/cut", json={"version": current_version(app1), "tailored_summary": "No PDF"})
    finally:
        FAKE_PDF.error = None
    check(response.status_code == 200, "PDF unavailable: the edit still saves")
    check(response.json()["application"]["resume_path"] is None, "PDF unavailable: no PDF is recorded")
    check(response.json()["application"]["docx_path"] is not None, "PDF unavailable: the Word file is still delivered")


def check_escaping(app1: int) -> None:
    # --- R8: tailored text is escaped in HTML and literal in DOCX
    tricky = 'R&D <b>x</b> & "q"'
    response = client.patch(f"/api/applications/{app1}/cut",
                            json={"version": current_version(app1), "tailored_skills_order": [tricky],
                                  "role_bullets": {"role_1": [f"Ran {tricky} tooling"]}})
    check(response.status_code == 200, "R8: a tricky edit saves")
    data = response.json()
    text = docx_text(paths.EXPORTS_DIR / data["application"]["docx_path"])
    check(tricky in text, f"R8: the DOCX carries the text literally: {text[:120]!r}")
    check(f"Ran {tricky} tooling" in text, "R8: a tricky bullet is literal in the DOCX")
    preview = client.post(f"/api/applications/{app1}/cut/preview", json={}).json()["html"]
    check("R&amp;D &lt;b&gt;x&lt;/b&gt;" in preview, "R8: the HTML escapes the tricky text")
    check("<b>x</b>" not in preview, "R8: no tag from tailored text reaches the HTML")
    injected = client.post(f"/api/applications/{app1}/cut/preview",
                           json={"tailored_summary": '<img src="file:///etc/passwd">'}).json()["html"]
    check("<img" not in injected and "&lt;img" in injected, "R8: an image tag is escaped, not rendered")


def check_preview(app1: int) -> None:
    # --- R7: preview writes nothing, and works without WeasyPrint
    before_files = export_names()
    before = get_cut(app1).json()
    preview = client.post(f"/api/applications/{app1}/cut/preview",
                          json={"tailored_summary": "Preview only SUMMARY_MARK"})
    check(preview.status_code == 200 and "Preview only SUMMARY_MARK" in preview.json()["html"],
          "R7: preview shows the unsaved edit")
    letter = client.post(f"/api/applications/{app1}/cut/preview",
                         json={"document": "cover_letter", "cover_letter_body": "LETTER_MARK"})
    check(letter.status_code == 200 and "LETTER_MARK" in letter.json()["html"], "R7: cover letter preview works")
    check(export_names() == before_files, "R7: preview writes no files")
    check(get_cut(app1).json() == before, "R7: preview writes no rows")
    original = docgen._weasyprint_html

    def no_weasyprint():
        raise PdfUnavailable("not installed")

    docgen._weasyprint_html = no_weasyprint
    try:
        check(client.post(f"/api/applications/{app1}/cut/preview", json={}).status_code == 200,
              "R7: preview works without WeasyPrint")
    finally:
        docgen._weasyprint_html = original
    check(client.post("/api/applications/987654/cut/preview", json={}).status_code == 404,
          "R7: preview of a missing facet is 404")


def check_regenerate(app1: int) -> None:
    # --- R9: validation, then a proposal that saves nothing
    url = f"/api/applications/{app1}/cut/regenerate"
    check(client.post(url, json={"section": "bogus"}).status_code == 400, "R9: unknown section is 400")
    check(client.post(url, json={"section": "role:role_9"}).status_code == 400, "R9: unknown role is 400")
    check(client.post(url, json={"section": "summary", "guidance": "x" * 501}).status_code == 422,
          "R9: guidance over 500 characters is refused")
    check(client.post("/api/applications/987654/cut/regenerate", json={"section": "summary"}).status_code == 404,
          "R9: no cut is 404")
    empty = run(db.execute("INSERT INTO applications (company, role_title, status) VALUES ('Delta', 'Lead', 'Saved')", ()))
    check(client.post(f"/api/applications/{empty}/cut/regenerate", json={"section": "summary"}).status_code == 404,
          "R9: an application without a cut is 404")

    before = get_cut(app1).json()
    FAKE_AGY.reply = json.dumps(good_reply(tailored_summary="Regenerated summary.", tailored_skills_order=["Python"]))
    response = client.post(url, json={"section": "summary", "guidance": "Make it shorter"})
    check(response.status_code == 202, "R9: a valid regenerate is 202")
    finished = run_queued(response.json()["job_id"])
    check(finished["status"] == "done", f"R9: the regenerate job ran: {finished.get('error')}")
    result = finished["result"]
    check(result["section"] == "summary" and result["value"] == "Regenerated summary.", "R9: the proposal value")
    check(result["version"] == before["version"], "R9: the proposal reports the version")
    check("Make it shorter" not in FAKE_AGY.instruction and "never overrides RULES.md" in FAKE_AGY.instruction,
          "R9: guidance is not pasted into the instruction, and RULES.md still wins")
    check(FAKE_AGY.staged.get("guidance.txt") == "Make it shorter", "R9: guidance is staged as guidance.txt")
    check("current_fields.json" in FAKE_AGY.staged and "job_description.md" in FAKE_AGY.staged,
          "R9: the current fields and the job description are staged")
    check(get_cut(app1).json() == before, "R9: a regenerate saves nothing")

    FAKE_AGY.reply = json.dumps(good_reply(tailored_summary="Grew revenue 47 percent."))
    finished = run_queued(client.post(url, json={"section": "summary"}).json()["job_id"])
    flagged = finished["result"]["claim_issues"]
    check(flagged and all("Summary" == i["where"] for i in flagged),
          f"R9: issues are limited to the section: {flagged}")

    FAKE_AGY.reply = json.dumps(good_reply(role_bullets={"role_1": ["Cut build time"]}))
    finished = run_queued(client.post(url, json={"section": "role:role_1"}).json()["job_id"])
    check(finished["result"]["value"] == ["Cut build time"], "R9: a role section returns that role's bullets")

    no_jd = cut(good_reply(), company="Epsilon")["application"]["id"]
    run(db.execute("UPDATE applications SET job_description = NULL WHERE id = ?", (no_jd,)))
    refused = client.post(f"/api/applications/{no_jd}/cut/regenerate", json={"section": "summary"})
    check(refused.status_code == 400 and refused.json()["detail"] == "This application has no job description to work from",
          "R9: no job description is 400")


def check_existing_database_survives(app1: int) -> None:
    # --- an existing table without role_snapshot gains the column and keeps its rows
    apps_before = run(db.fetch_one("SELECT COUNT(*) AS n FROM applications"))["n"]
    db.close_all()
    conn = sqlite3.connect(str(paths.DB_PATH))
    conn.execute("DROP TABLE application_cuts")
    conn.execute(
        """CREATE TABLE application_cuts (
          application_id INTEGER PRIMARY KEY REFERENCES applications(id),
          fields TEXT NOT NULL, claim_issues TEXT NOT NULL, truthfulness_mode TEXT NOT NULL,
          resume_template TEXT, weak_match INTEGER NOT NULL DEFAULT 0,
          version INTEGER NOT NULL DEFAULT 1,
          created_at TEXT NOT NULL DEFAULT (datetime('now')),
          updated_at TEXT NOT NULL DEFAULT (datetime('now')))"""
    )
    conn.execute(
        """INSERT INTO application_cuts (application_id, fields, claim_issues, truthfulness_mode,
           resume_template, weak_match, version) VALUES (?, '{}', '[]', 'strict', 'chicago', 0, 4)""",
        (app1,),
    )
    conn.commit()
    conn.close()
    apps_after = run(db.fetch_one("SELECT COUNT(*) AS n FROM applications"))["n"]
    check(apps_after == apps_before, "migration: application rows survive reopening")
    loaded = run(cut_store.load(app1))
    check(loaded is not None and loaded["version"] == 4, "migration: the existing cut row is kept")
    check(loaded is not None and loaded["role_snapshot"] == {}, "migration: the new column defaults to empty")


def check_delete_removes_cut(app1: int) -> None:
    # --- deleting an application removes its cut row in the same transaction
    temp = run(db.execute("INSERT INTO applications (company, role_title, status) VALUES ('Zeta', 'Lead', 'Saved')", ()))
    cut(good_reply(), application_id=temp)
    check(run(cut_store.load(temp)) is not None, "delete: a cut exists before")
    check(client.delete(f"/api/applications/{temp}").status_code == 200, "delete: the application is deleted")
    check(get_cut(temp).status_code == 404, "delete: its cut is gone")


def check_render_runs_off_the_loop() -> None:
    # --- review 1: rendering and writing run in a worker thread
    idents: list[int] = []
    real_resume = tailor.render_resume_pdf

    def recording(context: dict, template_id: str | None = None) -> bytes:
        idents.append(threading.get_ident())
        return real_resume(context, template_id)

    tailor.render_resume_pdf = recording
    try:
        cut(good_reply(), company="Loop", role_title="Engineer")
    finally:
        tailor.render_resume_pdf = real_resume
    check(idents and idents[0] != threading.get_ident(), "review 1: the tailor render leaves the event loop thread")


def check_limits(app1: int) -> None:
    # --- review 2: length and count caps, on the edit and on the preview
    url = f"/api/applications/{app1}/cut"
    version = current_version(app1)
    too_long = [
        {"tailored_summary": "x" * 20001},
        {"cover_letter_body": "x" * 20001},
        {"role_bullets": {f"role_{i}": [] for i in range(101)}},
    ]
    for body in too_long:
        check(client.patch(url, json={"version": version, **body}).status_code == 422,
              f"review 2: PATCH refuses {list(body)[0]} over the cap")
        check(client.post(f"{url}/preview", json=body).status_code == 422,
              f"review 2: preview refuses {list(body)[0]} over the cap")
    at_cap = client.post(f"{url}/preview", json={"tailored_summary": "x" * 20000})
    check(at_cap.status_code == 200, "review 2: a summary of exactly 20000 characters is accepted")


def check_patch_is_strict(app1: int) -> None:
    # --- review 3: a real render error is a 500, and nothing is written
    quiet = TestClient(app, raise_server_exceptions=False)
    url = f"/api/applications/{app1}/cut"
    before, before_row, before_files = get_cut(app1).json(), application_row(app1), export_names()
    FAKE_PDF.error = ValueError("renderer broke")
    try:
        response = quiet.patch(url, json={"version": before["version"], "tailored_summary": "Strict"})
    finally:
        FAKE_PDF.error = None
    check(response.status_code == 500, f"review 3: a render error is a 500, got {response.status_code}")
    check(get_cut(app1).json() == before, "review 3: the cut is unchanged")
    check(application_row(app1) == before_row, "review 3: the applications row is unchanged")
    check(export_names() == before_files, "review 3: no file is left behind")


def check_commit_failure_cleans_up(app1: int) -> None:
    # --- review 5: a failed commit removes the new files, then re-raises
    quiet = TestClient(app, raise_server_exceptions=False)
    before_row, before_files = application_row(app1), export_names()
    real_commit = cut_store.commit_edit

    async def broken_commit(*args, **kwargs):
        raise RuntimeError("disk went away")

    cut_store.commit_edit = broken_commit
    try:
        response = quiet.patch(f"/api/applications/{app1}/cut",
                               json={"version": current_version(app1), "tailored_summary": "Commit fails"})
    finally:
        cut_store.commit_edit = real_commit
    check(response.status_code == 500, "review 5: a failed commit surfaces as an error")
    check(export_names() == before_files, "review 5: the new files are removed after a failed commit")
    check(application_row(app1) == before_row, "review 5: the applications row is unchanged")


def check_deleted_summary_stays_deleted(app1: int) -> None:
    # --- review 6: an emptied summary stays empty in the document
    response = client.patch(f"/api/applications/{app1}/cut",
                            json={"version": current_version(app1), "tailored_summary": ""})
    check(response.status_code == 200, "review 6: an emptied summary saves")
    text = docx_text(paths.EXPORTS_DIR / response.json()["application"]["docx_path"])
    check("Backend engineer." not in text, "review 6: the profile summary does not come back")
    result = cut(good_reply(tailored_summary=""), company="Quiet", role_title="Engineer")
    check(result["tailored_fields"]["tailored_summary"] == "Backend engineer.",
          "review 6: an empty AI summary stores the profile summary, matching the document")


def check_guidance_is_sanitised(app1: int) -> None:
    # --- review 7: control characters are collapsed, and the text is staged only
    FAKE_AGY.reply = json.dumps(good_reply(tailored_summary="Ok."))
    response = client.post(f"/api/applications/{app1}/cut/regenerate",
                           json={"section": "summary", "guidance": "Make\nit\tshorter\x07"})
    finished = run_queued(response.json()["job_id"])
    check(finished["status"] == "done", "review 7: a guided regenerate runs")
    check(FAKE_AGY.staged.get("guidance.txt") == "Make it shorter", "review 7: control characters collapsed")
    check("Make" not in FAKE_AGY.instruction, "review 7: guidance is not in the instruction")


def check_job_errors(app1: int) -> None:
    # --- review 8, 9: messages for people reach them; other errors do not leak
    FAKE_AGY.reply = json.dumps({k: v for k, v in good_reply().items() if k != "tailored_summary"})
    finished = run_queued(client.post(f"/api/applications/{app1}/cut/regenerate",
                                      json={"section": "summary"}).json()["job_id"])
    check(finished["error"] == "The AI reply left that section out - try again",
          f"review 9: a missing field says so: {finished['error']!r}")
    FAKE_AGY.reply = json.dumps(good_reply(tailored_summary=""))
    finished = run_queued(client.post(f"/api/applications/{app1}/cut/regenerate",
                                      json={"section": "summary"}).json()["job_id"])
    check(finished["error"] == "The AI reply left that section out - try again", "review 9: an empty field too")
    FAKE_AGY.reply = json.dumps(good_reply(role_bullets={"role_1": ["Cut build time by 47%"]}))
    finished = run_queued(client.post(f"/api/applications/{app1}/cut/regenerate",
                                      json={"section": "role:role_1"}).json()["job_id"])
    check(finished["error"].startswith("This rewrite was dropped because your Stone doesn't support it")
          and "47" in finished["error"], f"review 9: dropped rewrite explained: {finished['error']!r}")

    real_render = tailor.render_documents

    def leaky(*args, **kwargs):
        raise RuntimeError("/home/alice/secret/path exploded")

    tailor.render_documents = leaky
    try:
        FAKE_AGY.reply = json.dumps(good_reply())
        finished = run_queued(client.post("/api/tailor", json=payload(company="Leak")).json()["job_id"])
    finally:
        tailor.render_documents = real_render
    check(finished["status"] == "failed" and "secret" not in finished["error"]
          and finished["error"].startswith("Something went wrong while running this job"),
          f"review 8: an unexpected error is generic: {finished['error']!r}")
    check(jobs._describe(jobs.JobError("Plain message"))[0] == "Plain message", "review 8: a JobError keeps its message")


def check_vanished_application_and_no_job(app1: int) -> None:
    # --- review 10, 12: a vanished application is a 404 or a JobError; no job is queued
    calls: list[str] = []
    original = jobs.enqueue

    async def recorder(kind, payload_, user_id=None):
        calls.append(kind)
        return await original(kind, payload_, user_id)

    jobs.enqueue = recorder
    try:
        check(client.post("/api/applications/987654/cut/regenerate", json={"section": "summary"}).status_code == 404,
              "review 10: regenerate of an unknown application is 404")
        check(client.post("/api/tailor", json=payload(application_id=987654)).status_code == 404,
              "review 12: an unknown application queues nothing from the cut")
    finally:
        jobs.enqueue = original
    check(calls == [], f"review 12: no job queued for an unknown application: {calls}")

    gone = cut(good_reply(), company="Ghost")["application"]["id"]
    FAKE_AGY.reply = json.dumps(good_reply(tailored_summary="Late"))
    job_id = client.post(f"/api/applications/{gone}/cut/regenerate", json={"section": "summary"}).json()["job_id"]
    check(client.delete(f"/api/applications/{gone}").status_code == 200, "review 10: the application is deleted")
    finished = run_queued(job_id)
    check(finished["status"] == "failed" and "TypeError" not in (finished["error"] or ""),
          f"review 10: the job for a vanished application fails cleanly: {finished['error']!r}")


def check_role_remap() -> None:
    # --- review 4: bullets follow the role, not its position; pure function
    snapshot = {
        "role_1": {"company": "Acme", "title": "Engineer", "start": "2018-03"},
        "role_2": {"company": "Beta", "title": "Developer", "start": "2015"},
    }
    inserted = [
        {"id": "role_1", "company": "Gamma", "title": "Lead", "start": "2024"},
        {"id": "role_2", "company": "Acme", "title": "Engineer", "start": "2018-03"},
        {"id": "role_3", "company": "Beta", "title": "Developer", "start": "2015"},
    ]
    mapped, dropped = cut_store.remap_bullets({"role_1": ["a"], "role_2": ["b"]}, snapshot, inserted)
    check(mapped == {"role_2": ["a"], "role_3": ["b"]} and dropped == [], f"remap: role inserted at top: {mapped}")

    two_at_acme = {
        "role_1": {"company": "Acme", "title": "Engineer", "start": "2018"},
        "role_2": {"company": "Acme", "title": "Engineer", "start": "2021"},
    }
    swapped = [
        {"id": "role_1", "company": "Acme", "title": "Engineer", "start": "2021"},
        {"id": "role_2", "company": "Acme", "title": "Engineer", "start": "2018"},
    ]
    mapped, _ = cut_store.remap_bullets({"role_1": ["old 2018"], "role_2": ["old 2021"]}, two_at_acme, swapped)
    check(mapped == {"role_2": ["old 2018"], "role_1": ["old 2021"]}, f"remap: two roles at one company: {mapped}")

    mapped, dropped = cut_store.remap_bullets({"role_2": ["gone"]}, snapshot, [inserted[1]])
    check(mapped == {} and dropped and dropped[0]["title"] == "Developer" and dropped[0]["company"] == "Beta",
          f"remap: removed role is dropped with its meta: {dropped}")

    renamed = [{"id": "role_1", "company": "Acme", "title": "Senior Engineer", "start": "2018-03"}]
    mapped, dropped = cut_store.remap_bullets({"role_1": ["kept"]}, snapshot, renamed)
    check(mapped == {"role_1": ["kept"]} and dropped == [], f"remap: renamed title, same company and start: {mapped}")

    ambiguous = [
        {"id": "role_1", "company": "Acme", "title": "Lead", "start": "2018"},
        {"id": "role_2", "company": "Acme", "title": "Eng", "start": "2018"},
    ]
    old = {"role_1": {"company": "Acme", "title": "Engineer", "start": "2018"}}
    mapped, dropped = cut_store.remap_bullets({"role_1": ["x"]}, old, ambiguous)
    check(mapped == {} and len(dropped) == 1, "remap: an ambiguous match is never guessed")

    mapped, dropped = cut_store.remap_bullets({"role_1": ["x"]}, {}, [inserted[0]])
    check(mapped == {"role_1": ["x"]}, "remap: with no snapshot, the id is trusted")


def check_removed_role_reported(app1: int) -> None:
    # --- review 4: a removed role is reported, not lost, and not printed
    write_profile({**PROFILE, "roles": [PROFILE["roles"][0]]})
    try:
        response = get_cut(app1).json()
        issues = [i for i in response["claim_issues"] if "no longer in your Stone" in i.get("reason", "")]
        check(issues and issues[0]["where"] == "Developer, Beta" and issues[0]["kind"] == "check_text",
              f"review 4: a removed role is reported: {issues}")
        stored = run(cut_store.load(app1))
        check("role_2" in stored["tailored_fields"]["role_bullets"], "review 4: opening the cut loses nothing")
    finally:
        write_profile(PROFILE)


def check_user_isolation(app1: int) -> None:
    # --- review 12: each user reaches only their own cut, and jobs run as their owner
    def as_user(slug, make):
        with paths.user_scope(slug):
            return run(make())

    write_profile(PROFILE)
    with paths.user_scope("alice"):
        write_profile(PROFILE)
    with paths.user_scope("bob"):
        write_profile(PROFILE)

    alice_app = as_user("alice", _cut_as_alice)
    for label, make in (
        ("GET", lambda: cuts.get_cut(alice_app)),
        ("PATCH", lambda: cuts.edit_cut(alice_app, cuts.CutPatch(version=1, tailored_summary="x"))),
        ("preview", lambda: cuts.preview_cut(alice_app, cuts.CutPreview())),
        ("regenerate", lambda: cuts.regenerate_section(alice_app, cuts.RegenerateRequest(section="summary"))),
    ):
        try:
            as_user("bob", make)
            outcome = "served"
        except HTTPException as exc:
            outcome = str(exc.status_code)
        check(outcome == "404", f"review 12: bob's {label} of alice's cut is 404, got {outcome}")

    job_id = as_user("alice", lambda: cuts.regenerate_section(
        alice_app, cuts.RegenerateRequest(section="summary"))).get("job_id")
    FAKE_AGY.reply = json.dumps(good_reply(tailored_summary="Alice's rewrite."))
    job = run(jobs._run(jobs._claim))
    run(jobs._execute(job, HANDLERS))
    finished = run(jobs.get(job_id))
    check(finished["status"] == "done", f"review 12: alice's queued job runs in her scope: {finished.get('error')}")


async def _cut_as_alice() -> int:
    """Alice's own cut, made in her own database and workspace."""
    result = await tailor.run_tailor_job({"id": 9002, "payload": payload(company="AliceCo")})
    return result["application"]["id"]


def check_roles_key(app1: int) -> None:
    # --- roles_key: equal and unequal fingerprints, 409 with nothing written, missing key accepted
    key = cut_store.roles_key(PROFILE)
    check(len(key) == 16 and key == cut_store.roles_key(json.loads(json.dumps(PROFILE))),
          "roles_key: 16 hex characters, equal for equal roles")
    changed = {**PROFILE, "roles": [PROFILE["roles"][1], PROFILE["roles"][0]]}
    check(cut_store.roles_key(changed) != key, "roles_key: a reordered Stone gives a different key")
    check(cut_store.roles_key({**PROFILE, "skills": ["Go"]}) == key,
          "roles_key: a skills-only change does not move the key")
    body = get_cut(app1).json()
    check(body["roles_key"] == key, "roles_key: GET returns the current key")

    before = get_cut(app1).json()
    before_row, before_files = application_row(app1), export_names()
    write_profile({**PROFILE, "roles": [PROFILE["roles"][1], PROFILE["roles"][0]]})
    try:
        stale = client.patch(f"/api/applications/{app1}/cut",
                             json={"version": before["version"], "roles_key": key, "tailored_summary": "Stale"})
    finally:
        write_profile(PROFILE)
    check(stale.status_code == 409 and stale.json()["detail"] ==
          "Your Stone changed since this page was opened - reload to edit the current roles",
          f"roles_key: a stale Stone is refused: {stale.status_code} {stale.text[:120]}")
    check(get_cut(app1).json() == before, "roles_key: a refused edit leaves the cut unchanged")
    check(application_row(app1) == before_row, "roles_key: a refused edit leaves the applications row unchanged")
    check(export_names() == before_files, "roles_key: a refused edit writes no file")

    current = client.patch(f"/api/applications/{app1}/cut",
                           json={"version": before["version"], "roles_key": key, "tailored_summary": "Current"})
    check(current.status_code == 200 and current.json()["roles_key"] == key,
          "roles_key: a matching key is accepted and returned")
    missing = client.patch(f"/api/applications/{app1}/cut",
                           json={"version": current.json()["version"], "tailored_summary": "No key"})
    check(missing.status_code == 200, "roles_key: a missing key is still accepted")
    too_long = client.patch(f"/api/applications/{app1}/cut",
                            json={"version": missing.json()["version"], "roles_key": "x" * 65})
    check(too_long.status_code == 422, "roles_key: a key over 64 characters is refused")


def check_shared_export_names_across_forms() -> None:
    # --- review 1: a file another row still uses is kept, whichever form that row stores
    paths.EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    shared = "acme-shared.pdf"
    (paths.EXPORTS_DIR / shared).write_bytes(b"%PDF shared")
    old_absolute = str(paths.EXPORTS_DIR / shared)
    run(db.execute("INSERT INTO applications (company, role_title, status, resume_path) "
                   "VALUES ('Old Form', 'Engineer', 'Saved', ?)", (old_absolute,)))
    run(db.execute("INSERT INTO applications (company, role_title, status, resume_path) "
                   "VALUES ('Old Forward', 'Engineer', 'Saved', ?)", (old_absolute.replace("\\", "/"),)))

    gone = run(db.execute("INSERT INTO applications (company, role_title, status, resume_path) "
                          "VALUES ('New Form', 'Engineer', 'Saved', ?)", (shared,)))
    check(client.delete(f"/api/applications/{gone}").status_code == 200, "review 1: delete succeeds")
    check((paths.EXPORTS_DIR / shared).exists(),
          "review 1: delete keeps a file an absolute-path row still uses")

    edited = cut(good_reply(), company="Mixed Form", role_title="Engineer")["application"]["id"]
    run(db.execute("UPDATE applications SET resume_path = ? WHERE id = ?", (shared, edited)))
    response = client.patch(f"/api/applications/{edited}/cut",
                            json={"version": current_version(edited), "tailored_summary": "Mixed edit"})
    check(response.status_code == 200, "review 1: the cut edit saves")
    check((paths.EXPORTS_DIR / shared).exists(),
          "review 1: a cut edit keeps a superseded file that an absolute-path row still uses")


def check_unplaced_roles() -> None:
    # --- review 3: a role that no longer matches keeps its bullets, and they come back
    marker = "Shipped UNPLACED_MARK on the Beta platform"
    write_profile(PROFILE)
    kept = cut(good_reply(role_bullets={"role_2": [marker]}), company="Keep", role_title="Engineer")
    app = kept["application"]["id"]
    renamed = {**PROFILE, "roles": [PROFILE["roles"][0], {**PROFILE["roles"][1], "company": "Beta Labs"}]}
    write_profile(renamed)
    try:
        body = get_cut(app).json()
        unplaced = body["tailored_fields"].get("unplaced_roles", [])
        check(len(unplaced) == 1 and unplaced[0]["bullets"] == [marker],
              f"review 3: a renamed role's bullets are kept unplaced: {unplaced}")
        check("role_2" not in body["tailored_fields"]["role_bullets"],
              "review 3: unplaced bullets are not in role_bullets")
        check(any("no longer in your Stone" in i.get("reason", "") for i in body["claim_issues"]),
              "review 3: the gone role is reported on read")

        response = client.patch(f"/api/applications/{app}/cut",
                                json={"version": body["version"], "tailored_summary": "Edited while renamed"})
        check(response.status_code == 200, "review 3: an edit saves while the role is renamed")
        stored = run(cut_store.load(app))
        check(stored["tailored_fields"]["unplaced_roles"][0]["bullets"] == [marker],
              "review 3: the edit keeps the unplaced bullets in storage")
        check(marker not in client.post(f"/api/applications/{app}/cut/preview", json={}).json()["html"],
              "review 3: unplaced bullets are not in the preview")
        check(marker not in docx_text(paths.EXPORTS_DIR / response.json()["application"]["docx_path"]),
              "review 3: unplaced bullets are not in the DOCX")
    finally:
        write_profile(PROFILE)

    restored = get_cut(app).json()
    check(restored["tailored_fields"]["role_bullets"].get("role_2") == [marker],
          f"review 3: the bullets return when the role matches again: {restored['tailored_fields']['role_bullets']}")
    check(restored["tailored_fields"].get("unplaced_roles") == [], "review 3: nothing is left unplaced")


def check_skills_none_survive() -> None:
    # --- review 5: a skills rewrite whose proposals all fail the checker is a dropped rewrite
    app = cut(good_reply(), company="Skills", role_title="Engineer")["application"]["id"]
    FAKE_AGY.reply = json.dumps(good_reply(tailored_skills_order=["Terraform", "Kubernetes"]))
    finished = run_queued(client.post(f"/api/applications/{app}/cut/regenerate",
                                      json={"section": "skills"}).json()["job_id"])
    check(finished["status"] == "failed" and finished["error"].startswith(DROPPED_PREFIX),
          f"review 5: no surviving proposal is a dropped rewrite, not the profile list: {finished.get('error')!r}")


def check_registration() -> None:
    check("regenerate_section" in main.JOB_HANDLERS, "main registers the regenerate handler")
    check(cuts.run_regenerate_job is main.JOB_HANDLERS["regenerate_section"], "main registers cuts.run_regenerate_job")


def main_checks() -> None:
    write_profile_and_reset()
    check_registration()
    app1, app2 = check_tailor_writes_both_rows()
    check_status_rules(app1, app2)
    check_atomic_failure()
    check_get_shape(app1)
    check_edit_rules(app1)
    check_lost_race(app1)
    check_pdf_unavailable(app1)
    check_escaping(app1)
    check_preview(app1)
    check_regenerate(app1)
    check_render_runs_off_the_loop()
    check_limits(app1)
    check_patch_is_strict(app1)
    check_commit_failure_cleans_up(app1)
    check_deleted_summary_stays_deleted(app1)
    check_guidance_is_sanitised(app1)
    check_job_errors(app1)
    check_vanished_application_and_no_job(app1)
    check_role_remap()
    check_removed_role_reported(app1)
    check_roles_key(app1)
    check_shared_export_names_across_forms()
    check_unplaced_roles()
    check_skills_none_survive()
    check_user_isolation(app1)
    check_existing_database_survives(app1)
    check_delete_removes_cut(app1)
    print(f"cuts: all checks passed ({checks} checks)")


if __name__ == "__main__":
    db.init_db()
    jobs.init_queue()
    try:
        main_checks()
    finally:
        db.close_all()
        shutil.rmtree(_TMP, ignore_errors=True)
