"""SQLite access for tracker.db — the Cabinet's applications/contacts/
interviews tables (Section 10), plus seen_postings (Section 9's feed dedup).

One connection per user, each serialized behind a single asyncio.Lock and run
in a thread, stands in for "a small connection pool" (Section 14) — SQLite
itself only supports one writer at a time, so a real multi-connection pool
buys nothing here; this just keeps every call off the event loop.

Multi-user
----------
Each user has their own `tracker.db`, so isolation is a property of the
filesystem rather than of every query carrying a `WHERE user_id = ?`. One
forgotten clause in a shared-table design shows someone a colleague's job
applications; here the equivalent mistake cannot be written.

Connections are cached per user because opening one is cheap but not free,
and because the `dedup_key` function has to be registered on each.

**Queries dispatch with `asyncio.to_thread`, not `run_in_executor`.** That is
load-bearing: `run_in_executor` does not carry ContextVars into the worker
thread, so every query would resolve `paths.DB_PATH` with no user current and
quietly read the wrong database. `to_thread` copies the calling context.
"""

import asyncio
import sqlite3
import threading

from services import paths

_connections: dict[str | None, sqlite3.Connection] = {}
_lock = asyncio.Lock()
# The scheduled sync migrates on its own connection, in its own thread. Two
# migrations at once would both add the same missing column.
_schema_lock = threading.Lock()


def apply_pragmas(conn: sqlite3.Connection) -> None:
    """WAL + a real page cache is the difference between The Rough feeling
    instant and feeling like a database. Applied to every connection,
    including the one the scheduler thread opens for itself."""
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA temp_store = MEMORY")
    conn.execute("PRAGMA cache_size = -131072")  # ~128MB
    conn.execute("PRAGMA busy_timeout = 5000")
    # Read pages straight out of the page cache the kernel already holds,
    # with no copy into SQLite's own buffer. A tracker.db is a couple of MB,
    # so in practice this maps all of it and reads stop touching the syscall
    # boundary at all. SQLite allocates the cache lazily — the 128MB above is
    # a ceiling for a database that grows, not memory taken at startup.
    conn.execute("PRAGMA mmap_size = 268435456")  # 256MB ceiling



def _get_connection() -> sqlite3.Connection:
    """The current user's connection, opened and schema-initialised on demand.

    Keyed by user rather than by path: two users can never collide on a cache
    entry even if a future layout gave them the same filename.
    """
    user = paths.get_user()
    conn = _connections.get(user)
    if conn is None:
        db_path = paths.DB_PATH
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        apply_pragmas(conn)
        # SQLite has no REGEXP, and the repost-suffix rule needs one. Registering
        # the same Python function the ingest side uses keeps one definition of
        # "these two rows are the same posting" instead of a SQL re-implementation
        # that drifts. Imported here, not at module scope: job_sources imports db.
        from services.job_sources import dedup_key

        conn.create_function("dedup_key", 3, dedup_key, deterministic=True)
        _connections[user] = conn
        # A new user's database is empty until this runs. Doing it here rather
        # than at startup is what lets a user be added without a restart.
        _create_schema(conn)
    return conn


def close_user(user: str | None) -> bool:
    """Close and forget one user's connection.

    Needed before their directory moves: an open SQLite handle follows the
    inode, so a deleted account would keep being written to inside the grave
    while the next request opened a fresh empty database.
    """
    conn = _connections.pop(user, None)
    if conn is None:
        return False
    conn.close()
    return True


def close_all() -> None:
    """Close every cached connection. For tests and shutdown."""
    for conn in _connections.values():
        conn.close()
    _connections.clear()


