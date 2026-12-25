"""Claim checks for AI tailoring output. Pure: no I/O, no agy call, no mutation.

RULES.md says the profile is the only source of truth, and that the model may
claim only skills the profile names. A prompt cannot guarantee that, so this
module checks the output after the model returns it:

- `validate_fields` shapes the raw JSON into the TAILOR_SCHEMA fields.
- `enforce` removes skills, bullets and numbers the profile does not support,
  and reports every removal, so the reviewer can see what was cut.

Skill support reuses matching.py's tokenizer, so "Postgres" supports
"PostgreSQL" and "Java" does not match "JavaScript". Numbers are compared as
(value after scaling, is percent), so "$2M" and "2 million" are the same claim
and "40%" is not supported by "40 engineers".

Kept honest by `demo()`, which asserts each rule, including the false positives.
"""

import math
import re
from functools import lru_cache

from services.agy_runner import AgyError
from services.matching import _Haystack, _tokenize

LIST_KEYS = (
    "matching_skills",
    "inferred_skills",
    "missing_but_true",
    "missing_and_absent",
    "tailored_skills_order",
)
TEXT_KEYS = ("tailored_summary", "cover_letter_body", "recruiter_summary")
MODES = ("strict", "inferred_adjacent")

#: Prose fields are never edited, only reported: (field, label shown in issues).
PROSE_FIELDS = (
    ("tailored_summary", "Summary"),
    ("cover_letter_body", "Cover letter"),
    ("recruiter_summary", "Recruiter pitch"),
)

ONES = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19,
}
TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90,
}
SCALES = {
    "k": 1e3, "thousand": 1e3,
    "m": 1e6, "million": 1e6, "mm": 1e6,
    "b": 1e9, "bn": 1e9, "billion": 1e9,
}
#: Fields that hold a role date, and the keys whose contents never count as numbers.
DATE_KEYS = ("start", "end")
SKIPPED_KEYS = ("contact", "id")
_DATE_RE = re.compile(r"(\d{4})[-/]\d{2}(?:[-/]\d{2})?|\d{2}/(\d{4})")

# Longest first, so the regex never stops on a prefix ("nine" inside "nineteen").
_ONES_ALT = "|".join(sorted(ONES, key=len, reverse=True))
_ONE_TO_NINE_ALT = "|".join(sorted((w for w, v in ONES.items() if v < 10), key=len, reverse=True))
_TENS_ALT = "|".join(TENS)

