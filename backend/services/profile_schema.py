"""The shape of profile.json, enforced at the boundary (Section 3).

profile.json is written by an AI extraction and read by every resume
renderer. Two things went wrong when it was trusted as-is: education arrived
as `school` while the templates read `institution`, so school names vanished
from the resume; and a malformed extraction (not an object, or an object with
nothing in it) overwrote a good profile on disk.

`normalize_profile` is the one place that decides what a profile looks like.
It never mutates its input, keeps keys it does not know about, and refuses
outright when nothing was extracted, so the caller can keep the previous
profile instead of replacing it with an empty one.
"""

import copy
import json
from pathlib import Path

from services import paths


class ProfileInvalid(ValueError):
    """The data is not a profile worth keeping. The message says why."""


def _text(value: object) -> str:
    """None or missing is blank; numbers and other scalars are written out."""
    if value is None:
        return ""
    return str(value)


def _strings(value: object) -> list[str]:
    """Non-blank strings only, stripped. A wrong-typed value is an empty list."""
    if not isinstance(value, list):
        return []
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]


def _is_empty(value: object) -> bool:
    return value is None or value in ("", [], {})


def _blank_only(value: object) -> bool:
    """A list whose items are all blank strings counts as empty, not malformed."""
    return isinstance(value, list) and all(
        isinstance(item, str) and not item.strip() for item in value
    )


def _terms(value: object) -> list[str]:
    """Skill-like terms from the shapes an extraction produces: a flat list, a
    list of {"name": ...} objects, a dict of lists, or a dict of strings.
    Anything else yields no terms."""
    if isinstance(value, dict):
        items: list = []
        for group in value.values():
            if isinstance(group, list):
                items.extend(group)
            elif isinstance(group, str):
                items.append(group)
    elif isinstance(value, list):
        items = value
    else:
        return []

    terms = []
    for item in items:
        if isinstance(item, dict):
            item = item.get("name")
        if isinstance(item, str) and item.strip():
            terms.append(item.strip())
    return _dedupe(terms)


def _dedupe(terms: list[str]) -> list[str]:
    """Case-insensitive, keeping the first spelling seen."""
    seen: set[str] = set()
    unique = []
    for term in terms:
        key = term.lower()
        if key not in seen:
            seen.add(key)
            unique.append(term)
    return unique


def _skill_field(value: object, field: str) -> list[str]:
    """`skills`: refuses a value that is present but cannot yield any term."""
    if _is_empty(value) or _blank_only(value):
        return []
    if not isinstance(value, (list, dict)):
        raise ProfileInvalid(f"'{field}' is a {type(value).__name__}, not a list")
    terms = _terms(value)
    if not terms:
        raise ProfileInvalid(f"'{field}' has no usable entries")
    return terms


def _dicts(value: object) -> list[dict]:
    if not isinstance(value, list):
        return []
    return [dict(item) for item in value if isinstance(item, dict)]


def _contact(value: object) -> dict:
    if not isinstance(value, dict):
        return {}
    return {key: item for key, item in value.items() if item is not None}


def _role_ids(roles: list[dict]) -> list[str]:
    """Keep each role's own id when it is non-blank and unique; otherwise give
    it the first free `role_N`, starting from its 1-based position."""
    kept: set[str] = set()
    own: list[str | None] = []
    for role in roles:
        candidate = role.get("id")
        candidate = candidate.strip() if isinstance(candidate, str) else ""
        if candidate and candidate not in kept:
            kept.add(candidate)
            own.append(candidate)
        else:
            own.append(None)

    ids = []
    for position, given in enumerate(own, start=1):
        if given is not None:
            ids.append(given)
            continue
        number = position
        while f"role_{number}" in kept:
            number += 1
        kept.add(f"role_{number}")
        ids.append(f"role_{number}")
    return ids


def _roles(value: object) -> list[dict]:
    if _is_empty(value) or _blank_only(value):
        return []
    if not isinstance(value, list):
        raise ProfileInvalid(f"'roles' is a {type(value).__name__}, not a list")
    # A role with no employer, title or bullets says nothing; `[{}]` is not a role.
    roles = [
        role for role in _dicts(value)
        if _text(role.get("company")).strip() or _text(role.get("title")).strip()
        or _strings(role.get("bullets"))
    ]
    if not roles:
        raise ProfileInvalid("'roles' has no usable entries")
    ids = _role_ids(roles)
    for role, role_id in zip(roles, ids):
        role["id"] = role_id
        for field in ("company", "title", "start", "end", "location"):
            role[field] = _text(role.get(field))
        bullets = role.get("bullets")
        role["bullets"] = _strings(bullets)
    return roles