def init_db():
    """Open and initialise the current user's database.

    The schema work now happens inside `_get_connection`, so this is only the
    explicit entry point kept for startup and the scripts that call it.
    """
    _get_connection()


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Bring a database up to date on a connection the caller opened itself."""
    conn.row_factory = sqlite3.Row  # the migration reads columns by name
    _create_schema(conn)


def _create_schema(conn: sqlite3.Connection) -> None:
    with _schema_lock:
        _apply_schema(conn)


def _apply_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS applications (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          company TEXT NOT NULL,
          role_title TEXT NOT NULL,
          target_role TEXT,
          job_description TEXT,
          ats_score INTEGER,
          resume_path TEXT,
          docx_path TEXT,
          cover_letter_path TEXT,
          recruiter_summary TEXT,
          status TEXT NOT NULL DEFAULT 'Saved',
          job_url TEXT,
          company_domain TEXT,
          created_at TEXT NOT NULL DEFAULT (datetime('now')),
          updated_at TEXT NOT NULL DEFAULT (datetime('now')),
          notes TEXT
        );

        CREATE TABLE IF NOT EXISTS contacts (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          application_id INTEGER NOT NULL REFERENCES applications(id),
          name TEXT NOT NULL,
          role_title TEXT,
          email TEXT,
          phone TEXT,
          linkedin_url TEXT,
          notes TEXT,
          created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS interviews (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          application_id INTEGER NOT NULL REFERENCES applications(id),
          contact_id INTEGER REFERENCES contacts(id),
          round_name TEXT,
          scheduled_at TEXT,
          completed INTEGER NOT NULL DEFAULT 0,
          outcome TEXT,
          notes TEXT,
          created_at TEXT NOT NULL DEFAULT (datetime('now')),
          updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        -- The Rough (Section 9): feed dedup index AND the ranked-postings
        -- queue are the same table — a posting's dedup hash and its display
        -- row are the same real-world thing, no reason to split them.
        CREATE TABLE IF NOT EXISTS seen_postings (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          posting_hash TEXT UNIQUE NOT NULL,
          source_feed TEXT,
          company TEXT,
          title TEXT,
          posting_url TEXT,
          posted_date TEXT,
          summary TEXT,
          match_score REAL,
          first_seen_at TEXT NOT NULL DEFAULT (datetime('now')),
          promoted INTEGER NOT NULL DEFAULT 0,
          dismissed INTEGER NOT NULL DEFAULT 0
        );

        -- Status history. `applications.status` holds only where a thing is
        -- now, which is enough to draw a list and not enough to answer the
        -- question people actually have: what happened, and when did it stop.
        -- Without this the Cabinet's funnel had to *infer* that anything
        -- currently 'Offer' must once have been 'Set', and had to drop
        -- rejections from the maths entirely, because a rejected row cannot
        -- say which stage it was rejected from.
        --
        -- Append-only by construction: nothing in the app updates or deletes
        -- a row here. `status` is deliberately not constrained to a fixed
        -- vocabulary — a CHECK would turn adding a status into a table
        -- rebuild, and this table's job is to record what happened, including
        -- a value a later version of the app invented.
        CREATE TABLE IF NOT EXISTS application_events (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          application_id INTEGER NOT NULL REFERENCES applications(id),
          status TEXT NOT NULL,
          occurred_at TEXT NOT NULL DEFAULT (datetime('now')),
          -- Free text, and the one place a backfilled or inferred row admits
          -- to being one. NULL means "this was observed as it happened".
          note TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_application_events_app
          ON application_events(application_id, occurred_at);

        -- Recorded by trigger rather than by the routers, and that is the
        -- whole point. Status is written from at least two places today —
        -- PATCH /api/applications/{id} and the cutting pipeline's direct
        -- UPDATE ... SET status = 'Cut' — and a history that depends on every
        -- author remembering to append is a history with holes in it. The
        -- database is the one place every write has to pass through.
        CREATE TRIGGER IF NOT EXISTS applications_status_created
        AFTER INSERT ON applications
        BEGIN
          INSERT INTO application_events (application_id, status, occurred_at)
          VALUES (NEW.id, NEW.status, NEW.created_at);
        END;

        -- `IS NOT` rather than `!=`: SQLite's `!=` is NULL for a NULL operand,
        -- so a status going to or from NULL would silently record nothing.
        CREATE TRIGGER IF NOT EXISTS applications_status_changed
        AFTER UPDATE OF status ON applications
        WHEN NEW.status IS NOT OLD.status
        BEGIN
          INSERT INTO application_events (application_id, status)
          VALUES (NEW.id, NEW.status);
        END;

        -- The saved facet of an application: the text of its last cut, so the
        -- person can come back to it, preview it, edit it and regenerate a
        -- section. One row per application; a re-cut upserts it and bumps
        -- `version`, which is how a stale edit from another tab is refused.
        CREATE TABLE IF NOT EXISTS application_cuts (
          application_id INTEGER PRIMARY KEY REFERENCES applications(id),
          fields TEXT NOT NULL,
          claim_issues TEXT NOT NULL,
          truthfulness_mode TEXT NOT NULL,
          resume_template TEXT,
          weak_match INTEGER NOT NULL DEFAULT 0,
          -- {role_id: {company, title, start}} at save time: which role each
          -- bullet set belonged to, so a re-imported Stone cannot misplace it.
          role_snapshot TEXT NOT NULL DEFAULT '{}',
          version INTEGER NOT NULL DEFAULT 1,
          created_at TEXT NOT NULL DEFAULT (datetime('now')),
          updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        -- Calendar-sync suggestions (Section 10) — every match is a guess,
        -- never written straight into `interviews`. A person confirms or
        -- dismisses each one; `dismissed` doubles as "no longer pending"
        -- for both outcomes once a suggestion has been acted on.
        CREATE TABLE IF NOT EXISTS suggested_interviews (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          uid TEXT UNIQUE NOT NULL,
          application_id INTEGER REFERENCES applications(id),
          contact_id INTEGER REFERENCES contacts(id),
          confidence TEXT NOT NULL,
          event_title TEXT,
          scheduled_at TEXT,
          description TEXT,
          raw_attendees TEXT,
          first_seen_at TEXT NOT NULL DEFAULT (datetime('now')),
          dismissed INTEGER NOT NULL DEFAULT 0
        );
        """
    )
    _migrate(conn)
    conn.commit()


