"""Skills the saved cuts keep asking for that the current profile lacks.

Pure logic: `aggregate` takes the saved cut rows and the current profile and
returns the gaps. It reads each cut's `missing_and_absent` list, groups the
spellings the same way claims does, and leaves out anything the profile
supports. The router does the reading; this module does no I/O.

Kept honest by `demo()`, which asserts the grouping, the support exclusion,
the ordering, the limits and the malformed-row handling.
"""

import json
import logging

from services.claims import _Evidence, _is_supported, _skill_key

logger = logging.getLogger("facet")

MAX_GAPS = 20
MAX_APPLICATIONS_PER_GAP = 5


def _parse_missing(cut: dict) -> list[str] | None:
    """The cut's missing skills, or None when the row is malformed."""
    application_id = cut.get("application_id")
    try:
        fields = json.loads(cut.get("fields") or "")
    except (TypeError, ValueError):
        fields = None
    missing = fields.get("missing_and_absent") if isinstance(fields, dict) else None
    company, role = cut.get("company"), cut.get("role_title")
    if (
        not isinstance(missing, list)
        or not all(isinstance(term, str) for term in missing)
        or not isinstance(company, str)
        or not isinstance(role, str)
    ):
        logger.warning("[Facet] skill gaps: skipped malformed saved cut for application %s", application_id)
        return None
    return [term.strip() for term in missing if term.strip()]


def _label(spellings: dict[str, int]) -> str:
    """The most frequent spelling; on a tie, the one seen first (dict order)."""
    return max(spellings, key=lambda spelling: spellings[spelling])


def aggregate(cuts: list[dict], profile: dict | None) -> list[dict]:
    """Gaps across cuts. Each cut: application_id, company, role_title, fields (JSON text).

    A skill counts once per application. Skills the profile supports are left
    out; with no profile, nothing is left out.
    """
    evidence = _Evidence(profile) if profile is not None else None
    spellings: dict[str, dict[str, int]] = {}
    applications: dict[str, dict[int, dict]] = {}

    for cut in cuts:
        missing = _parse_missing(cut)
        if missing is None:
            continue
        application_id = cut["application_id"]
        for term in missing:
            if evidence is not None and _is_supported(term, evidence):
                continue
            key = _skill_key(term)
            counts = spellings.setdefault(key, {})
            counts[term] = counts.get(term, 0) + 1
            apps = applications.setdefault(key, {})
            apps.setdefault(application_id, {
                "id": application_id,
                "company": cut["company"],
                "role_title": cut["role_title"],
            })

    gaps = [
        {
            "skill": _label(spellings[key]),
            "count": len(applications[key]),
            "applications": sorted(applications[key].values(), key=lambda app: app["id"], reverse=True)[
                :MAX_APPLICATIONS_PER_GAP
            ],
        }
        for key in spellings
    ]
    gaps.sort(key=lambda gap: (-gap["count"], gap["skill"].casefold()))
    return gaps[:MAX_GAPS]


def demo() -> None:
    """Self-check:  backend/.venv/Scripts/python.exe -m services.skill_gaps"""

    def cut(app_id: int, skills: list[str]) -> dict:
        return {"application_id": app_id, "company": "Acme", "role_title": "Engineer",
                "fields": json.dumps({"missing_and_absent": skills})}

    spelled = aggregate([cut(1, ["kubernetes"]), cut(2, ["Kubernetes"]), cut(3, ["Kubernetes"])], None)
    assert spelled[0]["skill"] == "Kubernetes" and spelled[0]["count"] == 3, spelled

    tie = aggregate([cut(1, ["terraform"]), cut(2, ["Terraform"])], None)
    assert tie[0]["skill"] == "terraform", tie

    supported = aggregate([cut(1, ["Kubernetes", "Ansible"])], {"name": "Jo", "skills": ["Kubernetes"]})
    assert [g["skill"] for g in supported] == ["Ansible"], supported

    ordered = aggregate([cut(1, ["Zig", "rust", "Go", "Ansible"]), cut(2, ["Zig", "Ansible"])], None)
    assert [g["skill"] for g in ordered] == ["Ansible", "Zig", "Go", "rust"], ordered

    capped = aggregate([cut(i, [f"Tool{i:02d}"]) for i in range(1, 26)], None)
    assert len(capped) == MAX_GAPS, len(capped)

    many = aggregate([cut(i, ["Kubernetes"]) for i in range(1, 8)], None)
    assert many[0]["count"] == 7 and [a["id"] for a in many[0]["applications"]] == [7, 6, 5, 4, 3], many

    bad = [{"application_id": 9, "company": "A", "role_title": "B", "fields": "{broken"}]
    assert aggregate(bad, None) == []

    print("skill_gaps: all checks passed (grouping, once per application, support, order, limits, malformed rows)")


if __name__ == "__main__":
    demo()
