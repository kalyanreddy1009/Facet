"""Self-check for services/claims.py, run by `python -m services.claims`.

Kept apart from the module so claims.py stays the reading surface. Each
assertion names the rule it guards.
"""

import re
from copy import deepcopy

from services.agy_runner import AgyError
from services.claims import (
    MODES,
    _Evidence,
    _is_supported,
    _mentions_term,
    _numbers,
    _profile_numbers,
    _term_forms,
    enforce,
    validate_fields,
)


def demo() -> None:
    from routers.tailor import TAILOR_SCHEMA

    checks = 0

    def check(condition: bool, label: str) -> None:
        nonlocal checks
        assert condition, label
        checks += 1

    schema_keys = set(re.findall(r'^\s*"(\w+)"\s*:', TAILOR_SCHEMA, re.M))
    check(len(schema_keys) == 10, "schema has ten keys")

    # --- A profile, with one contact number that must never count ---------
    profile = {
        "contact": {"phone": "555 0100"},
        "summary_base": "Managed 15 people across two teams",
        "projects": [{"name": "Ledger", "description": "Shipped 3 apps for finance"}],
        "certifications": [{"name": "Cloud badge", "year": 2016}],
        "education": [{"school": "State U", "year": 2012}],
        "skills": ["Python", "PostgreSQL", "JavaScript"],
        "keywords": ["REST APIs", "CI/CD", "p99 latency"],
        "roles": [
            {"id": "role_1", "company": "Acme", "title": "Engineer", "start": 2018,
             "bullets": [
                 "Led a team of 40 engineers that cut build time by 30%",
                 "Built Flask APIs on PostgreSQL",
                 "Managed twelve services with a $2 million budget",
             ]},
            {"id": "role_2", "company": "Beta", "title": "Developer",
             "bullets": ["Set up CI/CD pipelines"]},
        ],
    }
    own_bullet = profile["roles"][0]["bullets"][0]
    role_ids = ["role_1", "role_2"]

    # --- validate_fields ---------------------------------------------------
    try:
        validate_fields(["not", "a", "dict"], role_ids)
        check(False, "non-dict raw must raise")
    except AgyError as err:
        check(err.message == "AI engine returned malformed JSON", "malformed message")
    try:
        validate_fields({"match_score": 50}, role_ids)
        check(False, "empty result must raise")
    except AgyError as err:
        check(err.message == "AI engine returned an incomplete result", "incomplete message")

    raw = {
        "matching_skills": ["  Python ", "", 3, None],
        "inferred_skills": "not a list",
        "tailored_summary": "  Summary  ",
        "role_bullets": {"role_1": [" Built Flask APIs on PostgreSQL ", "  ", 7],
                         "role_2": ["   "], "ghost": ["Invented"]},
        "match_score": 150,
    }
    snapshot = deepcopy(raw)
    fields = validate_fields(raw, role_ids)
    check(raw == snapshot, "validate_fields must not mutate its input")
    check(set(fields) == schema_keys, "every schema key is returned")
    check(fields["matching_skills"] == ["Python"], "list cleaning keeps non-blank strings")
    check(fields["inferred_skills"] == [], "non-list becomes []")
    check(fields["tailored_summary"] == "Summary", "text is stripped")
    check(fields["role_bullets"] == {"role_1": ["Built Flask APIs on PostgreSQL"]},
          "role_bullets keeps only known ids, drops emptied roles")
    check(fields["match_score"] == 100, "score clamps to 100")
    check(validate_fields({"match_score": 1, "cover_letter_body": "x"}, role_ids)["match_score"] == 1,
          "score kept when in range")
    check(validate_fields({"tailored_summary": "x", "match_score": True}, role_ids)["match_score"] is None,
          "bool score is None")
    check(validate_fields({"tailored_summary": "x", "match_score": "-5"}, role_ids)["match_score"] == 0,
          "numeric string score clamps to 0")
    check(validate_fields({"tailored_summary": "x", "match_score": "abc"}, role_ids)["match_score"] is None,
          "non-numeric string score is None")
    check(validate_fields({"tailored_summary": "x", "match_score": "nan"}, role_ids)["match_score"] is None,
          "NaN score is None")
    check(validate_fields({"tailored_summary": "x", "match_score": float("inf")}, role_ids)["match_score"] is None,
          "infinite score is None")
    check(validate_fields({"tailored_summary": "x", "role_bullets": "nope"}, role_ids)["role_bullets"] == {},
          "non-dict role_bullets becomes {}")

    # --- Numbers -----------------------------------------------------------
    def key_of(text: str) -> tuple[float, bool]:
        return _numbers(text)[0][1]

    check(key_of("$2M") == key_of("2,000,000") == key_of("2 million"), "$2M equals 2 million")
    check(key_of("40%") != key_of("40 engineers"), "40% is not 40 engineers")
    check(key_of("40 per cent") == key_of("40%") == key_of("40 percent"), "percent spellings agree")
    check(_numbers("Cut p99 latency, S3 and EC2, k8s, ISO27001") == [], "glued digits are ignored")
    check(_numbers("Support 24/7 for customers") == [], "24/7 is ignored")
    check(key_of("1.5bn") == key_of("1,500,000,000"), "decimal billions scale")

    profile_numbers: set[tuple[float, bool]] = set()
    _profile_numbers(profile, profile_numbers)
    check((555.0, False) not in profile_numbers, "contact numbers are excluded")
    check((2018.0, False) in profile_numbers, "JSON ints in the profile count")
    check((12.0, False) in profile_numbers, "number words count as digits")

    # --- Skill support -----------------------------------------------------
    evidence = _Evidence(profile)
    check(_is_supported("Postgres", evidence), "Postgres is supported by PostgreSQL")
    check(not _is_supported("Java", evidence), "Java is not supported by JavaScript")
    check(_is_supported("REST APIs", evidence), "keywords support skills")
    check(_is_supported("Flask", evidence), "role bullets support skills")
    check(not _is_supported("Rust", evidence), "Rust is unsupported")

    # --- Whole-profile numbers ---------------------------------------------
    all_numbers = _Evidence(profile).numbers
    check((3.0, False) in all_numbers, "a project-only number is supported")
    check((2016.0, False) in all_numbers, "a certification year is supported")
    check((2012.0, False) in all_numbers, "an education year is supported")
    check((15.0, False) in all_numbers, "a summary_base number is supported")

    # --- Grouped skills ----------------------------------------------------
    group_ev = _Evidence({"skills": ["Python", "Django", "Flask", "REST API", "Java"]})
    check(_is_supported("Python (Django, Flask)", group_ev), "group with every part supported")
    check(not _is_supported("Python (Rust)", group_ev), "group with one unsupported part")
    check(not _is_supported("Python (Djan)", group_ev), "group parts must be whole tokens")
    check(_is_supported("Python and Django", group_ev), "and-separated group")

    # --- Plurals, for support only -----------------------------------------
    check(_is_supported("REST APIs", _Evidence({"skills": ["REST API"]})), "plural matches singular")
    check(_is_supported("REST API", _Evidence({"skills": ["REST APIs"]})), "plural on profile side")
    check(not _is_supported("AWS", _Evidence({"skills": ["AW"]})), "AWS is not singularised")
    check(not _is_supported("Java", _Evidence({"skills": ["JavaScript"]})), "Java still not JavaScript")

    # --- Short ordinary words as mentions ----------------------------------
    check(_mentions_term("Built services in Go.", "Go"), "Go at sentence end is a mention")
    check(_mentions_term("Designed REST endpoints", "REST"), "REST is a mention")
    check(not _mentions_term("Led go-to-market launch", "Go"), "lowercase go-to-market")
    check(not _mentions_term("Go-to-market lead", "Go"), "Go-to-market is not Go")
    check(not _mentions_term("supported the rest of the team", "REST"), "lowercase rest")
    check(not _mentions_term("We use GoLang", "Go"), "Go glued to a letter")
    check(not _mentions_term("We use C# daily", "C"), "C followed by #")

    # --- enforce: skills ---------------------------------------------------
    base = {
        "matching_skills": ["Postgres", "Java", "Python"],
        "inferred_skills": [],
        "missing_but_true": [],
        "missing_and_absent": [],
        "tailored_summary": "",
        "tailored_skills_order": ["Postgres", "Java", "Python"],
        "role_bullets": {},
        "cover_letter_body": "",
        "recruiter_summary": "",
        "match_score": 60,
    }
    snapshot = deepcopy(base)
    result, issues = enforce(base, profile, "strict")
    check(base == snapshot, "enforce must not mutate its input")
    check(result["matching_skills"] == ["Postgres", "Python"], "Java dropped, Postgres kept")
    check(result["tailored_skills_order"] == ["Postgres", "Python"], "order follows matching")
    check(issues == [{"kind": "skill_removed", "where": "Skills", "text": "Java",
                      "reason": "Not in your Stone"}], f"one skill issue: {issues}")

    dup = dict(base, matching_skills=["Rust", "Rust"], tailored_skills_order=["Rust"])
    _, issues = enforce(dup, profile, "strict")
    check(len(issues) == 1, "one issue per distinct skill")

    fallback = dict(base, matching_skills=["Rust"], tailored_skills_order=["Rust"])
    result, _ = enforce(fallback, profile, "strict")
    check(result["tailored_skills_order"] == ["Python", "PostgreSQL", "JavaScript"],
          "empty order falls back to profile skills")

    inferred_base = dict(base, matching_skills=["Terraform"], tailored_skills_order=["Terraform"],
                         inferred_skills=["Terraform"])
    result, issues = enforce(inferred_base, profile, "strict")
    check(result["inferred_skills"] == [], "strict empties inferred_skills")
    check(result["tailored_skills_order"] == ["Python", "PostgreSQL", "JavaScript"],
          "strict rejects an inferred-only order entry")
    check([i["text"] for i in issues] == ["Terraform"], "strict reports the inferred skill")

    result, issues = enforce(inferred_base, profile, "inferred_adjacent")
    check(result["inferred_skills"] == ["Terraform"], "inferred mode keeps inferred_skills")
    check(result["tailored_skills_order"] == ["Terraform"], "inferred mode allows inferred order entry")
    check(result["matching_skills"] == [] and issues == [],
          "inferred-only matching entry is dropped silently in inferred mode")

    absent = dict(base, missing_and_absent=["Rust", "Python"])
    _, issues = enforce(absent, profile, "strict")
    check(issues == [{"kind": "skill_removed", "where": "Skills", "text": "Java",
                      "reason": "Not in your Stone"}], "absent-only terms raise no skill issue")

    # --- enforce: bullets --------------------------------------------------
    bullets = dict(base, matching_skills=["Python"], tailored_skills_order=["Python"],
                   role_bullets={
                       "role_1": [
                           own_bullet,
                           "Wrote Rust services at scale",
                           "Cut costs by 900% across the team",
                           "Grew the team 40%",
                           "Built Flask APIs on Postgres",
                       ],
                       "role_2": ["Wrote Rust tooling"],
                   })
    snapshot = deepcopy(bullets)
    absent_rust = dict(bullets, missing_and_absent=["Rust"])
    result, issues = enforce(absent_rust, profile, "strict")
    check(bullets == snapshot, "enforce must not mutate role bullets")
    check(result["role_bullets"]["role_1"] == [own_bullet, "Built Flask APIs on Postgres"],
          "identical profile bullet kept, unsupported bullets removed")
    check("role_2" not in result["role_bullets"], "a role left with no bullets is omitted")
    by_text = {i["text"]: i for i in issues if i["kind"] == "bullet_removed"}
    check(by_text["Wrote Rust services at scale"]["reason"] == 'Mentions "Rust", which is not in your Stone',
          "Rust bullet reason")
    check(by_text["Cut costs by 900% across the team"]["reason"] == 'Uses "900%", which is not in your Stone',
          "900% bullet reason")
    check(by_text["Grew the team 40%"]["where"] == "Acme · Engineer", "bullet where is company · title")
    check(by_text["Wrote Rust tooling"]["where"] == "Beta · Developer", "second role labelled")
    check(own_bullet not in by_text, "own bullet raises no issue")

    short_only = {"skills": ["Python"], "keywords": [], "roles": []}
    short = dict(base, matching_skills=["Python"], tailored_skills_order=["Python"],
                 missing_and_absent=["Go", "REST"],
                 role_bullets={"role_1": ["Led go-to-market launch", "Built services in Go.",
                                          "Designed REST endpoints",
                                          "supported the rest of the team"]})
    result, _ = enforce(short, short_only, "strict")
    check(result["role_bullets"]["role_1"] == ["Led go-to-market launch",
                                               "supported the rest of the team"],
          "short-word bullets")

    # --- enforce: prose ----------------------------------------------------
    prose = dict(base, matching_skills=["Python"], tailored_skills_order=["Python"],
                 missing_and_absent=["Rust"],
                 tailored_summary="Grew revenue 900% and knows Rust",
                 cover_letter_body="Owned $2M of spend and some Java",
                 recruiter_summary="Built REST APIs since 2018")
    snapshot = deepcopy(prose)
    result, issues = enforce(prose, profile, "strict")
    check(prose == snapshot, "enforce must not mutate prose")
    check(result["tailored_summary"] == prose["tailored_summary"], "prose is never edited")
    prose_issues = [(i["where"], i["text"]) for i in issues if i["kind"] == "check_text"]
    check(("Summary", "Rust") in prose_issues and ("Summary", "900%") in prose_issues,
          f"summary flags Rust and 900%: {prose_issues}")
    check(("Cover letter", "Java") not in prose_issues and all(w != "Cover letter" for w, _ in prose_issues),
          "$2M is supported by 2 million and Java is not flagged")
    check(("Recruiter pitch", "2018") not in prose_issues, "profile year is supported")

    dedupe = dict(base, matching_skills=["Python"], tailored_skills_order=["Python"],
                  missing_and_absent=["Rust"],
                  tailored_summary="900% and 900% and Rust and Rust")
    _, issues = enforce(dedupe, profile, "strict")
    check(len([i for i in issues if i["kind"] == "check_text"]) == 2, "one issue per distinct prose term")

    # --- Tolerance ---------------------------------------------------------
    _, issues = enforce(base, {"skills": None, "roles": None, "contact": None}, "strict")
    check(issues, "a sparse profile still reports unsupported skills")
    try:
        enforce(base, profile, "loose")
        check(False, "unknown mode must raise")
    except ValueError:
        checks += 1

    # --- Review corrections ------------------------------------------------
    import time

    def fields_with(**changes) -> dict:
        return dict(base, **changes)

    # 1. Raw inferred (strict) entries become terms; missing_but_true is only flagged.
    terraform = fields_with(matching_skills=[], tailored_skills_order=[], inferred_skills=["Terraform"],
                            role_bullets={"role_1": ["Built Terraform modules"]})
    result, _ = enforce(terraform, profile, "strict")
    check("role_1" not in result["role_bullets"], "strict raw inferred skill is a term")
    but_true = fields_with(matching_skills=[], tailored_skills_order=[], missing_but_true=["Rust"],
                           role_bullets={"role_1": ["Built Rust services"]})
    for mode in MODES:
        result, issues = enforce(but_true, profile, mode)
        check("role_1" in result["role_bullets"], f"missing_but_true never removes a bullet in {mode}")
        check(any(i["kind"] == "check_text" and i["text"] == "Built Rust services" for i in issues),
              f"missing_but_true is flagged for checking in {mode}")

    # 2. missing_and_absent overrides inferred_skills in inferred mode.
    clash = fields_with(matching_skills=["Python"], tailored_skills_order=["Python", "Rust"],
                        inferred_skills=["Rust"], missing_and_absent=["Rust"],
                        role_bullets={"role_1": ["Wrote Rust daemons"]})
    result, issues = enforce(clash, profile, "inferred_adjacent")
    check(result["inferred_skills"] == [], "absent overrides inferred_skills")
    check(result["tailored_skills_order"] == ["Python"], "absent skill leaves the order")
    check(issues.count({"kind": "skill_removed", "where": "Skills", "text": "Rust",
                        "reason": "Not in your Stone"}) == 1, "absent inferred skill reported once")
    check("role_1" not in result["role_bullets"], "absent inferred skill is a term")

    # 3. Grouped and suffixed terms expand to their unsupported parts.
    check(_term_forms("Python (Rust)", evidence) == ["Rust"], "group expands to unsupported part")
    check(_term_forms("Rust programming", evidence) == ["Rust"], "generic tail is stripped")
    check(_term_forms("Python programming", evidence) == [], "supported core is not a term")
    check(_term_forms("Skills", evidence) == [], "a lone generic word is not a term")
    grouped = fields_with(matching_skills=["Python (Rust)"], tailored_skills_order=[],
                          role_bullets={"role_1": ["Wrote Rust daemons"]})
    result, _ = enforce(grouped, profile, "strict")
    check("role_1" not in result["role_bullets"], "bullet removed for a group term")

    # 4. Hyphenated compounds are mentions; -to- and & are not.
    for text, term in [("Built Java-based services", "Java"), ("Ran AWS-hosted systems", "AWS"),
                       ("Designed REST-based APIs", "REST"), ("Non-AWS hosting", "AWS")]:
        check(_mentions_term(text, term), f"hyphen compound is a mention: {text}")
    check(not _mentions_term("Pitched R&D work", "R"), "ampersand adjacency is not a mention")

    # 5. Short words are supported by skills, or by an exact-case bullet of 3+ letters.
    bullet_only = _Evidence({"roles": [{"id": "role_1", "bullets": [
        "Led go-to-market launch", "Owned R&D budget", "Helped the rest of the team",
        "Raised Series C funding", "Designed REST endpoints", "Ran AWS hosting"]}]})
    check(not _is_supported("Go", bullet_only), "Go from go-to-market is unsupported")
    check(not _is_supported("R", bullet_only), "R from R&D is unsupported")
    check(not _is_supported("C", bullet_only), "C from funding is unsupported")
    check(_is_supported("REST", bullet_only), "REST from an exact mention is supported")
    check(_is_supported("AWS", bullet_only), "AWS from a bullet is supported")
    check(not _is_supported("REST", _Evidence({"roles": [{"bullets": ["Helped the rest of the team"]}]})),
          "lowercase rest does not support REST")
    check(_is_supported("Go", _Evidence({"skills": ["Golang"]})), "short skill supported by a skill")

    # 6. Role ids are not numbers; a role start date contributes only its year.
    dated = {"roles": [{"id": "role_1", "start": "2019-11", "bullets": []},
                       {"id": "role_2", "start": "2019-11", "bullets": []},
                       {"id": "role_3", "start": "2019-11", "bullets": []}]}
    dated_fields = fields_with(matching_skills=[], tailored_skills_order=[],
                               role_bullets={"role_1": ["Led 3 engineers", "Led 11 engineers", "Since 2019"]})
    result, _ = enforce(dated_fields, dated, "strict")
    check(result["role_bullets"] == {"role_1": ["Since 2019"]}, "ids skipped and only the start year counts")

    # 7. Number words on both sides, with compounds, scales and percent.
    check(key_of("a two million budget") == (2e6, False), "two million is a number")
    check(key_of("two million") == key_of("$2M"), "word million equals $2M")
    check((15.0, False) in _Evidence({"summary_base": "Led fifteen engineers"}).numbers, "fifteen is 15")
    check(key_of("forty five") == (45.0, False), "forty five compound")
    check(key_of("forty-five percent") == (45.0, True), "word percent")
    check(_numbers("one of the teams", ai_output=True) == [], "bare one is ignored in AI output")
    check(key_of("one million") == (1e6, False), "one million still counts")
    check(_numbers("the first and tenth steps", ai_output=True) == [], "ordinals are ignored")
    words = fields_with(matching_skills=[], tailored_skills_order=[],
                        role_bullets={"role_1": ["Managed fifty engineers",
                                                 "Cut latency by forty-five percent"]})
    result, _ = enforce(words, profile, "strict")
    check(result["role_bullets"] == {}, "unsupported word numbers are removed")

    # 8. Currency mm is million; bare mm is millimetres.
    check(key_of("$5MM") == key_of("5 million") == key_of("$5mm") == (5e6, False), "currency mm")
    check(key_of("5mm") == (5.0, False), "bare mm is not a scale")
    check(key_of("5 mm") == (5.0, False), "spaced mm is not a scale")

    # 9. A year at the head of a percentage range is still a year.
    check([key for _, key in _numbers("From 2021 to 99% uptime")] == [(2021.0, False), (99.0, True)],
          "year is not a percentage")

    # 10. A bullet copied from another role is not this role's.
    copied = fields_with(matching_skills=["Python"], tailored_skills_order=["Python"],
                         role_bullets={"role_2": ["Built Flask APIs on PostgreSQL"], "role_1": [own_bullet]})
    result, issues = enforce(copied, profile, "strict")
    check(result["role_bullets"] == {"role_1": [own_bullet]}, "copied bullet dropped from other role")
    check({"kind": "bullet_removed", "where": "Beta · Developer", "text": "Built Flask APIs on PostgreSQL",
           "reason": "Belongs to a different role in your Stone"} in issues, "copied bullet reason")

    # Performance: about 40,000 characters of input in well under a second.
    big = fields_with(matching_skills=["Python"], tailored_skills_order=["Python"],
                      missing_and_absent=[f"Skill{i}" for i in range(30)],
                      tailored_summary=" ".join(["Built Flask APIs on PostgreSQL for clients in 2019."] * 800),
                      role_bullets={"role_1": [f"Led team {i} on Python services and Flask APIs for clients"
                                               for i in range(400)]})
    started = time.perf_counter()
    enforce(big, profile, "strict")
    elapsed = time.perf_counter() - started
    check(elapsed < 1.0, f"40,000 characters enforced in {elapsed:.2f}s")

    ranged = {key for _, key in _numbers("cut latency 30-40%")}
    assert ranged == {(30.0, True), (40.0, True)}, "both ends of a percent range are percentages"
    assert _numbers("30 to 40 engineers")[0][1] == (30.0, False), "a plain range is not a percentage"

    acronyms = {"skills": ["Python"], "roles": [{"id": "r", "bullets": [
        "Wrote C# services on EC2 and S3", "Trained ML models", "Raised Series C funding",
        "Led Go-to-market launch"]}]}
    for skill, expected in (("C#", True), ("S3", True), ("EC2", True), ("ML", True),
                            ("C", False), ("Go", False), ("R", False), ("UX", False)):
        listed = validate_fields({"tailored_summary": "s", "matching_skills": [skill]}, ["r"])
        kept = enforce(listed, acronyms, "strict")[0]["matching_skills"] == [skill]
        check(kept is expected, f"{skill} supported by a bullet should be {expected}")

    _demo_true_claims_survive(check)

    print(f"claims: all checks passed ({checks} checks: validation, skills, numbers, bullets, prose)")