def _education(value: object) -> list[dict]:
    entries = _dicts(value)
    for entry in entries:
        entry["institution"] = _text(entry.get("institution") or entry.get("school"))
        entry["degree"] = _text(entry.get("degree"))
        entry["year"] = _text(entry.get("year"))
    return entries


def _certifications(value: object) -> list:
    if not isinstance(value, list):
        return []
    kept = []
    for item in value:
        if isinstance(item, dict):
            kept.append(dict(item))
        elif isinstance(item, str) and item.strip():
            kept.append(item.strip())
    return kept


def normalize_profile(raw: object) -> dict:
    """Return a new, well-formed profile dict built from `raw`.

    Raises ProfileInvalid when `raw` is not an object, or when it has no name,
    no roles and no skills once normalised - that means nothing was extracted.
    """
    if not isinstance(raw, dict):
        raise ProfileInvalid(
            f"the output is a {type(raw).__name__}, not a JSON object"
        )

    profile = copy.deepcopy(raw)
    profile["name"] = _text(raw.get("name")).strip()
    profile["contact"] = _contact(raw.get("contact"))
    profile["summary_base"] = _text(raw.get("summary_base"))
    profile["skills"] = _skill_field(raw.get("skills"), "skills")
    profile["keywords"] = _terms(raw.get("keywords"))
    profile["roles"] = _roles(raw.get("roles"))
    profile["projects"] = _dicts(raw.get("projects"))
    profile["certifications"] = _certifications(raw.get("certifications"))
    profile["education"] = _education(raw.get("education"))

    if not profile["roles"] and not profile["skills"]:
        raise ProfileInvalid("no roles or skills were found in it")
    return profile


def load_profile() -> dict:
    """Read this user's profile.json and normalise it.

    FileNotFoundError and json.JSONDecodeError propagate, as does ProfileInvalid.
    """
    text = paths.PROFILE_PATH.read_text(encoding="utf-8")
    return normalize_profile(json.loads(text))


def demo() -> None:
    """Self-check:  backend/.venv/bin/python -m services.profile_schema"""
    import tempfile

    _demo_rules()
    _demo_shapes()

    root = Path(tempfile.mkdtemp())
    original_workspace = paths.WORKSPACE_DIR
    paths.WORKSPACE_DIR = root
    try:
        _demo_load(root)
    finally:
        paths.WORKSPACE_DIR = original_workspace

    print("profile_schema: all checks passed (type rules, education, role ids, refusals, load)")


def _demo_rules() -> None:
    # Refusals: nothing usable was extracted.
    for junk in ([], "text", None, 3):
        try:
            normalize_profile(junk)
        except ProfileInvalid:
            pass
        else:
            raise AssertionError(f"accepted non-object {junk!r}")
    try:
        normalize_profile({"name": "  ", "roles": [], "skills": ["", "  "]})
    except ProfileInvalid:
        pass
    else:
        raise AssertionError("accepted an empty profile")

    # Missing and None fields get safe defaults; unknown keys survive.
    bare = normalize_profile({"name": "Ada", "skills": ["Go"], "extra": {"k": 1}})
    assert bare["summary_base"] == "" and bare["contact"] == {}
    assert bare["skills"] == ["Go"] and bare["roles"] == [] and bare["education"] == []
    assert bare["extra"] == {"k": 1}, "unknown top-level keys are preserved"

    # A wrong-typed keyword list becomes empty; string items are cleaned.
    typed = normalize_profile({"name": "Ada", "skills": ["Go"], "keywords": [" SQL ", None, "", 4]})
    assert typed["keywords"] == ["SQL"]
    assert normalize_profile({"name": "Ada", "skills": ["Go"], "keywords": 7})["keywords"] == []

    # Contact drops None values only.
    contact = normalize_profile({"name": "Ada", "skills": ["Go"], "contact": {"email": "a@b.c", "phone": None}})
    assert contact["contact"] == {"email": "a@b.c"}

    # Education: school becomes institution, and degree/year stringify.
    edu = normalize_profile({"name": "Ada", "skills": ["Go"], "education": [
        {"school": "MIT", "degree": "BSc", "year": 2014},
        {"institution": "Oxford", "school": "ignored", "degree": None},
        "not a dict",
    ]})
    assert edu["education"][0] == {"school": "MIT", "institution": "MIT", "degree": "BSc", "year": "2014"}
    assert edu["education"][1]["institution"] == "Oxford"
    assert edu["education"][1]["degree"] == "" and len(edu["education"]) == 2

    # Roles: id kept when unique, reassigned from position otherwise.
    roles = normalize_profile({"name": "Ada", "roles": [
        {"id": "role_2", "company": "A", "start": 2019, "bullets": [" x ", "", 5]},
        {"company": "B", "title": "T", "location": None},
        {"id": "role_2", "company": "C"},
        "not a dict",
    ]})["roles"]
    assert [r["id"] for r in roles] == ["role_2", "role_3", "role_4"], [r["id"] for r in roles]
    assert roles[0]["start"] == "2019" and roles[0]["bullets"] == ["x"]
    assert roles[1]["location"] == "" and roles[1]["end"] == ""

    # Projects and certifications keep only what they can hold.
    misc = normalize_profile({"name": "Ada", "skills": ["Go"], "projects": [{"name": "p"}, "x"],
                              "certifications": ["  AWS  ", {"name": "GCP"}, 7, ""]})
    assert misc["projects"] == [{"name": "p"}]
    assert misc["certifications"] == ["AWS", {"name": "GCP"}]

    # The input is never mutated.
    source = {"name": "Ada", "skills": [" a "], "roles": [{"company": "X"}]}
    normalize_profile(source)
    assert source == {"name": "Ada", "skills": [" a "], "roles": [{"company": "X"}]}