# Columns added to seen_postings after the aggregator landed. ALTER TABLE ADD
# COLUMN is the whole migration story here — SQLite makes it free, and an
# existing tracker.db must keep working without being rebuilt.
_POSTING_COLUMNS = {
    "source": "TEXT",
    "location": "TEXT",
    "remote": "INTEGER NOT NULL DEFAULT 0",
    "employment_type": "TEXT",
    "salary_min": "INTEGER",
    "salary_max": "INTEGER",
    "salary_currency": "TEXT",
    "tags": "TEXT",
    "last_seen_at": "TEXT",
    # Which of the Stone's skills this posting mentions — the evidence behind
    # match_score. Written by the same ingest pass that computes the score, so
    # existing rows fill in on the next sync.
    "match_terms": "TEXT",
    # Read-time dedup key: canonical URL + title + company. Stored at ingest so
    # we can group by column instead of calling a Python function per row.
    # Unindexed by default; index added in _migrate when column exists.
    "dedup_key": "TEXT",
}


def _migrate(conn: sqlite3.Connection) -> None:
    # application_cuts is additive too: a database created before role_snapshot
    # existed gains the column, and its rows keep the empty snapshot.
    cut_columns = {row["name"] for row in conn.execute("PRAGMA table_info(application_cuts)")}
    if cut_columns and "role_snapshot" not in cut_columns:
        conn.execute("ALTER TABLE application_cuts ADD COLUMN role_snapshot TEXT NOT NULL DEFAULT '{}'")

    existing = {row["name"] for row in conn.execute("PRAGMA table_info(seen_postings)")}
    for column, decl in _POSTING_COLUMNS.items():
        if column not in existing:
            conn.execute(f"ALTER TABLE seen_postings ADD COLUMN {column} {decl}")

    # Backfill dedup_key for any row still missing one, on every schema open.
    # It must not be guarded by "the column was just added": if the first run
    # is interrupted after the ALTER but before this loop finishes, a guarded
    # backfill never runs again and the NULL keys stay forever. GROUP BY
    # dedup_key then collapses all of those postings into one visible row.
    # Running it unconditionally lets an interrupted first run heal itself.
    from services.job_sources import dedup_key
    rows = conn.execute(
        "SELECT id, posting_url, title, company FROM seen_postings WHERE dedup_key IS NULL"
    ).fetchall()
    conn.executemany(
        "UPDATE seen_postings SET dedup_key = ? WHERE id = ?",
        [(dedup_key(url, title, company), row_id) for row_id, url, title, company in rows],
    )

    # Rows written before the aggregator stored the *feed label* in `company`
    # ("Python.org — Official Job Board" is not an employer) and had no
    # `source` at all. Marking them with the literal 'RSS' — a value the new
    # ingest never writes, since it stores the feed's label there — makes them
    # identifiable exactly once.
    conn.execute("UPDATE seen_postings SET source = 'RSS' WHERE source IS NULL")
    conn.execute("UPDATE seen_postings SET last_seen_at = first_seen_at WHERE last_seen_at IS NULL")

    # ...then drop them. The sync that runs seconds after startup re-ingests
    # the same postings with a real company parsed out. Anything already
    # dismissed or promoted is kept: those carry a decision the person made,
    # and re-adding a dismissed posting would undo it.
    conn.execute("DELETE FROM seen_postings WHERE source = 'RSS' AND dismissed = 0 AND promoted = 0")

    # Seed the status history for applications that predate it.
    #
    # One event per application, and deliberately not a fabricated chain. An
    # application sitting at 'Offer' certainly passed through 'Set' at some
    # point, but nothing here knows when, and inventing three timestamps to
    # make a chart look complete is exactly the kind of confident fiction this
    # app is built not to produce. The note says so, in the row.
    #
    # `occurred_at` uses created_at rather than now, because the one true
    # thing available is when the application was made. The funnel handles the
    # rest by treating the current status as the furthest stage reached — see
    # `routers/tracker.dashboard_summary`.
    conn.execute(
        """INSERT INTO application_events (application_id, status, occurred_at, note)
           SELECT a.id, a.status, a.created_at,
                  'backfilled: status at the time history was added, earlier stages unknown'
             FROM applications a
            WHERE NOT EXISTS (
                  SELECT 1 FROM application_events e WHERE e.application_id = a.id)"""
    )

    conn.executescript(
        """
        CREATE INDEX IF NOT EXISTS idx_postings_rank
          ON seen_postings (dismissed, match_score DESC, posted_date DESC);
        CREATE INDEX IF NOT EXISTS idx_postings_source ON seen_postings (source);
        CREATE INDEX IF NOT EXISTS idx_postings_remote ON seen_postings (remote);
        CREATE INDEX IF NOT EXISTS idx_postings_posted ON seen_postings (posted_date DESC);
        CREATE INDEX IF NOT EXISTS idx_postings_dedup ON seen_postings (dedup_key);
        CREATE INDEX IF NOT EXISTS idx_apps_status ON applications (status, updated_at DESC);
        CREATE INDEX IF NOT EXISTS idx_interviews_app ON interviews (application_id);
        CREATE INDEX IF NOT EXISTS idx_contacts_app ON contacts (application_id);
        """
    )