# A number is not glued to a preceding letter, digit or dot (S3, EC2, p99,
# k8s, ISO27001). A currency sign marks money, so only then does "mm" scale.
# Thousands commas, decimals, scale, then percent.
_NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9.])"
    r"(?P<cur>[$€£]\s?)?"
    r"(?P<int>\d{1,3}(?:,\d{3})+|\d+)(?P<dec>\.\d+)?"
    r"(?:\s*-?(?P<scale>billion|million|thousand|bn|mm|k|m|b)\b)?"
    r"(?P<pct>\s*%|\s+per\s*cent\b|\s+percent\b)?",
    re.IGNORECASE,
)
# Number words as digits would be: "two million", "forty-five percent", "fifteen".
_WORD_NUMBER_RE = re.compile(
    r"(?<![A-Za-z])"
    r"(?P<base>(?:(?:" + _TENS_ALT + r")(?:[\s-]+(?:" + _ONE_TO_NINE_ALT + r"))?"
    r"|" + _ONES_ALT + r")(?:\s+hundred)?)"
    r"(?:[\s-]+(?P<scale>thousand|million|billion))?"
    r"(?P<pct>\s*%|\s+per\s*cent|\s+percent)?"
    r"(?![A-Za-z])",
    re.IGNORECASE,
)
#: "two-sided", "3-tier", "two-factor": a small number joined to a word describes
#: a kind of thing, not a quantity achieved.
_COMPOUND_TAIL_RE = re.compile(r"-(?!per\s?cent|fold)[A-Za-z]", re.IGNORECASE)
COMPOUND_MAX = 5
#: "A/B", "R&D", "P&L": a single letter beside the separator makes one name, not a group.
_LETTER_PAIR_RE = re.compile(r"(?<!\w)\w[/&]|[/&]\w(?!\w)")
#: Separators that make one skill entry a group, e.g. "Python (Django, Flask)".
_GROUP_SPLIT_RE = re.compile(r"[/,;&()]|\band\b", re.IGNORECASE)
#: Plural folding only applies to tokens at least this long, so AWS stays AWS.
PLURAL_MIN_LENGTH = 4
#: Words at most this long, with a capital, need an exact-case match to count.
SHORT_TERM_LENGTH = 4
# "30-40%" and "30 to 40%" state two percentages; only the second carries the sign.
_PERCENT_RANGE_TAIL_RE = re.compile(r"\s*(?:-|–|to)\s*\d[\d,.]*\s*(?:%|per\s*cent\b)", re.IGNORECASE)
_TWENTY_FOUR_SEVEN_RE = re.compile(r"(?<![\w/])24/7(?![\w/])")
#: Generic words that can trail a skill name without changing what it claims.
_GENERIC_WORDS = ("programming", "development", "experience", "language", "framework", "skills", "knowledge")
_GENERIC_TAIL_RE = re.compile(r"\s+(?:" + "|".join(_GENERIC_WORDS) + r")$", re.IGNORECASE)


def _clean_text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _clean_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]


