"""The Cutting Pipeline — tailoring (Sections 5-6)."""

import asyncio
import json
import logging
import re
import secrets
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from services import claims, cut_store, db, jobs, profile_schema, resume_templates, settings_store
from services.agy_runner import (
    cleanup_job_dir,
    parse_json_output,
    prepare_job_dir,
    run_agy,
)
from services.docgen import (
    PdfUnavailable,
    build_cover_letter_context,
    build_resume_context,
    render_cover_letter_pdf,
    render_resume_docx,
    render_resume_pdf,
)
from services.jobs import JobError
from services.matching import keyword_overlap_score
from services import paths

router = APIRouter()
logger = logging.getLogger("facet.tailor")

JD_MAX_CHARS = 15000
EXPORT_STEM_MAX_CHARS = 60
WEAK_MATCH_THRESHOLD = 0.15
DELETED_MESSAGE = "This application was deleted before the job finished"

TAILOR_SCHEMA = """{
  "match_score": 0-100,
  "matching_skills": ["..."],
  "inferred_skills": ["..."],
  "missing_but_true": ["..."],
  "missing_and_absent": ["..."],
  "tailored_summary": "...",
  "tailored_skills_order": ["..."],
  "role_bullets": { "role_1": ["...", "..."] },
  "cover_letter_body": "...",
  "recruiter_summary": "..."
}"""


class TailorRequest(BaseModel):
    company: str
    role_title: str
    job_description: str
    truthfulness_mode: Literal["strict", "inferred_adjacent"] = "strict"
    target_role: Optional[str] = None
    job_url: Optional[str] = None
    application_id: Optional[int] = None
    #: Which of the seven resume templates to render. Omitted means "whatever
    #: was used last", which is resolved at enqueue time rather than at render
    #: time so the queued job records the decision that was actually on screen.
    resume_template: Optional[str] = None


def _remembered_template() -> str:
    """The template the last cut used. Falls back to the default if settings
    are unreadable — a corrupt preferences file must not cost someone a cut."""
    try:
        return settings_store.load_settings().get("resume_template") or resume_templates.DEFAULT_ID
    except Exception:
        return resume_templates.DEFAULT_ID


def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def build_instruction(mode: str) -> str:
    mode_label = "Strict mode" if mode == "strict" else "Inferred-adjacent mode"
    return f"""Read `RULES.md`, `profile.json`, and `job_description.md`, all in the current directory.

You are running in **{mode_label}** — follow exactly that mode's rules from RULES.md and no other mode's rules.

Write a JSON file `tailored_fields.json` with this exact schema:
{TAILOR_SCHEMA}

- `role_bullets` keys must match profile.json's role `id`s exactly — one entry per role.
- `inferred_skills` must be an empty array if you are in strict mode.
- `matching_skills`: things the job description asks for that the candidate's profile genuinely supports (explicitly, in strict mode).
- `missing_but_true`: things the job description asks for that the candidate's profile DOES support, but which didn't make it into `matching_skills`/bullets for some reason — i.e. true and relevant, just not already surfaced elsewhere in your output. Do not put things here that the job description never asked for.
- `missing_and_absent`: things the job description asks for that the candidate's profile does NOT support at all. This is the only place unsupported requirements may appear — never in the resume or cover letter.
- `tailored_skills_order`: the actual skills list that will appear on the resume. In strict mode, this is `matching_skills` reordered/curated for relevance. In inferred-adjacent mode, this MAY also include entries from `inferred_skills` — the person has opted into that mode and will review before sending, so the resume itself should reflect the inference, not just report it internally.
- Do not reproduce name, contact, company names, titles, dates, education, or projects in your output — those come from profile.json directly and are never part of tailored_fields.json.
- `cover_letter_body` is 2-4 short paragraphs, plain text (blank line between paragraphs), no salutation or signoff — those are handled by the fixed letter template.
- `recruiter_summary` is 2-3 sentences, a ready-made pitch for a recruiter email.
"""


