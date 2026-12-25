"""The cutting pipeline, end to end, with a fake AI reply.

    backend/.venv/Scripts/python.exe scripts/test_tailor_pipeline.py

run_tailor_job is driven the way the queue drives it: the AI call is replaced
by a fake that records what was staged and returns a chosen JSON reply, and
the PDF renderers are replaced by fakes so this runs without WeasyPrint. The
DOCX is rendered for real and read back out of the zip.

What is being proven:

* a missing PDF library, or a PDF renderer that breaks, never throws away a
  finished AI run; the Word file is still delivered;
* two applications at the same company never share, or overwrite, a file;
* strict mode removes invented skills and bullets from the document, from
  tailored_fields, and reports them in claim_issues;
* malformed AI output fails cleanly, leaving no row and no file behind.
"""

import asyncio
import html
import json
import os
import re
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Redirect the roots BEFORE importing anything that reads them.
_TMP = Path(tempfile.mkdtemp(prefix="facet-tailor-"))
os.environ["FACET_DATA_DIR"] = str(_TMP / "data")
os.environ["FACET_WORKSPACE_DIR"] = str(_TMP / "workspace")
os.environ["FACET_QUEUE_DB"] = str(_TMP / "data" / "queue.db")

import services.db as db  # noqa: E402
from routers import resume as resume_router, tailor, tracker  # noqa: E402
from services import docgen, jobs, paths  # noqa: E402

assert str(_TMP.resolve()) in str(paths.DB_PATH.resolve()), f"not a scratch database: {paths.DB_PATH}"
assert str(_TMP.resolve()) in str(paths.PROFILE_PATH.resolve()), f"not a scratch workspace: {paths.PROFILE_PATH}"
assert str(_TMP.resolve()) in str(jobs.QUEUE_DB.resolve()), f"not a scratch queue: {jobs.QUEUE_DB}"

checks = 0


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
    """Stands in for run_agy: records the staged inputs, returns a chosen reply."""

    def __init__(self) -> None:
        self.reply = "{}"
        self.staged: dict[str, str] = {}

    async def __call__(self, instruction: str, output_filename: str, work_dir: Path) -> str:
        self.staged = {
            p.name: p.read_text(encoding="utf-8") for p in Path(work_dir).iterdir() if p.is_file()
        }
        return self.reply


class FakePdfs:
    """Replaces the PDF renderers. `error` makes both of them raise."""

    def __init__(self) -> None:
        self.error: Exception | None = None
        self.resume_calls = 0
        self.letter_calls = 0

    def resume(self, context: dict, template_id: str | None = None) -> bytes:
        self.resume_calls += 1
        if self.error is not None:
            raise self.error
        return f"%PDF-fake resume {context['name']}".encode("utf-8")

    def letter(self, context: dict) -> bytes:
        self.letter_calls += 1
        if self.error is not None:
            raise self.error
        return b"%PDF-fake letter"


FAKE_AGY = FakeAgy()
FAKE_PDF = FakePdfs()
tailor.run_agy = FAKE_AGY
resume_router.run_agy = FAKE_AGY
tailor.render_resume_pdf = FAKE_PDF.resume
tailor.render_cover_letter_pdf = FAKE_PDF.letter


def write_profile(profile: dict) -> None:
    paths.PROFILE_PATH.parent.mkdir(parents=True, exist_ok=True)
    paths.PROFILE_PATH.write_text(json.dumps(profile, indent=2), encoding="utf-8")


def docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
    return " ".join(html.unescape(run) for run in re.findall(r"<w:t[^>]*>([^<]*)</w:t>", xml))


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


async def cut(reply: dict | str, **overrides) -> tuple[dict, dict]:
    """Run one job through the queue's own claim and execute path.
    Returns (the finished job row, the result payload)."""
    FAKE_AGY.reply = reply if isinstance(reply, str) else json.dumps(reply)
    job_id = await jobs.enqueue("tailor", payload(**overrides))
    job = await jobs._run(jobs._claim)
    await jobs._execute(job, {"tailor": tailor.run_tailor_job})
    finished = await jobs.get(job_id)
    return finished, finished["result"]


async def application(app_id: int) -> dict:
    return await db.fetch_one("SELECT * FROM applications WHERE id = ?", (app_id,))


async def application_count() -> int:
    return (await db.fetch_one("SELECT COUNT(*) AS n FROM applications"))["n"]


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