def _demo_true_claims_survive(check) -> None:
    """Ordinary resume wording that earlier versions of the rules deleted."""
    person = {
        "skills": ["Python", "AWS"], "keywords": [],
        "roles": [{"id": "r", "company": "C", "title": "T", "start": "2019-11-23", "end": "Present",
                   "bullets": ["Built APIs and SDKs for partners", "Tracked KPIs"]}],
    }

    def cut(bullet: str, **lists) -> tuple[dict, list[dict]]:
        raw = {"tailored_summary": "s", "role_bullets": {"r": [bullet]}, **lists}
        return enforce(validate_fields(raw, ["r"]), person, "strict")

    for bullet, lists in (
        ("Provided technical leadership to the product team", {"missing_but_true": ["Leadership"]}),
        ("Designed an API for partners", {"matching_skills": ["API"]}),
        ("Shipped an SDK", {"tailored_skills_order": ["SDK"]}),
        ("A key partner contact", {"missing_and_absent": ["A/B testing"]}),
        ("Owned a P&L review", {"missing_and_absent": ["R&D"]}),
        ("Launched a two-sided marketplace", {}),
        ("Ran a three-tier service", {}),
        ("Ran a 3-tier service", {}),
        ("Added two-factor authentication", {}),
    ):
        fields, issues = cut(bullet, **lists)
        check(fields["role_bullets"] == {"r": [bullet]}, f"true claim removed: {bullet!r} {issues}")
    check(cut("x", matching_skills=["API", "KPI"])[0]["matching_skills"] == ["API", "KPI"],
          "a plural in the profile supports the singular")
    for entry, skill, expected in (("R&D", "R", []), ("R", "R", ["R"]), ("C/C++", "C", ["C"]), ("r", "R", ["R"])):
        raw = {"tailored_summary": "s", "matching_skills": [skill]}
        kept = enforce(validate_fields(raw, []), {"skills": [entry]}, "strict")[0]["matching_skills"]
        check(kept == expected, f"entry {entry!r} and skill {skill!r} gave {kept}")
    paid = dict(person, summary_base="Owned a $4 million budget")
    raw = {"tailored_summary": "s", "role_bullets": {"r": ["Ran a $4-million budget"]}}
    check(enforce(validate_fields(raw, ["r"]), paid, "strict")[0]["role_bullets"] != {},
          "a hyphenated amount matches the same amount in the profile")

    for bullet, lists in (
        ("Ran A/B testing", {"missing_and_absent": ["A/B testing"]}),
        ("Built ETLs", {"missing_and_absent": ["ETL"]}),
        ("Led a fifteen-person team", {}),
        ("Cut costs three percent", {}),
        ("Closed 23 deals", {}),
        ("Ran a $4-million budget", {}),
        ("Saved a two-million dollar contract", {}),
        ("Drove two-fold growth", {}),
        ("Drove 3-fold growth", {}),
    ):
        check(cut(bullet, **lists)[0]["role_bullets"] == {}, f"unsupported claim kept: {bullet!r}")