@router.post("/api/tailor", status_code=202)
async def tailor(body: TailorRequest):
    """Queue a cut and return immediately.

    Validation that can be answered without agy stays here, so a bad request
    still gets an instant 400 rather than a job that fails 30 seconds later.
    Everything past that point is a job: agy takes up to 300 seconds, which
    no proxy will hold a request open for (Cloudflare's free tier cuts at
    100s, nginx defaults to 60), and a queued cut survives the tab closing.
    """
    if not body.job_description.strip():
        raise HTTPException(status_code=400, detail="Job description is empty")
    if len(body.job_description) > JD_MAX_CHARS:
        raise HTTPException(
            status_code=400,
            detail=f"Job description exceeds the {JD_MAX_CHARS} character cap",
        )
    if not paths.PROFILE_PATH.exists():
        raise HTTPException(status_code=404, detail="No profile yet - import a resume first")
    # Checked here, not in the worker: a cut for an application that is gone
    # would otherwise fail thirty seconds later with nothing useful to say.
    if body.application_id and not await db.fetch_one(
        "SELECT id FROM applications WHERE id = ?", (body.application_id,)
    ):
        raise HTTPException(status_code=404, detail="Application not found")

    # Resolve the template here, not in the worker. The user picked it in this
    # request; if they change the default a minute later while this job is
    # still queued, the resume they are waiting for should be the one they
    # asked for, not the one they asked for next.
    chosen = resume_templates.resolve(body.resume_template or _remembered_template())
    payload = body.model_dump()
    payload["resume_template"] = chosen.id
    # Remembered for next time, so the picker opens where they left it.
    if chosen.id != _remembered_template():
        settings_store.save_settings({"resume_template": chosen.id})

    job_id = await jobs.enqueue("tailor", payload)
    return {"job_id": job_id}


def export_stem(company: str, role_title: str) -> str:
    """The base name of every file one cut writes: a readable slug, then a
    random token. The token is what keeps two roles at one company apart; the
    old `acme.pdf` was shared by all of them, so the second cut overwrote the
    first application's resume."""
    slug = _slugify(f"{company} {role_title}")[:EXPORT_STEM_MAX_CHARS].rstrip("-")
    return f"{slug or 'application'}-{secrets.token_hex(4)}"


def load_profile() -> dict:
    try:
        return profile_schema.load_profile()
    except (profile_schema.ProfileInvalid, json.JSONDecodeError) as exc:
        raise JobError(
            "Your profile file can't be read. Save your Stone again to rebuild it."
        ) from exc


def roles_of(profile: dict) -> list[dict]:
    """The roles a resume is built from, as the editor lists them."""
    return [
        {"id": role["id"], "title": role.get("title", ""), "company": role.get("company", "")}
        for role in profile.get("roles", [])
    ]


def _render_pdf(render, *args, strict: bool) -> bytes | None:
    """One PDF, or None. A missing PDF library must not throw away a finished
    AI run: the Word file is still delivered. A broken renderer does the same
    for a cut, but a person's edit is refused (strict) rather than saved
    without the file they asked to be rendered."""
    try:
        return render(*args)
    except PdfUnavailable as exc:
        logger.warning("[Facet] PDF skipped, PDF support unavailable: %s", exc)
    except Exception:
        if strict:
            raise
        logger.exception("[Facet] PDF render failed; delivering the Word file only")
    return None


def render_documents(
    profile: dict, fields: dict, template_id: str | None, *, strict: bool = False
) -> tuple[bytes, bytes | None, bytes | None]:
    """Render every document before anything is written, so a failure leaves
    no file behind. The DOCX is required; the PDFs are best effort, except
    under `strict`, where only a missing PDF library is tolerated."""
    resume_context = build_resume_context(profile, fields)
    docx_bytes = render_resume_docx(resume_context, template_id)
    resume_pdf = _render_pdf(render_resume_pdf, resume_context, template_id, strict=strict)
    letter_pdf = None
    if fields["cover_letter_body"]:
        letter_context = build_cover_letter_context(profile, fields)
        letter_pdf = _render_pdf(render_cover_letter_pdf, letter_context, strict=strict)
    return docx_bytes, resume_pdf, letter_pdf


