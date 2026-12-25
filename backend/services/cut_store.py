"""Storage for the saved facet of each application (the application_cuts table).

Routers never write this table directly; they go through these functions so
the JSON encoding, the role snapshot and the version rules live in one place.

`commit_edit` reaches into db's connection and lock. db.execute_atomic returns
only lastrowid, and a version-guarded write has to know whether it matched a
row: a lost race must abort the transaction, not silently succeed. db.py is
kept to the table definition, so the guarded commit lives here.
"""

import asyncio
import hashlib
import json

from services import db

_COLUMNS = (
    "application_id, fields, claim_issues, truthfulness_mode, resume_template, "
    "weak_match, role_snapshot, version, created_at, updated_at"
)

_UPSERT_SQL = """INSERT INTO application_cuts
    (application_id, fields, claim_issues, truthfulness_mode, resume_template,
     weak_match, role_snapshot)
    VALUES ({target}, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(application_id) DO UPDATE SET
      fields = excluded.fields,
      claim_issues = excluded.claim_issues,
      truthfulness_mode = excluded.truthfulness_mode,
      resume_template = excluded.resume_template,
      weak_match = excluded.weak_match,
      role_snapshot = excluded.role_snapshot,
      version = application_cuts.version + 1,
      updated_at = datetime('now')"""

_LAST_INSERT = "(SELECT last_insert_rowid())"

_GUARDED_EDIT_SQL = """UPDATE application_cuts SET
    fields = ?, claim_issues = ?, resume_template = ?, role_snapshot = ?,
    version = version + 1, updated_at = datetime('now')
    WHERE application_id = ? AND version = ?"""


def roles_snapshot(profile: dict) -> dict:
    """Which role each role id named when this cut was saved."""
    return {
        str(role["id"]): {
            "company": role.get("company", ""),
            "title": role.get("title", ""),
            "start": role.get("start", ""),
        }
        for role in profile.get("roles", [])
    }


