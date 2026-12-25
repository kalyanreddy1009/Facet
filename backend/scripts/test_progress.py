"""The onboarding checklist and cross-application skill gaps, end to end.

    backend/.venv/Scripts/python.exe scripts/test_progress.py

Covers the two read models in routers/progress.py and their pure core in
services/skill_gaps.py: each onboarding step flips from false to true, an
invalid profile is "not done" rather than a 500, dismissing persists, gaps
group case-insensitively and once per application, a skill the profile gains
drops out, the ordering and limits hold, a malformed cut is skipped with a
warning that names only its application id, and the settings write never
persists an API key that came from the environment.

Everything lives in a scratch directory, redirected before anything reads it.
"""

import json
import logging
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Redirect the roots BEFORE importing anything that reads them.
_TMP = Path(tempfile.mkdtemp(prefix="facet-progress-"))
os.environ["FACET_DATA_DIR"] = str(_TMP / "data")
os.environ["FACET_WORKSPACE_DIR"] = str(_TMP / "workspace")
os.environ["FACET_QUEUE_DB"] = str(_TMP / "data" / "queue.db")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import services.db as db  # noqa: E402
from routers import progress  # noqa: E402
from services import paths, settings_store, skill_gaps  # noqa: E402

assert str(_TMP.resolve()) in str(paths.DB_PATH.resolve()), f"not a scratch database: {paths.DB_PATH}"
assert str(_TMP.resolve()) in str(paths.PROFILE_PATH.resolve()), f"not a scratch workspace: {paths.PROFILE_PATH}"
assert str(_TMP.resolve()) in str(paths.SETTINGS_PATH.resolve()), f"not a scratch settings file: {paths.SETTINGS_PATH}"

app = FastAPI()
app.include_router(progress.router)
client = TestClient(app)

checks = 0
FAKE_ENV_KEY = "fake-adzuna-key-for-tests"


def check(condition: bool, label: str) -> None:
    global checks
    assert condition, label
    checks += 1