def render_and_write(
    stem: str, profile: dict, fields: dict, template_id: str | None, *, strict: bool = False
) -> dict:
    """Render and write one set of exports. Blocking: callers run it with
    asyncio.to_thread, never on the event loop."""
    docx_bytes, resume_pdf, letter_pdf = render_documents(
        profile, fields, template_id, strict=strict
    )
    return write_exports(stem, docx_bytes, resume_pdf, letter_pdf)


def _write_new(name: str, data: bytes) -> str:
    """Create one export. Exclusive create: a name is never overwritten, so an
    earlier application's files are untouched. Retention sweeps the unused ones."""
    with open(paths.EXPORTS_DIR / name, "xb") as handle:
        handle.write(data)
    return name


def remove_files(names) -> None:
    """Remove files this run created after a failure. A removal that itself
    fails is logged, so the original error is the one that propagates."""
    for name in names:
        if name is None:
            continue
        try:
            (paths.EXPORTS_DIR / name).unlink(missing_ok=True)
        except OSError:
            logger.exception("[Facet] could not remove partial export %s", name)


def write_exports(
    stem: str, docx_bytes: bytes, resume_pdf: bytes | None, letter_pdf: bytes | None
) -> dict:
    """Write only what was rendered. The returned names are None for the rest,
    which clears the matching column on a re-cut. If any write fails, every
    file this run created is removed; a name that already existed (the
    FileExistsError case) belongs to someone else and is left alone."""
    paths.EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    plan = (
        ("docx_path", f"{stem}.docx", docx_bytes),
        ("resume_path", f"{stem}.pdf", resume_pdf),
        ("cover_letter_path", f"{stem}-cover-letter.pdf", letter_pdf),
    )
    names: dict = {column: None for column, _, _ in plan}
    created: list[str] = []
    attempted: str | None = None
    try:
        for column, name, data in plan:
            if data is None:
                continue
            attempted = name
            _write_new(name, data)
            created.append(name)
            names[column] = name
    except Exception as exc:
        doomed = created if isinstance(exc, FileExistsError) else created + [attempted]
        remove_files(doomed)
        raise
    return names


async def run_cut_agent(
    job: dict,
    job_description: str,
    profile: dict,
    instruction: str,
    extra_files: dict[str, str] | None = None,
) -> str:
    """Stage this job's inputs and run agy. profile.json is the normalised
    profile, so the role ids the AI sees are the ids validated afterwards."""
    job_dir = prepare_job_dir(
        job["id"],
        {
            "job_description.md": job_description,
            "profile.json": json.dumps(profile, indent=2, ensure_ascii=False),
            **(extra_files or {}),
        },
        copy_from_workspace=("RULES.md",),
    )
    try:
        return await run_agy(instruction, "tailored_fields.json", job_dir)
    finally:
        cleanup_job_dir(job["id"])


def shape_fields(output: str, profile: dict, mode: str) -> tuple[dict, list[dict]]:
    """The AI's reply, validated against the profile's role ids and with every
    unsupported claim removed. Returns (fields, claim_issues). An empty summary
    is the profile's own summary, so the stored text is what the document says."""
    role_ids = [role["id"] for role in profile["roles"]]
    fields = claims.validate_fields(parse_json_output(output), role_ids)
    if not fields["tailored_summary"]:
        fields["tailored_summary"] = profile.get("summary_base", "")
    return claims.enforce(fields, profile, mode)


def _is_weak_match(profile: dict, job_description: str) -> bool:
    """Local pre-check, no agy call (Section 5 step 1) — never blocks the
    run, just tells the person it looks like a weak match."""
    keywords = profile.get("keywords", []) + profile.get("skills", [])
    return keyword_overlap_score(job_description, keywords) < WEAK_MATCH_THRESHOLD