def _fetch_all_sync(query, params):
    conn = _get_connection()
    cur = conn.execute(query, params)
    return [dict(row) for row in cur.fetchall()]


def _execute_sync(query, params):
    conn = _get_connection()
    cur = conn.execute(query, params)
    conn.commit()
    return cur.lastrowid


# `asyncio.to_thread`, never `loop.run_in_executor`. to_thread copies the
# caller's context into the worker thread; run_in_executor does not. With
# run_in_executor the ContextVar holding the current user arrives unset, every
# query resolves to the no-user database, and nothing raises — the reads just
# come back from the wrong file. See the module docstring.
async def fetch_all(query: str, params: tuple = ()) -> list[dict]:
    async with _lock:
        return await asyncio.to_thread(_fetch_all_sync, query, params)


async def fetch_one(query: str, params: tuple = ()) -> dict | None:
    rows = await fetch_all(query, params)
    return rows[0] if rows else None


async def execute(query: str, params: tuple = ()) -> int:
    """Runs an INSERT/UPDATE/DELETE, returns lastrowid (for INSERTs)."""
    async with _lock:
        return await asyncio.to_thread(_execute_sync, query, params)


def _execute_atomic_sync(statements: list[tuple[str, tuple]]) -> list[int]:
    conn = _get_connection()
    try:
        ids = [conn.execute(query, params).lastrowid for query, params in statements]
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return ids


async def execute_atomic(statements: list[tuple[str, tuple]]) -> list[int]:
    """Runs every statement in one transaction, commits once, and returns the
    lastrowid of each. Any error rolls the whole batch back and re-raises."""
    async with _lock:
        return await asyncio.to_thread(_execute_atomic_sync, statements)