class CaptureWarnings(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


def run_sql(sql: str, params: tuple = ()) -> None:
    conn = db._get_connection()
    conn.execute(sql, params)
    conn.commit()


def reset_state() -> None:
    """An empty database, no profile, no settings: the state of a new user."""
    for table in ("application_events", "application_cuts", "applications", "seen_postings"):
        run_sql(f"DELETE FROM {table}")
    run_sql("DELETE FROM sqlite_sequence")  # ids restart at 1, so the checks can name them
    paths.PROFILE_PATH.unlink(missing_ok=True)
    paths.SETTINGS_PATH.unlink(missing_ok=True)


def write_profile(profile: object) -> None:
    paths.PROFILE_PATH.parent.mkdir(parents=True, exist_ok=True)
    paths.PROFILE_PATH.write_text(json.dumps(profile), encoding="utf-8")


def steps_by_id(body: dict) -> dict:
    return {step["id"]: step["done"] for step in body["steps"]}


def get_onboarding() -> dict:
    response = client.get("/api/onboarding")
    assert response.status_code == 200, response.text
    return response.json()


def cut(app_id: int, skills: list, company: str = "Acme", role: str = "Engineer") -> dict:
    return {
        "application_id": app_id,
        "company": company,
        "role_title": role,
        "fields": json.dumps({"missing_and_absent": skills}),
    }


PROFILE = {"name": "Jordan Example", "skills": ["Python"], "roles": []}


# ----------------------------------------------------------------- onboarding


def check_onboarding_steps_flip() -> None:
    reset_state()
    body = get_onboarding()
    check(body["steps"] and [s["id"] for s in body["steps"]] == ["stone", "postings", "cut", "sent"],
          "onboarding lists the four steps in order")
    check(set(body) == {"steps", "complete", "dismissed"}, "onboarding response has the contract's keys")
    check(all(done is False for done in steps_by_id(body).values()), "a new user has no step done")
    check(body["complete"] is False and body["dismissed"] is False, "new user is not complete or dismissed")

    write_profile(PROFILE)
    check(steps_by_id(get_onboarding())["stone"] is True, "a valid profile completes the stone step")

    run_sql("INSERT INTO seen_postings (posting_hash, company, title) VALUES ('h1', 'Acme', 'Engineer')")
    check(steps_by_id(get_onboarding())["postings"] is True, "one posting completes the postings step")

    run_sql("INSERT INTO applications (company, role_title) VALUES ('Acme', 'Engineer')")
    check(steps_by_id(get_onboarding())["cut"] is False, "an application with no cut does not complete cut")
    check(steps_by_id(get_onboarding())["sent"] is False, "a Saved event does not complete sent")

    run_sql("INSERT INTO application_cuts (application_id, fields, claim_issues, truthfulness_mode) "
            "VALUES (1, '{}', '[]', 'strict')")
    check(steps_by_id(get_onboarding())["cut"] is True, "a saved cut completes the cut step")

    run_sql("UPDATE applications SET status = 'Set' WHERE id = 1")
    body = get_onboarding()
    check(steps_by_id(body)["sent"] is True, "a Set event completes the sent step")
    check(body["complete"] is True, "all four steps done makes the checklist complete")


def check_pasted_only_onboarding_completes() -> None:
    # --- a job description pasted into a cut, never synced, still completes the postings step
    reset_state()
    write_profile(PROFILE)
    run_sql("INSERT INTO applications (company, role_title, job_description) "
            "VALUES ('Acme', 'Engineer', 'We need Python engineers')")
    run_sql("INSERT INTO application_cuts (application_id, fields, claim_issues, truthfulness_mode) "
            "VALUES (1, '{}', '[]', 'strict')")
    run_sql("UPDATE applications SET status = 'Set' WHERE id = 1")
    body = get_onboarding()
    check(steps_by_id(body)["postings"] is True, "a cut with no synced posting completes the postings step")
    check(body["complete"] is True, "a pasted-only onboarding completes")


def check_settings_survive_corruption() -> None:
    # --- review 2: an unreadable settings file is kept aside, never overwritten
    from services import settings_store

    bad = paths.SETTINGS_PATH.with_name(paths.SETTINGS_PATH.name + ".bad")
    bad.unlink(missing_ok=True)
    original = '{"resume_template": "zurich", "bad json'
    paths.SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    paths.SETTINGS_PATH.write_text(original, encoding="utf-8")
    check(settings_store.load_settings()["resume_template"] == "chicago", "settings: corrupt JSON loads defaults")
    settings_store.save_settings({"onboarding_dismissed": True})
    check(bad.read_text(encoding="utf-8") == original, "settings: corrupt JSON is copied aside as .bad")
    check(json.loads(paths.SETTINGS_PATH.read_text(encoding="utf-8"))["onboarding_dismissed"] is True,
          "settings: a save after corruption writes a valid file")

    bad.unlink(missing_ok=True)
    paths.SETTINGS_PATH.write_bytes(b'\xff\xfe{"resume_template": "zurich"}')
    check(settings_store.load_settings()["resume_template"] == "chicago", "settings: non-UTF-8 loads defaults")
    settings_store.save_settings({"onboarding_dismissed": False})
    check(bad.read_bytes() == b'\xff\xfe{"resume_template": "zurich"}', "settings: non-UTF-8 is kept byte for byte")

    paths.SETTINGS_PATH.unlink()
    paths.SETTINGS_PATH.write_text(json.dumps({"resume_template": "zurich", "default_location": "Pune"}),
                                   encoding="utf-8")
    settings_store.save_settings({"onboarding_dismissed": True})
    saved = json.loads(paths.SETTINGS_PATH.read_text(encoding="utf-8"))
    check(saved["resume_template"] == "zurich" and saved["default_location"] == "Pune",
          "settings: a normal save keeps the other keys")

    paths.SETTINGS_PATH.unlink()
    paths.SETTINGS_PATH.mkdir()
    try:
        settings_store.save_settings({"onboarding_dismissed": True})
        refused = False
    except OSError:
        refused = True
    finally:
        paths.SETTINGS_PATH.rmdir()
    check(refused, "settings: a read error stops a save rather than overwriting")
    check(not list(paths.SETTINGS_PATH.parent.glob(".settings-*.tmp")), "settings: no temp file is left behind")


def check_cut_step_from_documents() -> None:
    reset_state()
    run_sql("INSERT INTO applications (company, role_title, docx_path) VALUES ('Beta', 'Lead', 'x.docx')")
    check(steps_by_id(get_onboarding())["cut"] is True, "a docx_path alone completes the cut step")

    reset_state()
    run_sql("INSERT INTO applications (company, role_title, resume_path) VALUES ('Beta', 'Lead', 'r.pdf')")
    check(steps_by_id(get_onboarding())["cut"] is True, "a resume_path alone completes the cut step")


def check_sent_only_counts_real_statuses() -> None:
    reset_state()
    run_sql("INSERT INTO applications (company, role_title) VALUES ('Gamma', 'Dev')")
    run_sql("UPDATE applications SET status = 'Cut' WHERE id = 1")
    check(steps_by_id(get_onboarding())["sent"] is False, "a Cut event does not count as sent")
    for status in ("Interviewing", "Offer"):
        run_sql("UPDATE applications SET status = ? WHERE id = 1", (status,))
        check(steps_by_id(get_onboarding())["sent"] is True, f"{status} counts as sent")


def check_invalid_profile_is_not_done() -> None:
    reset_state()
    for label, content in (
        ("not JSON", "{not json"),
        ("not an object", json.dumps([1, 2])),
        ("blank name", json.dumps({"name": "   ", "skills": ["Python"]})),
        ("nothing in it", json.dumps({"name": "Jordan"})),
    ):
        paths.PROFILE_PATH.parent.mkdir(parents=True, exist_ok=True)
        paths.PROFILE_PATH.write_text(content, encoding="utf-8")
        response = client.get("/api/onboarding")
        check(response.status_code == 200, f"an invalid profile ({label}) is not a server error")
        check(steps_by_id(response.json())["stone"] is False, f"an invalid profile ({label}) is not done")


def check_dismissed_persists() -> None:
    reset_state()
    response = client.put("/api/onboarding", json={"dismissed": True})
    check(response.status_code == 200, "PUT /api/onboarding accepts a dismissal")
    check(response.json()["dismissed"] is True, "PUT returns the new dismissed value")
    check(set(response.json()) == {"steps", "complete", "dismissed"}, "PUT returns the GET shape")
    check(get_onboarding()["dismissed"] is True, "dismissal survives a fresh GET")
    stored = json.loads(paths.SETTINGS_PATH.read_text(encoding="utf-8"))
    check(stored.get("onboarding_dismissed") is True, "dismissal is stored as onboarding_dismissed")

    response = client.put("/api/onboarding", json={"dismissed": False})
    check(get_onboarding()["dismissed"] is False, "dismissal can be undone")

    response = client.put("/api/onboarding", json={"dismissed": "maybe"})
    check(response.status_code == 422, "a non-boolean dismissal is refused as a validation error")


# ---------------------------------------------------------------- skill gaps


def check_grouping_ignores_case_and_takes_common_spelling() -> None:
    cuts = [
        cut(1, ["kubernetes"]),
        cut(2, ["Kubernetes"]),
        cut(3, ["Kubernetes"]),
    ]
    gaps = skill_gaps.aggregate(cuts, None)
    check(len(gaps) == 1, "spellings differing only in case form one gap")
    check(gaps[0]["skill"] == "Kubernetes", "the most frequent spelling is the label")
    check(gaps[0]["count"] == 3, "the count covers every application")


def check_tie_takes_first_seen_spelling() -> None:
    gaps = skill_gaps.aggregate([cut(1, ["terraform"]), cut(2, ["Terraform"])], None)
    check(gaps[0]["skill"] == "terraform", "on a tie the first spelling seen is the label")


def check_counts_once_per_application() -> None:
    gaps = skill_gaps.aggregate([cut(1, ["Kubernetes", "kubernetes", "KUBERNETES"])], None)
    check(gaps[0]["count"] == 1, "repeats within one application count once")
    check(len(gaps[0]["applications"]) == 1, "one application is listed once")


def check_profile_support_excludes_gap() -> None:
    cuts = [cut(1, ["Kubernetes", "Terraform"]), cut(2, ["Kubernetes"])]
    without = {g["skill"] for g in skill_gaps.aggregate(cuts, {"name": "Jordan", "skills": ["Python"]})}
    check({"Kubernetes", "Terraform"} <= without, "a skill the profile lacks is a gap")

    with_skill = {
        g["skill"]
        for g in skill_gaps.aggregate(cuts, {"name": "Jordan", "skills": ["Python", "Kubernetes"]})
    }
    check("Kubernetes" not in with_skill, "a skill the profile gains leaves the gaps")
    check("Terraform" in with_skill, "other gaps stay when the profile gains one skill")


def check_order_counts_then_label() -> None:
    cuts = [
        cut(1, ["Zig", "rust", "Go", "Ansible"]),
        cut(2, ["Zig", "Ansible"]),
    ]
    order = [g["skill"] for g in skill_gaps.aggregate(cuts, None)]
    check(order == ["Ansible", "Zig", "Go", "rust"],
          f"gaps sort by count, then label A-Z ignoring case; got {order}")


def check_limits_on_gaps_and_applications() -> None:
    cuts = [cut(i, [f"Tool{i:02d}"]) for i in range(1, 26)]
    check(len(skill_gaps.aggregate(cuts, None)) == 20, "at most 20 gaps are returned")

    many = [cut(i, ["Kubernetes"]) for i in range(1, 8)]
    gap = skill_gaps.aggregate(many, None)[0]
    check(gap["count"] == 7, "the count is the full number, past the application limit")
    check([a["id"] for a in gap["applications"]] == [7, 6, 5, 4, 3],
          "at most five applications, newest id first")
    check(gap["applications"][0] == {"id": 7, "company": "Acme", "role_title": "Engineer"},
          "each application carries id, company and role title")


def check_malformed_cuts_are_skipped_and_logged() -> None:
    handler = CaptureWarnings()
    logger = logging.getLogger("facet")
    logger.addHandler(handler)
    try:
        cuts = [
            cut(1, ["Kubernetes"]),
            {"application_id": 2, "company": "Bad", "role_title": "Bad", "fields": "{not json SECRET"},
            {"application_id": 3, "company": "Bad", "role_title": "Bad", "fields": json.dumps([1])},
            {"application_id": 4, "company": "Bad", "role_title": "Bad",
             "fields": json.dumps({"missing_and_absent": "Kubernetes"})},
            {"application_id": 5, "company": "Bad", "role_title": "Bad",
             "fields": json.dumps({"missing_and_absent": ["Kubernetes", 9]})},
        ]
        gaps = skill_gaps.aggregate(cuts, None)
    finally:
        logger.removeHandler(handler)

    check(gaps == [{"skill": "Kubernetes", "count": 1,
                    "applications": [{"id": 1, "company": "Acme", "role_title": "Engineer"}]}],
          "malformed rows contribute nothing and the good row still counts")
    skipped = [m for m in handler.messages if "skill gaps" in m]
    check(len(skipped) == 4, f"each malformed row logs one warning; got {len(skipped)}")
    check(all(any(str(app_id) in m for m in skipped) for app_id in (2, 3, 4, 5)),
          "each warning names its application id")
    check(not any("SECRET" in m for m in handler.messages), "warnings never echo the row's contents")


def check_skill_gaps_endpoint() -> None:
    reset_state()
    write_profile(PROFILE)
    run_sql("INSERT INTO applications (company, role_title) VALUES ('Acme', 'Engineer')")
    run_sql("INSERT INTO applications (company, role_title) VALUES ('Beta', 'Lead')")
    run_sql("INSERT INTO application_cuts (application_id, fields, claim_issues, truthfulness_mode) "
            "VALUES (1, ?, '[]', 'strict')", (json.dumps({"missing_and_absent": ["Kubernetes"]}),))
    run_sql("INSERT INTO application_cuts (application_id, fields, claim_issues, truthfulness_mode) "
            "VALUES (2, '{broken', '[]', 'strict')")

    response = client.get("/api/skill-gaps")
    check(response.status_code == 200, "GET /api/skill-gaps answers 200 with a malformed row present")
    body = response.json()
    check(body["based_on"] == 2, "based_on counts the saved cuts read")
    check(body["gaps"] == [{"skill": "Kubernetes", "count": 1,
                            "applications": [{"id": 1, "company": "Acme", "role_title": "Engineer"}]}],
          f"the endpoint returns the aggregated gaps; got {body['gaps']}")


# ------------------------------------------------------------------ settings


def check_save_settings_does_not_persist_env_keys() -> None:
    reset_state()
    os.environ["ADZUNA_APP_KEY"] = FAKE_ENV_KEY
    try:
        paths.SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
        paths.SETTINGS_PATH.write_text(json.dumps({"jooble_key": "stored-jooble"}), encoding="utf-8")

        merged = settings_store.save_settings({"default_location": "Pune"})

        on_disk = paths.SETTINGS_PATH.read_text(encoding="utf-8")
        check(FAKE_ENV_KEY not in on_disk, "an environment API key is never written to settings.json")
        stored = json.loads(on_disk)
        check("adzuna_app_key" not in stored, "the environment key does not appear as a stored key")
        check(stored.get("jooble_key") == "stored-jooble", "a key already in the file is kept")
        check(stored.get("default_location") == "Pune", "the patch is stored")
        check(merged["adzuna_app_key"] == FAKE_ENV_KEY, "the returned settings still carry the env value")
        check(merged["jooble_key"] == "stored-jooble", "the returned settings carry the file's keys")
    finally:
        del os.environ["ADZUNA_APP_KEY"]


def main() -> None:
    check_onboarding_steps_flip()
    check_cut_step_from_documents()
    check_settings_survive_corruption()
    check_pasted_only_onboarding_completes()
    check_sent_only_counts_real_statuses()
    check_invalid_profile_is_not_done()
    check_dismissed_persists()
    check_grouping_ignores_case_and_takes_common_spelling()
    check_tie_takes_first_seen_spelling()
    check_counts_once_per_application()
    check_profile_support_excludes_gap()
    check_order_counts_then_label()
    check_limits_on_gaps_and_applications()
    check_malformed_cuts_are_skipped_and_logged()
    check_skill_gaps_endpoint()
    check_save_settings_does_not_persist_env_keys()
    print(f"test_progress: {checks} checks passed")


if __name__ == "__main__":
    db.init_db()
    main()