def _application_statement(body: TailorRequest, row_fields: dict) -> tuple[str, tuple]:
    """Insert a new application, or update the one being re-cut. A re-cut moves
    the status to Cut only from Saved, so a later status is never moved back."""
    if body.application_id:
        set_clause = ", ".join(f"{k} = ?" for k in row_fields)
        return (
            f"UPDATE applications SET {set_clause}, "
            "status = CASE WHEN status = 'Saved' THEN 'Cut' ELSE status END, "
            "updated_at = datetime('now') WHERE id = ?",
            (*row_fields.values(), body.application_id),
        )
    return (
        """INSERT INTO applications
           (company, role_title, target_role, job_description, ats_score,
            resume_path, docx_path, cover_letter_path, recruiter_summary,
            job_url, status)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Cut')""",
        (
            row_fields["company"],
            row_fields["role_title"],
            row_fields["target_role"],
            row_fields["job_description"],
            row_fields["ats_score"],
            row_fields["resume_path"],
            row_fields["docx_path"],
            row_fields["cover_letter_path"],
            row_fields["recruiter_summary"],
            row_fields["job_url"],
        ),
    )


async def _application_gone(application_id: int) -> bool:
    return await db.fetch_one("SELECT id FROM applications WHERE id = ?", (application_id,)) is None


async def _record_cut(
    body: TailorRequest,
    fields: dict,
    names: dict,
    claim_issues: list,
    weak_match: bool,
    template_id: str,
    role_snapshot: dict,
) -> tuple[dict, dict]:
    """Write the application row and its cut in one transaction, and return
    both as stored. Stored names are bare filenames, resolved against
    paths.EXPORTS_DIR when served: an absolute path pins a row to one machine's
    directory layout, which breaks the moment an instance's data directory
    moves. Rows written before this change hold absolute paths and still
    resolve; see tracker.resolve_export."""
    row_fields = dict(
        company=body.company,
        role_title=body.role_title,
        target_role=body.target_role,
        job_description=body.job_description,
        ats_score=fields.get("match_score"),
        **names,
        recruiter_summary=fields.get("recruiter_summary"),
        job_url=body.job_url,
    )
    try:
        # A new application's id is the INSERT's lastrowid; the cut row finds
        # it through last_insert_rowid() in the same transaction.
        application_id = body.application_id or None
        cut_sql = cut_store.upsert_statement(
            application_id, fields, claim_issues, body.truthfulness_mode, template_id,
            weak_match, role_snapshot,
        )
        ids = await db.execute_atomic([_application_statement(body, row_fields), cut_sql])
        application_id = application_id or ids[0]
    except Exception as exc:
        remove_files(names.values())
        if body.application_id and await _application_gone(body.application_id):
            raise JobError(DELETED_MESSAGE) from exc
        raise
    application = await db.fetch_one("SELECT * FROM applications WHERE id = ?", (application_id,))
    cut = await cut_store.load(application_id)
    return application, cut


async def run_tailor_job(job: dict) -> dict:
    """The cutting pipeline, run by the queue worker.

    Returns exactly what POST /api/tailor used to return, so the frontend
    reads a finished job's `result` the same way it used to read the
    response body, plus `claim_issues` (every claim removed for not being in
    the profile), `version`, `resume_template` and `roles`.
    """
    body = TailorRequest(**job["payload"])
    profile = load_profile()

    weak_match = _is_weak_match(profile, body.job_description)

    # Inputs are staged per job, in a directory holding nothing else. The old
    # code wrote job_description.md into the shared workspace *before* taking
    # the agy lock, so a second request could overwrite it while the first
    # run was still reading — producing a resume tailored to the wrong job,
    # silently. See prepare_job_dir.
    output = await run_cut_agent(
        job, body.job_description, profile, build_instruction(body.truthfulness_mode)
    )
    fields, claim_issues = shape_fields(output, profile, body.truthfulness_mode)

    stem = export_stem(body.company, body.role_title)
    template_id = resume_templates.resolve(body.resume_template).id
    names = await asyncio.to_thread(render_and_write, stem, profile, fields, template_id)
    application, cut = await _record_cut(
        body, fields, names, claim_issues, weak_match, template_id,
        cut_store.roles_snapshot(profile),
    )

    return {
        "weak_match": weak_match,
        "truthfulness_mode": body.truthfulness_mode,
        "tailored_fields": fields,
        "claim_issues": claim_issues,
        "application": application,
        "version": cut["version"],
        "resume_template": cut["resume_template"],
        "roles": roles_of(profile),
    }
