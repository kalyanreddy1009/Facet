"""Renders the fixed resume/cover-letter templates to PDF/DOCX in memory.

The templates in templates/ are built once and treated as sacred (Section 7)
— this module only ever fills fields into them. Nothing here regenerates or
restructures a template. Renders happen in-memory (BytesIO); no temp files
are left on disk (Section 14).
"""

from datetime import date
from io import BytesIO

from docxtpl import DocxTemplate
from jinja2 import Environment, FileSystemLoader

from services import resume_templates
from services.paths import TEMPLATES_DIR

#: Autoescape on: tailored text is the person's content or the model's output,
#: and must never inject markup (an <img src=file://...> would reach WeasyPrint).
_jinja_env = Environment(loader=FileSystemLoader(str(TEMPLATES_DIR)), autoescape=True)
# Date normalisation lives in the template layer because it is a presentation
# concern — profile.json keeps whatever the user typed, and only the rendered
# document says "Mar 2021". See resume_templates.when().
_jinja_env.filters["when"] = resume_templates.when


class PdfUnavailable(RuntimeError):
    """WeasyPrint's native libraries are missing, so no PDF can be rendered."""


_PDF_MISSING = (
    "PDF export needs WeasyPrint's native libraries (GTK/Pango/Cairo), "
    "which aren't installed. On Windows the reliable way is a conda-forge "
    "env; on macOS `brew install pango`, on Linux the distro's pango/cairo "
    "packages. Everything else in Facet works without them."
)

# Set by the first failed import. Python does not cache a failure, so every
# render searched the disk for the libraries again, twice per save, at a second
# or more each. Installing them needs a restart to be picked up.
_pdf_known_missing = False


def _weasyprint_html():
    """Imported lazily so the backend boots even where WeasyPrint's native
    GTK/Pango libs aren't installed: only PDF export fails, with a clear
    error, instead of the whole app failing to start."""
    global _pdf_known_missing
    if _pdf_known_missing:
        raise PdfUnavailable(_PDF_MISSING)
    try:
        from weasyprint import HTML
    except (ImportError, OSError) as exc:
        _pdf_known_missing = True
        raise PdfUnavailable(_PDF_MISSING) from exc
    return HTML


def _summary_text(profile: dict, tailored_fields: dict) -> str:
    """The tailored summary as written. Only an absent or null key falls back
    to the profile: a summary the person emptied must stay empty."""
    summary = tailored_fields.get("tailored_summary")
    return profile.get("summary_base", "") if summary is None else summary


def build_resume_context(profile: dict, tailored_fields: dict) -> dict:
    """Merge profile.json (fixed scaffold) with tailored_fields.json (agy's
    narrow output). Name, contact, company names, titles, dates, education,
    and projects always come from profile.json — nothing downstream alters
    them (Section 3/7)."""
    role_bullets = tailored_fields.get("role_bullets", {})
    roles = []
    for role in profile.get("roles", []):
        roles.append(
            {
                "company": role.get("company", ""),
                "title": role.get("title", ""),
                "start": role.get("start", ""),
                "end": role.get("end", ""),
                "location": role.get("location", ""),
                "bullets": role_bullets.get(role["id"], role.get("bullets", [])),
            }
        )

    # Templates read `institution`; older entries carry only `school`.
    education = [
        {**entry, "institution": entry.get("institution") or entry.get("school", "")}
        for entry in profile.get("education", [])
    ]

    return {
        "name": profile.get("name", ""),
        "contact": profile.get("contact", {}),
        "summary": _summary_text(profile, tailored_fields),
        "skills": tailored_fields.get("tailored_skills_order", profile.get("skills", [])),
        "roles": roles,
        "projects": profile.get("projects", []),
        "education": education,
        "certifications": profile.get("certifications", []),
    }


def render_resume_html(context: dict, template_id: str | None = None) -> str:
    """The resume as HTML, through the same template the PDF is printed from.

    `template_id` is resolved rather than validated: an unknown or retired id
    falls back to the default. This request has already been accepted and
    queued, and failing it thirty seconds later over a stale preference would
    cost the user a cut and tell them nothing useful.
    """
    template = _jinja_env.get_template(resume_templates.resolve(template_id).html)
    return template.render(**context)


def render_resume_pdf(context: dict, template_id: str | None = None) -> bytes:
    """Render the resume through one of the seven templates."""
    HTML = _weasyprint_html()
    html_string = render_resume_html(context, template_id)
    buffer = BytesIO()
    HTML(string=html_string, base_url=str(TEMPLATES_DIR)).write_pdf(buffer)
    return buffer.getvalue()


def render_resume_docx(context: dict, template_id: str | None = None) -> bytes:
    """The same resume as an editable Word document.

    DOCX carries the template's typography — family, sizes, heading treatment —
    but not every one of its layout refinements: Word has no equivalent of a
    tinted heading band that reflows, and forcing one in would produce exactly
    the kind of shape a parser dislikes. The section order, headings and
    content are identical to the PDF, which is what an ATS reads either way.

    A template whose DOCX has not been built falls back to the shared one, so
    adding a template can never break the Word export.
    """
    chosen = resume_templates.resolve(template_id)
    path = TEMPLATES_DIR / resume_templates.TEMPLATE_DIR_NAME / chosen.docx
    if not path.exists():
        path = TEMPLATES_DIR / "resume_template.docx"
    doc = DocxTemplate(str(path))
    # docxtpl builds its own Jinja environment, so the date normaliser has to
    # be handed over explicitly — otherwise the DOCX renders "{{ role.start |
    # when }}" as an error while the PDF beside it is perfectly correct.
    doc.render(context, jinja_env=_jinja_env)
    buffer = BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def build_cover_letter_context(profile: dict, tailored_fields: dict) -> dict:
    return {
        "name": profile.get("name", ""),
        "contact": profile.get("contact", {}),
        "today": date.today().strftime("%B %d, %Y"),
        "cover_letter_body": tailored_fields.get("cover_letter_body", ""),
    }


def render_cover_letter_html(context: dict) -> str:
    return _jinja_env.get_template("cover_letter_template.html").render(**context)


def render_cover_letter_pdf(context: dict) -> bytes:
    HTML = _weasyprint_html()
    html_string = render_cover_letter_html(context)
    buffer = BytesIO()
    HTML(string=html_string, base_url=str(TEMPLATES_DIR)).write_pdf(buffer)
    return buffer.getvalue()