def _clean_score(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            return None
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return max(0, min(100, round(value)))


def _clean_role_bullets(value: object, role_ids: list[str]) -> dict:
    if not isinstance(value, dict):
        return {}
    cleaned = {}
    for role_id, bullets in value.items():
        if role_id not in role_ids or not isinstance(bullets, list):
            continue
        kept = _clean_list(bullets)
        if kept:
            cleaned[role_id] = kept
    return cleaned


def validate_fields(raw: object, role_ids: list[str]) -> dict:
    """Shape the model's JSON into every TAILOR_SCHEMA field, or raise AgyError."""
    if not isinstance(raw, dict):
        raise AgyError(
            "AI engine returned malformed JSON",
            "expected an object of tailored fields - try the cut again",
        )
    fields: dict = {key: _clean_list(raw.get(key)) for key in LIST_KEYS}
    fields.update({key: _clean_text(raw.get(key)) for key in TEXT_KEYS})
    fields["role_bullets"] = _clean_role_bullets(raw.get("role_bullets"), role_ids)
    fields["match_score"] = _clean_score(raw.get("match_score"))
    if not (fields["tailored_summary"] or fields["role_bullets"] or fields["cover_letter_body"]):
        raise AgyError(
            "AI engine returned an incomplete result",
            "nothing usable came back - try the cut again",
        )
    return fields


def _skill_key(text: str) -> str:
    """Identity of a skill: its canonical tokens, or casefold if it has none."""
    tokens = _tokenize(text)
    return " ".join(tokens) if tokens else text.casefold()


def _is_year(digits: str, decimal: str, scale: str) -> bool:
    return len(digits) == 4 and digits[:2] in ("19", "20") and not decimal and not scale


def _number_key(match: re.Match) -> tuple[float, bool]:
    digits = match.group("int")
    decimal = match.group("dec") or ""
    scale = (match.group("scale") or "").lower()
    if scale == "mm" and not match.group("cur"):
        scale = ""
    value = float(digits.replace(",", "") + decimal)
    # "30-40%" and "30 to 40%": the head of a range carries the sign too, unless it is a year.
    tail = _PERCENT_RANGE_TAIL_RE.match(match.string, match.end())
    percent = bool(match.group("pct")) or (
        not _is_year(digits, decimal, scale) and bool(tail)
    )
    return (round(value * SCALES.get(scale, 1.0), 6), percent)


def _word_value(text: str) -> int:
    total = 0
    for word in re.split(r"[\s-]+", text.lower()):
        if word == "hundred":
            total = max(total, 1) * 100
        else:
            total += ONES.get(word) or TENS.get(word, 0)
    return total


def _word_key(match: re.Match) -> tuple[float, bool]:
    scale = (match.group("scale") or "").lower()
    value = _word_value(match.group("base"))
    return (round(value * SCALES.get(scale, 1.0), 6), bool(match.group("pct")))


def _is_bare_one(match: re.Match) -> bool:
    """'one' on its own is usually an idiom in a job-search sentence, not a count."""
    return match.group("base").lower() == "one" and not match.group("scale") and not match.group("pct")


def _is_compound(match: re.Match, key: tuple[float, bool]) -> bool:
    value, percent = key
    return value < COMPOUND_MAX and not percent and bool(
        _COMPOUND_TAIL_RE.match(match.string, match.end())
    )


def _numbers(text: str, ai_output: bool = False) -> list[tuple[str, tuple[float, bool]]]:
    """Each number in `text`, digits and words alike, as (exactly as written, comparable key)."""
    cleaned = _TWENTY_FOUR_SEVEN_RE.sub(" ", text)
    found = [(m.start(), m.group(0).strip(), _number_key(m))
             for m in _NUMBER_RE.finditer(cleaned)
             if not (ai_output and _is_compound(m, _number_key(m)))]
    found += [
        (m.start(), m.group(0).strip(), _word_key(m))
        for m in _WORD_NUMBER_RE.finditer(cleaned)
        if not (ai_output and (_is_bare_one(m) or _is_compound(m, _word_key(m))))
    ]
    return [(written, key) for _, written, key in sorted(found, key=lambda item: item[0])]


def _date_year(value: str) -> str | None:
    match = _DATE_RE.fullmatch(value.strip())
    return None if match is None else (match.group(1) or match.group(2))


def _profile_numbers(node: object, found: set[tuple[float, bool]]) -> None:
    """Every number the profile holds, recursively, except `contact` and ids.

    A role's start or end date counts only as its year, so "2019-11" supports
    "2019" and not "11".
    """
    if isinstance(node, dict):
        for key, value in node.items():
            if key in SKIPPED_KEYS:
                continue
            year = _date_year(value) if key in DATE_KEYS and isinstance(value, str) else None
            if year is None:
                _profile_numbers(value, found)
            else:
                found.add((float(year), False))
    elif isinstance(node, list):
        for value in node:
            _profile_numbers(value, found)
    elif isinstance(node, bool):
        return
    elif isinstance(node, (int, float)):
        found.add((float(node), False))
    elif isinstance(node, str):
        found.update(key for _, key in _numbers(node))


class _Evidence:
    """What the profile supports: skills, keywords and every role bullet.

    Numbers come from the whole profile, not just these, so a figure that only
    appears in a project, a certification or the summary still counts.
    """

    def __init__(self, profile: dict) -> None:
        self.entries = _clean_list(profile.get("skills")) + _clean_list(profile.get("keywords"))
        self.bullets = [
            bullet
            for role in _roles(profile)
            for bullet in _clean_list(role.get("bullets"))
        ]
        # Each string is its own run list, so a match cannot span two entries.
        self.entry_runs = [_singular(_tokenize(text)) for text in self.entries]
        self.bullet_runs = [_singular(_tokenize(text)) for text in self.bullets]
        self.runs = self.entry_runs + self.bullet_runs
        self.numbers: set[tuple[float, bool]] = set()
        _profile_numbers(profile, self.numbers)


def _drop_plural(token: str) -> str:
    """One trailing 's' off a long token, so 'APIs' and 'API' agree. Support only."""
    if len(token) >= PLURAL_MIN_LENGTH and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def _singular(tokens: list[str]) -> list[str]:
    return [_drop_plural(token) for token in tokens]


def _contains_run(tokens: list[str], needle: list[str]) -> bool:
    span = len(needle)
    return any(tokens[i : i + span] == needle for i in range(len(tokens) - span + 1))


def _roles(profile: dict) -> list[dict]:
    roles = profile.get("roles")
    return [role for role in roles if isinstance(role, dict)] if isinstance(roles, list) else []


def _is_ambiguous(skill: str) -> bool:
    """R, C and Go read as ordinary text in a bullet ("Series C", "Go-to-market").
    C#, S3 and capital pairs such as ML do not."""
    return skill.isalpha() and (len(skill) == 1 or (len(skill) == 2 and not skill.isupper()))


def _short_supported(skill: str, needle: list[str], evidence: _Evidence) -> bool:
    """A short word is supported by a skill or keyword, or, unless ambiguous, by an exact-case bullet."""
    if len(skill) == 1:  # "R&D" in the profile is not the language R
        return any(_mentions_exact(entry.casefold(), skill.casefold()) for entry in evidence.entries)
    if any(_contains_run(run, needle) for run in evidence.entry_runs):
        return True
    return not _is_ambiguous(skill) and any(_mentions_exact(bullet, skill) for bullet in evidence.bullets)


def _is_single_supported(skill: str, evidence: _Evidence) -> bool:
    needle = _singular(_tokenize(skill))
    if needle and (_is_short_word(skill) or _is_ambiguous(skill)):
        return _short_supported(skill, needle, evidence)
    if needle:
        return any(_contains_run(run, needle) for run in evidence.runs)
    folded = skill.casefold()
    return any(folded == entry.casefold() for entry in evidence.entries) or any(
        folded in bullet.casefold() for bullet in evidence.bullets
    )


def _split_parts(skill: str) -> list[str]:
    return [part for part in (p.strip() for p in _GROUP_SPLIT_RE.split(skill)) if part]


def _is_supported(skill: str, evidence: _Evidence) -> bool:
    """A skill is supported whole, or as a group where every part is supported."""
    if _is_single_supported(skill, evidence):
        return True
    parts = _split_parts(skill)
    return len(parts) >= 2 and all(_is_single_supported(part, evidence) for part in parts)


def _is_short_word(term: str) -> bool:
    """Go, R, C, REST: short, one word, and with a capital, so they are ordinary words too."""
    return (
        len(term) <= SHORT_TERM_LENGTH
        and not any(char.isspace() for char in term)
        and any(char.isupper() for char in term)
    )


def _mentions_exact(text: str, term: str) -> bool:
    """The term in exactly its case, not glued to a word, digit, '+', '#' or '&'.
    From three characters up, API and APIs are the same term."""
    stem, plural = term, ""
    if len(term) >= PLURAL_MIN_LENGTH and term.endswith("s") and not term.endswith("ss"):
        stem = term[:-1]
    if len(stem) >= PLURAL_MIN_LENGTH - 1:
        plural = "s?"
    pattern = r"(?<![\w+#&])" + re.escape(stem) + plural + r"(?![\w+#&])(?!-to-)"
    return re.search(pattern, text) is not None


# One text is asked about every term before the next text comes up, so a few
# entries are enough, and little of anybody's resume stays in memory.
@lru_cache(maxsize=4)
def _haystack(text: str) -> _Haystack:
    return _Haystack(text)


def _mentions_term(text: str, term: str) -> bool:
    if not term.strip():
        return False
    if _is_short_word(term):
        return _mentions_exact(text, term)
    needle = _tokenize(term)
    if needle:
        return _haystack(text).mentions(needle)
    return term.casefold() in text.casefold()


def _role_label(role: dict) -> str:
    return f"{_clean_text(role.get('company'))} · {_clean_text(role.get('title'))}"


def _partition_skills(
    skills: list[str], evidence: _Evidence, allowed: set[str]
) -> tuple[list[str], list[str]]:
    kept, dropped = [], []
    for skill in skills:
        if _is_supported(skill, evidence) or _skill_key(skill) in allowed:
            kept.append(skill)
        else:
            dropped.append(skill)
    return kept, dropped


def _distinct(items: list[str]) -> list[str]:
    seen: set[str] = set()
    unique = []
    for item in items:
        key = _skill_key(item)
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique


def _term_forms(entry: str, evidence: _Evidence) -> list[str]:
    """What an unsupported entry claims, as terms to hunt for in the prose.

    A group yields its unsupported parts, and a trailing generic word is dropped,
    so "Python (Rust)" hunts for Rust and "Rust programming" for Rust. A supported
    core, or a lone generic word, yields nothing.
    """
    if _is_supported(entry, evidence):
        return []
    parts = _split_parts(entry)
    grouped = len(parts) >= 2 and not _LETTER_PAIR_RE.search(entry)
    candidates = parts if grouped else [entry]
    cores = (_core_term(candidate) for candidate in candidates)
    return [core for core in cores if core and not _is_supported(core, evidence)]


def _core_term(candidate: str) -> str:
    core = _GENERIC_TAIL_RE.sub("", candidate).strip()
    return "" if core.casefold() in _GENERIC_WORDS else core


def _bullet_problem(text: str, terms: list[str], numbers: set[tuple[float, bool]]) -> str | None:
    for term in terms:
        if _mentions_term(text, term):
            return f'Mentions "{term}", which is not in your Stone'
    for written, key in _numbers(text, ai_output=True):
        if key not in numbers:
            return f'Uses "{written}", which is not in your Stone'
    return None


def _prose_issues(
    text: str, where: str, terms: list[str], numbers: set[tuple[float, bool]]
) -> list[dict]:
    issues = [
        {"kind": "check_text", "where": where, "text": term,
         "reason": f'Mentions "{term}", which is not in your Stone'}
        for term in terms
        if _mentions_term(text, term)
    ]
    seen: set[tuple[float, bool]] = set()
    for written, key in _numbers(text, ai_output=True):
        if key not in numbers and key not in seen:
            seen.add(key)
            issues.append({"kind": "check_text", "where": where, "text": written,
                           "reason": f'Uses "{written}", which is not in your Stone'})
    return issues


def _bullet_reason(
    bullet: str, own: set[str], profile_bullets: set[str], terms: list[str],
    numbers: set[tuple[float, bool]],
) -> str | None:
    """Why a bullet cannot stand under its role, or None if it can."""
    if bullet in own:
        return None
    if bullet in profile_bullets:
        return "Belongs to a different role in your Stone"
    return _bullet_problem(bullet, terms, numbers)


def _bullet_issues(
    fields: dict, profile: dict, terms: list[str], numbers: set[tuple[float, bool]]
) -> tuple[dict, list[dict]]:
    roles = _roles(profile)
    labels = {str(role.get("id")): _role_label(role) for role in roles}
    owned = {str(role.get("id")): set(_clean_list(role.get("bullets"))) for role in roles}
    profile_bullets = set().union(*owned.values())
    kept_roles: dict = {}
    issues: list[dict] = []
    for role_id, bullets in fields["role_bullets"].items():
        kept = []
        for bullet in bullets:
            reason = _bullet_reason(bullet, owned.get(role_id, set()), profile_bullets, terms, numbers)
            if reason is None:
                kept.append(bullet)
            else:
                issues.append({"kind": "bullet_removed", "where": labels.get(role_id, role_id),
                               "text": bullet, "reason": reason})
        if kept:
            kept_roles[role_id] = kept
    return kept_roles, issues


def _bullet_checks(role_bullets: dict, profile: dict, terms: list[str]) -> list[dict]:
    """Kept bullets that mention something the model called true but the profile
    does not name. Often a soft skill put differently, so the person decides."""
    roles = {str(role.get("id")): role for role in _roles(profile)}
    return [
        {"kind": "check_text", "where": _role_label(roles.get(role_id, {})), "text": bullet,
         "reason": f'Mentions "{term}", which is not in your Stone'}
        for role_id, bullets in role_bullets.items()
        for bullet in bullets
        if bullet not in _clean_list(roles.get(role_id, {}).get("bullets"))
        for term in terms
        if _mentions_term(bullet, term)
    ]


def _unsupported(entries: list[str], evidence: _Evidence) -> list[str]:
    return [entry for entry in entries if not _is_supported(entry, evidence)]


def _skill_section(
    fields: dict, profile: dict, evidence: _Evidence, mode: str
) -> tuple[dict, list[dict], list[str]]:
    """Enforced skill lists, their issues, and the unsupported entries that become terms.

    missing_and_absent wins over inferred_skills in inferred mode: an absent
    requirement appears in neither mode, so a skill listed in both is removed.
    """
    absent = _clean_list(fields["missing_and_absent"])
    absent_keys = {_skill_key(term) for term in absent if not _is_supported(term, evidence)}
    raw_inferred = _clean_list(fields["inferred_skills"])
    if mode == "strict":
        inferred, conflicting = [], []
        inferred_terms = _unsupported(raw_inferred, evidence)
    else:
        inferred = [s for s in raw_inferred if _skill_key(s) not in absent_keys]
        conflicting = [s for s in raw_inferred if _skill_key(s) in absent_keys]
        inferred_terms = []
    allowed = {_skill_key(skill) for skill in inferred}

    matching, matching_dropped = _partition_skills(
        _clean_list(fields["matching_skills"]), evidence, set()
    )
    order, order_dropped = _partition_skills(
        _clean_list(fields["tailored_skills_order"]), evidence, allowed
    )
    removed = _distinct(
        conflicting
        + [s for s in matching_dropped if _skill_key(s) not in allowed]
        + order_dropped
    )
    issues = [
        {"kind": "skill_removed", "where": "Skills", "text": skill, "reason": "Not in your Stone"}
        for skill in removed
    ]
    if not order:
        order = _clean_list(profile.get("skills"))

    terms = (
        removed
        + [term for term in absent if _skill_key(term) in absent_keys]
        + inferred_terms
    )
    skill_fields = {"matching_skills": matching, "inferred_skills": inferred, "tailored_skills_order": order}
    return skill_fields, issues, terms


def enforce(fields: dict, profile: dict, mode: str) -> tuple[dict, list[dict]]:
    """Remove every claim the profile does not support. Returns (new fields, issues)."""
    if mode not in MODES:
        raise ValueError(f"unknown truthfulness mode: {mode!r}")
    profile = profile or {}
    evidence = _Evidence(profile)
    skill_fields, skill_issues, entries = _skill_section(fields, profile, evidence, mode)
    terms = _distinct([form for entry in entries for form in _term_forms(entry, evidence)])
    claimed = _unsupported(_clean_list(fields["missing_but_true"]), evidence)
    claimed_terms = [
        term for term in _distinct([form for entry in claimed for form in _term_forms(entry, evidence)])
        if term not in terms
    ]
    role_bullets, bullet_issues = _bullet_issues(fields, profile, terms, evidence.numbers)
    bullet_issues += _bullet_checks(role_bullets, profile, claimed_terms)
    prose = [
        issue
        for key, where in PROSE_FIELDS
        for issue in _prose_issues(fields[key], where, terms + claimed_terms, evidence.numbers)
    ]

    result = dict(fields)
    result.update(skill_fields)
    result.update(
        missing_and_absent=_clean_list(fields["missing_and_absent"]),
        role_bullets=role_bullets,
    )
    return result, skill_issues + bullet_issues + prose


if __name__ == "__main__":
    from services.claims_demo import demo

    demo()