def _demo_shapes() -> None:
    # Alternative skill shapes are read, not silently emptied.
    grouped = normalize_profile({"name": "Ada", "skills": {"Languages": ["Python"], "Tools": ["Docker"]}})
    assert grouped["skills"] == ["Python", "Docker"], grouped["skills"]
    flat = normalize_profile({"name": "Ada", "skills": {"Lang": "Python", "Tool": "Docker"}})
    assert flat["skills"] == ["Python", "Docker"], flat["skills"]
    named = normalize_profile({"name": "Ada", "skills": ["Go"], "keywords": [{"name": "Go"}, {"name": " "}, {"x": 1}]})
    assert named["keywords"] == ["Go"], named["keywords"]
    grouped_kw = normalize_profile({"name": "Ada", "skills": ["Go"], "keywords": {"Cloud": ["AWS", "aws"]}})
    assert grouped_kw["keywords"] == ["AWS"], grouped_kw["keywords"]

    # Case-insensitive duplicates are dropped, keeping the first spelling.
    dupes = normalize_profile({"name": "Ada", "skills": ["Python", "python ", "PYTHON", "Go"]})
    assert dupes["skills"] == ["Python", "Go"], dupes["skills"]

    # Malformed roles or skills are refused, and the message names the field.
    for field, bad in (
        ("skills", "oops"), ("skills", 42), ("skills", [1, 2]),
        ("roles", ["text"]), ("roles", "oops"), ("roles", 42),
    ):
        base = {"name": "Ada", "roles": [{"company": "X"}], "skills": ["Python"]}
        base[field] = bad
        try:
            normalize_profile(base)
        except ProfileInvalid as exc:
            assert field in str(exc), str(exc)
        else:
            raise AssertionError(f"accepted {field}={bad!r}")

    # Blank-only and empty lists are empty, not malformed.
    blank = normalize_profile({"name": "Ada", "skills": ["  ", ""], "roles": [{"company": "X"}]})
    assert blank["skills"] == []
    normalize_profile({"name": "Ada", "roles": "", "skills": ["Go"]})

    # Roles alone or skills alone is still a valid profile.
    normalize_profile({"name": "", "roles": [{"company": "X"}]})
    normalize_profile({"name": "", "skills": ["Go"]})

    # A name with nothing else is refused: nothing was extracted.
    try:
        normalize_profile({"name": "A"})
    except ProfileInvalid:
        pass
    else:
        raise AssertionError("accepted a name with no roles or skills")


def _demo_load(root: Path) -> None:
    (root / "profile.json").write_text(
        json.dumps({"name": "Ada", "skills": ["Go"], "education": [{"school": "MIT"}]}), encoding="utf-8"
    )
    loaded = load_profile()
    assert loaded["education"][0]["institution"] == "MIT"

    (root / "profile.json").write_text("{not json", encoding="utf-8")
    try:
        load_profile()
    except json.JSONDecodeError:
        pass
    else:
        raise AssertionError("corrupt JSON must propagate")


if __name__ == "__main__":
    demo()