async def main() -> None:
    write_profile(PROFILE)
    FAKE_PDF.error = None
    paths.EXPORTS_DIR.mkdir(parents=True, exist_ok=True)

    # --- a: PDF library missing -------------------------------------------
    FAKE_PDF.error = docgen.PdfUnavailable("no weasyprint")
    job, result = await cut(good_reply())
    check(job["status"] == "done", f"a: job succeeds without PDFs, got {job['status']}")
    app = await application(result["application"]["id"])
    check(app["status"] == "Cut", "a: status is Cut")
    check(app["resume_path"] is None and app["cover_letter_path"] is None,
          "a: both PDF columns are NULL")
    check(app["docx_path"] and (paths.EXPORTS_DIR / app["docx_path"]).is_file(),
          "a: the DOCX file exists")
    check("Built Flask APIs on PostgreSQL" in docx_text(paths.EXPORTS_DIR / app["docx_path"]),
          "a: the DOCX opens and carries the document text")
    check("profile.json" in FAKE_AGY.staged and '"role_1"' in FAKE_AGY.staged["profile.json"],
          "a: the staged profile.json is the normalised profile")

    # --- b: PDF renderer raising a plain error ---------------------------
    FAKE_PDF.error = ValueError("renderer broke")
    job, result = await cut(good_reply(), company="Bravo")
    check(job["status"] == "done", f"b: job succeeds when a renderer raises, got {job['status']}")
    app = await application(result["application"]["id"])
    check(app["resume_path"] is None and app["cover_letter_path"] is None,
          "b: a broken renderer leaves both PDF columns NULL")
    check(app["docx_path"] and (paths.EXPORTS_DIR / app["docx_path"]).is_file(),
          "b: the DOCX is still delivered")
    FAKE_PDF.error = None

    # --- c: two roles at one company never share files --------------------
    job, first = await cut(good_reply(), company="Gamma", role_title="Engineer")
    first_app = await application(first["application"]["id"])
    first_pdf = paths.EXPORTS_DIR / first_app["resume_path"]
    first_bytes = first_pdf.read_bytes()
    job, second = await cut(good_reply(), company="Gamma", role_title="Lead Engineer")
    second_app = await application(second["application"]["id"])
    check(second_app["resume_path"] != first_app["resume_path"], "c: different resume files")
    check(second_app["docx_path"] != first_app["docx_path"], "c: different DOCX files")
    check(first_pdf.read_bytes() == first_bytes, "c: first resume bytes unchanged after second cut")
    check(first_app["resume_path"].startswith("gamma-engineer-"), "c: names carry the role")

    # --- d: re-cutting one application updates only that row -------------
    job, again = await cut(good_reply(recruiter_summary="Updated pitch."),
                           company="Gamma", role_title="Engineer",
                           application_id=first["application"]["id"])
    check(again["application"]["id"] == first["application"]["id"], "d: same row id")
    check(again["application"]["recruiter_summary"] == "Updated pitch.", "d: row is updated")
    check(await application(second["application"]["id"]) == second_app, "d: other rows untouched")

    # --- e: strict mode removes invented skill and bullet ----------------
    rust_bullet = "Increased revenue 900% using Rust"
    job, result = await cut(
        good_reply(
            matching_skills=["Python", "Rust"],
            tailored_skills_order=["Python", "Rust"],
            role_bullets={"role_1": [rust_bullet, "Built Flask APIs on PostgreSQL"]},
        ),
        company="Epsilon",
    )
    check(job["status"] == "done", f"e: strict cut succeeds, got {job['status']}")
    fields = result["tailored_fields"]
    app = await application(result["application"]["id"])
    text = docx_text(paths.EXPORTS_DIR / app["docx_path"])
    check("Rust" not in text and "900%" not in text, "e: invented skill and bullet absent from DOCX")
    check("Rust" not in json.dumps(fields), "e: invented skill absent from tailored_fields")
    check("Built Flask APIs on PostgreSQL" in text, "e: the profile's own bullet still shows")
    issues = result["claim_issues"]
    check(any(i["kind"] == "skill_removed" and i["text"] == "Rust" for i in issues),
          f"e: Rust skill reported: {issues}")
    check(any(i["kind"] == "bullet_removed" and i["text"] == rust_bullet for i in issues),
          "e: invented bullet reported")

    # --- f: inferred-adjacent mode keeps the inferred skill --------------
    job, result = await cut(
        good_reply(
            inferred_skills=["Terraform"],
            tailored_skills_order=["Python", "Terraform"],
        ),
        company="Zeta",
        truthfulness_mode="inferred_adjacent",
    )
    app = await application(result["application"]["id"])
    check("Terraform" in docx_text(paths.EXPORTS_DIR / app["docx_path"]),
          "f: inferred skill appears in the DOCX")

    # --- g: education stored under "school" reaches the DOCX -------------
    job, result = await cut(good_reply(), company="Eta")
    app = await application(result["application"]["id"])
    check("Riverside University" in docx_text(paths.EXPORTS_DIR / app["docx_path"]),
          "g: school name reaches the DOCX")

    # --- h: malformed AI output --------------------------------------------
    rows_before, files_before = await application_count(), export_names()
    job, result = await cut(good_reply(role_bullets=None), company="Theta")
    check(job["status"] == "done", "h: null role_bullets still cuts")
    rows_after_null = await application_count()
    check(rows_after_null == rows_before + 1, "h: the successful cut writes one row")

    # The worker records an AgyError as a failed job, so the stored error is
    # what says it failed cleanly.
    for label, reply, message in (
        ("wrong types", {"tailored_summary": 42, "role_bullets": {"role_1": "text"}},
         "AI engine returned an incomplete result"),
        ("a JSON list", ["not", "an", "object"],
         "AI engine returned malformed JSON"),
        ("non-JSON text", "Sorry, I could not do that.",
         "AI engine returned malformed JSON"),
    ):
        rows_before, files_before = await application_count(), export_names()
        failed, _ = await cut(reply, company="Iota")
        check(failed["status"] == "failed", f"h: {label} must fail, got {failed['status']}")
        check(failed["error"].startswith(message), f"h: {label} error is {failed['error']!r}")
        check(await application_count() == rows_before, f"h: {label} leaves no application row")
        check(export_names() == files_before, f"h: {label} leaves no export file")

    # --- i: non-Latin company and role -----------------------------------
    job, result = await cut(good_reply(), company="株式会社", role_title="エンジニア")
    app = await application(result["application"]["id"])
    check(app["resume_path"].startswith("application-"), f"i: name is {app['resume_path']}")
    check(app["docx_path"].startswith("application-"), "i: DOCX name is ASCII fallback")

    # --- j: end to end through the queue, result stored as JSON -----------
    job, result = await cut(good_reply(), company="Kappa")
    check(job["status"] == "done", "j: queued job is done")
    check(isinstance(result, dict) and "claim_issues" in result, "j: result carries claim_issues")
    stored = json.loads(json.dumps(result))
    check(stored["claim_issues"] == [], "j: a clean reply reports no issues")

    # --- k: the served download carries no token --------------------------
    job, result = await cut(good_reply(), company="Acme", role_title="Engineer")
    app_id = result["application"]["id"]
    resume = await tracker.get_resume_file(app_id)
    docx = await tracker.get_docx_file(app_id)
    resume_name = re.search(r'filename="([^"]+)"', resume.headers["content-disposition"]).group(1)
    docx_name = re.search(r'filename="([^"]+)"', docx.headers["content-disposition"]).group(1)
    check(resume_name == "acme-engineer.pdf", f"k: resume served as {resume_name}")
    check(docx_name == "acme-engineer.docx", f"k: DOCX served as {docx_name}")
    check(re.search(r"-[0-9a-f]{8}", resume_name + docx_name) is None, "k: no token in download names")

    # --- l: missing cover letter keeps the resume -------------------------
    FAKE_PDF.letter_calls = 0
    job, result = await cut(good_reply(cover_letter_body=""), company="Lambda")
    app = await application(result["application"]["id"])
    check(app["resume_path"] is not None, "l: resume still rendered")
    check(app["cover_letter_path"] is None, "l: cover letter path is NULL")
    check(FAKE_PDF.letter_calls == 0, "l: no cover letter PDF is rendered without a body")

    # --- m: no tailored summary falls back to the profile's summary -------
    reply = good_reply()
    del reply["tailored_summary"]
    job, result = await cut(reply, company="Mu")
    app = await application(result["application"]["id"])
    check("Backend engineer." in docx_text(paths.EXPORTS_DIR / app["docx_path"]),
          "m: profile summary_base is used when the AI gives no summary")

    # --- n: a write that fails midway leaves nothing behind ---------------
    original_write = tailor._write_new
    writes = {"count": 0}

    def failing_write(name: str, data: bytes) -> str:
        writes["count"] += 1
        if writes["count"] == 2:
            (paths.EXPORTS_DIR / name).write_bytes(b"partial")
            raise OSError("disk full")
        return original_write(name, data)

    files_before, rows_before = export_names(), await application_count()
    tailor._write_new = failing_write
    try:
        failed, _ = await cut(good_reply(), company="Nu")
    finally:
        tailor._write_new = original_write
    check(failed["status"] == "failed", f"n: failed write fails the job, got {failed['status']}")
    check(export_names() == files_before, f"n: export directory unchanged: {export_names() - files_before}")
    check(await application_count() == rows_before, "n: no application row after a failed write")

    # --- o: a failed row save leaves no files behind ----------------------
    original_atomic = db.execute_atomic

    async def failing_save(statements):
        raise RuntimeError("database locked")

    files_before, rows_before = export_names(), await application_count()
    db.execute_atomic = failing_save
    try:
        failed, _ = await cut(good_reply(), company="Xi")
    finally:
        db.execute_atomic = original_atomic
    check(failed["status"] == "failed", f"o: failed row save fails the job, got {failed['status']}")
    check(export_names() == files_before, f"o: export directory unchanged: {export_names() - files_before}")
    check(await application_count() == rows_before, "o: no application row after a failed save")

    # --- p: a re-cut while PDFs are unavailable clears the stale columns --
    job, first = await cut(good_reply(), company="Omicron", role_title="Engineer")
    first_id = first["application"]["id"]
    first_row = await application(first_id)
    check(first_row["resume_path"] and first_row["cover_letter_path"],
          "p: the first cut has both PDFs")
    FAKE_PDF.error = docgen.PdfUnavailable("no weasyprint")
    job, again = await cut(good_reply(), company="Omicron", role_title="Engineer",
                           application_id=first_id)
    FAKE_PDF.error = None
    row = await application(first_id)
    check(again["application"]["id"] == first_id, "p: same row updated")
    check(row["resume_path"] is None and row["cover_letter_path"] is None,
          "p: stale PDF columns become NULL")
    check(row["docx_path"] != first_row["docx_path"], "p: the DOCX path changes")

    # --- q: strict mode removes inferred-only and absent bullets ----------
    job, result = await cut(
        good_reply(
            inferred_skills=["Terraform"],
            missing_and_absent=["Java"],
            role_bullets={"role_1": ["Built Terraform modules", "Built Java-based services",
                                     "Built Flask APIs on PostgreSQL"]},
        ),
        company="Pi",
    )
    app = await application(result["application"]["id"])
    text = docx_text(paths.EXPORTS_DIR / app["docx_path"])
    check("Built Terraform modules" not in text, "q: inferred-only bullet absent from DOCX")
    check("Built Java-based services" not in text, "q: absent-term bullet absent from DOCX")
    removed = {i["text"] for i in result["claim_issues"] if i["kind"] == "bullet_removed"}
    check({"Built Terraform modules", "Built Java-based services"} <= removed,
          f"q: both bullets reported: {removed}")

    # --- t: agy hints never carry raw stderr or lock text ------------------
    from services import agy_runner

    leaky = agy_runner.no_output_error(b"SECRET stderr at C:/Users/someone/private")
    check("SECRET" not in leaky.hint and "someone" not in leaky.hint,
          f"t: no-output hint carries no raw stderr: {leaky.hint!r}")
    busy = agy_runner.busy_error(TimeoutError("lock held by /home/someone/secret"))
    check("someone" not in busy.hint and "secret" not in busy.hint,
          f"t: busy hint carries no lock text: {busy.hint!r}")

    # --- s: the job result names the saved facet -------------------------
    job, saved = await cut(good_reply(), company="Sigma", role_title="Engineer")
    check(saved["version"] == 1 and saved["resume_template"] == "chicago",
          "s: the result carries the version and the template")
    check([role["id"] for role in saved["roles"]] == ["role_1", "role_2"],
          "s: the result carries the profile's roles")
    saved_id = saved["application"]["id"]
    await db.execute("UPDATE applications SET status = 'Set' WHERE id = ?", (saved_id,))
    job, again = await cut(good_reply(), application_id=saved_id)
    check(again["version"] == 2, "s: a re-cut bumps the version")
    check((await application(saved_id))["status"] == "Set", "s: a re-cut never moves a Set application back")

    # --- r: a bad extraction never replaces a good profile ----------------
    paths.MASTER_RESUME_PATH.write_text("# Jordan Example", encoding="utf-8")
    good_profile = paths.PROFILE_PATH.read_bytes()
    for reply in ([], {"name": "A"}, {"name": "A", "roles": "oops", "skills": ["Python"]}):
        FAKE_AGY.reply = json.dumps(reply)
        job_id = await jobs.enqueue("extract_profile", {})
        job = await jobs._run(jobs._claim)
        await jobs._execute(job, {"extract_profile": resume_router.run_extract_profile_job})
        finished = await jobs.get(job_id)
        check(finished["status"] == "failed", f"r: extraction {reply!r} must fail")
        check("profile was kept" in finished["error"], f"r: says the profile was kept: {finished['error']!r}")
        check(paths.PROFILE_PATH.read_bytes() == good_profile, f"r: profile survives {reply!r}")

    print(f"tailor pipeline: all checks passed ({checks} checks: "
          "PDF fallback, file isolation, strict claims, inferred mode, "
          "malformed output, names, queue, downloads)")


if __name__ == "__main__":
    db.init_db()
    jobs.init_queue()
    write_profile(PROFILE)
    asyncio.run(main())
    shutil.rmtree(_TMP, ignore_errors=True)