def roles_key(profile: dict) -> str:
    """A short fingerprint of the roles, in profile order: each role's id and
    the employer it names. A page opened against one key must not save bullets
    against another, because ids can move to other jobs after a Stone edit."""
    entries = [
        [str(role.get("id")), role.get("company", ""), role.get("title", ""), role.get("start", "")]
        for role in profile.get("roles", [])
    ]
    return hashlib.sha256(json.dumps(entries, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def _norm(value) -> str:
    return " ".join(str(value or "").split()).casefold()


def _identity(entry: dict) -> tuple:
    return (_norm(entry.get("company")), _norm(entry.get("title")), _norm(entry.get("start")))


def _company_start(entry: dict) -> tuple:
    return (_norm(entry.get("company")), _norm(entry.get("start")))


def _match(old: dict, entries: list[dict], roles: list[dict]) -> str | None:
    """The current role id this old role is, or None. A match must be unique
    on both sides: one old entry and one current role share the key."""
    for key_of in (_identity, _company_start):
        key = key_of(old)
        old_hits = [entry for entry in entries if key_of(entry) == key]
        new_hits = [role for role in roles if key_of(role) == key]
        if len(old_hits) == 1 and len(new_hits) == 1:
            return str(new_hits[0]["id"])
    return None


def remap_bullets(role_bullets: dict, snapshot: dict, roles: list[dict]) -> tuple[dict, list[dict]]:
    """Re-key saved bullets from the roles they were written for to the
    current profile's role ids. Pure: no reads, no writes.

    Returns (bullets keyed by current role id, dropped). Each dropped entry
    is the old role's snapshot entry plus its `role_id`, for the role that
    is no longer in the profile. A role is matched by company, title and start
    first, then by company and start, and only on a unique match. With no
    snapshot at all, ids are trusted, because that is all there is to go on.
    """
    if not snapshot:
        current = {str(role["id"]) for role in roles}
        kept = {rid: bullets for rid, bullets in role_bullets.items() if rid in current}
        dropped = [{"role_id": rid, "bullets": bullets} for rid, bullets in role_bullets.items() if rid not in current]
        return kept, dropped
    mapped: dict = {}
    dropped: list[dict] = []
    for old_id, bullets in role_bullets.items():
        old = snapshot.get(old_id)
        target = _match(old, list(snapshot.values()), roles) if old is not None else None
        if target is None:
            dropped.append({**(old or {}), "role_id": old_id, "bullets": bullets})
        else:
            mapped[target] = bullets
    return mapped, dropped


def return_unplaced(role_bullets: dict, unplaced: list[dict], roles: list[dict]) -> tuple[dict, list[dict]]:
    """Bullets held for roles that have gone return when the role matches again,
    unless the role already has bullets of its own. Pure.

    Returns (role_bullets with any returned roles added, the entries still unplaced).
    """
    bullets = dict(role_bullets)
    remaining: list[dict] = []
    for entry in unplaced:
        target = _match(entry, unplaced, roles)
        if target is not None and target not in bullets:
            bullets[target] = entry["bullets"]
        else:
            remaining.append(entry)
    return bullets, remaining


def decode(row: dict) -> dict:
    """A stored row as the API presents it: JSON columns decoded."""
    return {
        "application_id": row["application_id"],
        "tailored_fields": json.loads(row["fields"]),
        "claim_issues": json.loads(row["claim_issues"]),
        "truthfulness_mode": row["truthfulness_mode"],
        "resume_template": row["resume_template"],
        "weak_match": bool(row["weak_match"]),
        "role_snapshot": json.loads(row["role_snapshot"] or "{}"),
        "version": row["version"],
    }


async def load(application_id: int) -> dict | None:
    row = await db.fetch_one(
        f"SELECT {_COLUMNS} FROM application_cuts WHERE application_id = ?", (application_id,)
    )
    return decode(row) if row else None


def upsert_statement(
    application_id: int | None,
    fields: dict,
    claim_issues: list,
    truthfulness_mode: str,
    resume_template: str,
    weak_match: bool,
    role_snapshot: dict,
) -> tuple[str, tuple]:
    """Insert or re-cut. With no id, the row belongs to the application the
    statement just inserted in the same transaction: last_insert_rowid() is
    restored after the AFTER INSERT trigger on applications runs, so it still
    names the application, not an application_events row."""
    target = "?" if application_id is not None else _LAST_INSERT
    params = (
        (application_id,) if application_id is not None else ()
    ) + (
        json.dumps(fields, ensure_ascii=False),
        json.dumps(claim_issues, ensure_ascii=False),
        truthfulness_mode,
        resume_template,
        int(weak_match),
        json.dumps(role_snapshot, ensure_ascii=False),
    )
    return _UPSERT_SQL.format(target=target), params


def _commit_edit_sync(guard: tuple, application_update: tuple) -> bool:
    conn = db._get_connection()
    try:
        if conn.execute(*guard).rowcount == 0:
            conn.rollback()
            return False
        conn.execute(*application_update)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return True


async def commit_edit(
    application_id: int,
    expected_version: int,
    fields: dict,
    claim_issues: list,
    resume_template: str,
    role_snapshot: dict,
    application_update: tuple[str, tuple],
) -> bool:
    """Save an edit and the application's new file names in one transaction.

    The cut row is updated first, guarded by the version the caller read. If
    no row matched, another write got there first: the transaction is rolled
    back and False is returned, leaving the applications row untouched.
    """
    guard = (
        _GUARDED_EDIT_SQL,
        (
            json.dumps(fields, ensure_ascii=False),
            json.dumps(claim_issues, ensure_ascii=False),
            resume_template,
            json.dumps(role_snapshot, ensure_ascii=False),
            application_id,
            expected_version,
        ),
    )
    async with db._lock:
        return await asyncio.to_thread(_commit_edit_sync, guard, application_update)
