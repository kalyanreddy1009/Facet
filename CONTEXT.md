# Facet — orientation brief

**Read `OVERVIEW.md` first** — it is the single dense picture of the whole app
and it is kept current. This file expands its §3–§5 (services, API, data model)
for an agent that needs more than the brief. Where the two disagree, OVERVIEW
is newer; fix this file rather than trusting it.

Read alongside `README.md` (user-facing overview), `AUTONOMY.md` (how to
work here), `workspace/RULES.md` (AI truthfulness contract), `CHANGELOG.md`.

## 1. What it is, in one paragraph

A **local-only job-search assistant**. One "Stone" — a permanent, honest
record of the user's real background (`workspace/profile.json`) — gets "cut"
into a tailored resume, cover letter, and recruiter pitch per job. Runs
entirely on the user's machine: SQLite, no cloud, no accounts, no telemetry.
The domain metaphor is gemcutting and it is load-bearing in the code and
copy: **Stone** = profile, **Rough** = the raw pool of gathered postings,
**Facet** = one tailored application, **Cabinet** = the tracker.

## 2. Stack and layout

| Piece | What |
|---|---|
| `frontend/` | Next.js 16 (app router), React 19, TypeScript 6, Tailwind 4, framer-motion, recharts, lucide-react. Port 3000. Needs Node 22.6+. |
| `backend/` | FastAPI + uvicorn, Python **3.11+** (venv at `backend/.venv`; interpreter at `bin/python` on Linux, `python.exe` at the venv root on the old Windows conda layout). Port 8000. |
| `data/` | `tracker.db` (SQLite, WAL), `settings.json` (API keys), `feeds.json`, `logs/facet.log`, `exports/`. Gitignored. Relocatable via `FACET_DATA_DIR`. |
| `workspace/` | `profile.json`, `master_resume.md`, `RULES.md`, and the agy file-handoff scratch (`job_description.md`, `tailored_fields.json`). Gitignored. Relocatable via `FACET_WORKSPACE_DIR`. |
| `templates/` | `resumes/` — the seven resume templates, HTML + DOCX, and `_base.html` which owns every ATS-critical decision. Plus `cover_letter_template.html` and the superseded `resume_template.*`. |
| `extension/` | Chrome MV3 "Apply Assist" — fills forms, never submits. Selector maps for greenhouse/lever/workday/linkedin. |
| Launch | `python run.py` builds and serves production; `--dev` for dev servers, `--build` to force a rebuild, `--setup` to install only. Docker compose also supported. |

**Every path comes from `backend/services/paths.py`.** Nothing computes its
own location from `__file__` — that hardcoded "data lives inside the repo",
which is wrong for a host serving several people. Defaults reproduce the
in-repo layout exactly, so an unconfigured checkout behaves as it always has.

**Two optional external deps, both degrade gracefully and are reported on
`/status` rather than crashing:** the `agy` (Antigravity) CLI — *all* AI
features — and WeasyPrint's native Pango/Cairo libs — PDF/DOCX export only.

## 3. Backend — services (`backend/services/`)

- `db.py` — schema + migrations. Migration story is deliberately just
  `ALTER TABLE ADD COLUMN` driven by the `_POSTING_COLUMNS` dict; an existing
  `tracker.db` must keep working without a rebuild. All DB calls are async
  wrappers around a lock + threadpool.
- `matching.py` — cheap local keyword-overlap scoring, no embeddings, no agy.
  `posting_match_score` (0–100, ranks The Rough, ceiling `MATCH_CEILING=8`),
  `posting_match_terms` (the evidence behind it), `keyword_overlap_score`
  (raw fraction, used for the tailor pre-check). Matches **whole tokens**, not
  substrings, with equivalences declared by name in `ALIASES` — see
  `OVERVIEW.md` §6 before changing any of it.
- `job_sources.py` — provider adapters + normalization. Keyless/always-on:
  RemoteOK, Arbeitnow, Jobicy, Himalayas. Key-optional: **Jooble** (this is
  the one that reaches LinkedIn/Indeed/Naukri listings), **Adzuna**.
- `feed_ingest.py` — RSS/alert feeds + provider results → upsert into
  `seen_postings` keyed on `posting_hash`, scored on the way in.
- `agy_runner.py` — see §6, the sharp edges live here. Also stages each run's
  inputs in its own directory (`prepare_job_dir`) and holds a cross-process
  lock around the subprocess.
- `jobs.py` — the work queue. agy runs are enqueued, not awaited on the
  request. Separate database (`data/queue.db`) from `tracker.db` on purpose:
  operational state that can be truncated vs. the user's record.
- `filelock.py` — portable advisory lock (`fcntl` / `msvcrt`), so agy stays
  serialized across processes rather than just across coroutines.
- `retention.py` — daily sweep. Only ever removes **unreferenced** exports
  and aged-out job rows; anything attached to an `applications` row is part
  of the record and is never touched. Fails closed: an unreadable or missing
  database keeps everything. Quotas warn, never delete.

**`backend/control/`** is a second entrypoint, not a second project: the
admin portal and user lifecycle for a multi-user host (`PLAN.md`). Run it
with `backend/.venv/bin/python -m control.app` → http://127.0.0.1:9000.
`store.py` owns `control.db` (users, audit), `provision.py` the
create/suspend/export/delete pipeline, `runtime.py` systemd/docker command
building, `cloudflare.py` tunnel ingress + Access, `backup.py` backup/verify/
restore, `admin.html` the whole UI as one self-contained page. It reads user
databases read-only and never writes to them.

`python -m control.backup` is the **restore drill**: it creates an account,
fills it, backs it up, destroys it, restores it and checks the rows came
back. An untested backup is not a backup, so it runs like any other check.
- `docgen.py` — profile + tailored fields → resume PDF/DOCX + cover letter PDF.
- `scheduler.py` — 6-hour poll of every source, first pull ~10s after launch.
- `health.py` — every `/status` check, executed for real, no caching.
- `parser.py`, `calendar_sync.py`, `settings_store.py`, `logging_setup.py`.

## 4. API surface (all under `/api`; every route is listed in `OVERVIEW.md` §8)

- `feeds.py` — **the job search.** `GET /jobs` (filter/sort/paginate, all in
  SQL), `GET /jobs/facets` (counts per filter value, computed against the
  *other* active filters), `POST /jobs/search` (live fetch), `GET/POST/DELETE
  /feeds`, `/feeds/builder`, `/feeds/sync`, `/rough/{id}/promote|dismiss|
  restore`, `GET/PUT /settings`. `GET /rough` is a legacy plain ranked list.
- `tailor.py` — `POST /tailor` validates and returns **202 + `job_id`**; the
  pipeline runs on the queue. `run_tailor_job` is the handler.
- `queue.py` — `GET /queue` (stats, metrics, recent), `GET /queue/{id}` (poll
  this), `DELETE /queue/{id}` (cancels queued *or* running — a running job
  has its agy process tree killed first), `GET /retention` (dry-run preview).
- `resume.py` — `/profile`, `/resume/import`, `/resume/master` (GET+POST),
  `/resume/extraction-status`.
- `tracker.py` — applications/contacts/interviews CRUD, `/tracker/export` (CSV or JSON),
  `/dashboard/summary`,
  file downloads (`resume-file`, `docx-file`, `cover-letter-file`).
- `calendar.py` — ICS config/sync + interview *suggestions* (always confirmed
  by a human, never written straight into `interviews`).
- `cuts.py` — the saved facet of an application: `GET`/`PATCH
  /applications/{id}/cut` (PATCH is versioned and refuses a stale save),
  `POST .../cut/preview` (renders one edit, writes nothing), `POST
  .../cut/regenerate` (one section, 202 + `job_id`, through agy).
- `progress.py` — `GET`/`PUT /onboarding` (the first-run checklist and its
  dismissal) and `GET /skill-gaps` (missing skills across saved cuts).
- `status.py` — `/status`, `/status/logs`.

Middleware: CORS, GZip, `RequestLogMiddleware` (per-route p50/p95/max, feeds
`/status`). In Docker, Next rewrites `/api/*` to the backend, so nothing is
cross-origin and `BACKEND_ORIGIN` is a **build arg**, not runtime.

## 5. Data model (`seen_postings` is the one to know)

`seen_postings` doubles as the dedup index *and* the display row — a
posting's hash and its card are the same real-world thing. Columns:
`posting_hash` (UNIQUE), `dedup_key` (indexed; The Rough groups on it), `source_feed`, `source`, `company`, `title`,
`posting_url`, `posted_date`, `summary`, `match_score`, `match_terms`,
`location`, `remote`, `employment_type`, `salary_min/max/currency`, `tags`,
`first_seen_at`, `last_seen_at`, `promoted`, `dismissed`.
`tags` and `match_terms` are JSON-encoded TEXT, decoded in the router.

Others: `applications` (status ∈ `Saved, Cut, Set, Interviewing, Rejected,
Offer`), `application_events` (append-only status history, written by SQLite
trigger rather than by the routers — `OVERVIEW.md` §5), `contacts`,
`interviews`, `suggested_interviews`, `application_cuts` (one row per
application: the saved facet, versioned, with `role_snapshot`).

`profile.json`: `name`, `contact{email,phone,location,linkedin}`,
`summary_base`, `skills[]`, `roles[]` (each with a stable `id` the tailor
output must key against), `projects[]`, `certifications[]`, `education[]`,
`keywords[]`.

## 6. The `agy` integration — read before touching AI code

`agy -p` **silently produces nothing useful on stdout** when not attached to
a TTY, which is always true for a subprocess. So every call uses a
**file-handoff pattern**: write inputs to `workspace/`, delete any stale
output file, run agy with an instruction naming exactly which file to
read/write and saying not to rely on stdout, then read the result off disk
(300s timeout). Second sharp edge: agy sometimes writes into its own
`~/.gemini/antigravity-cli/scratch/` instead of its launch directory — fixed
by passing `--add-dir <workspace>` on **every** call. Without it the handoff
silently breaks. Env: `FACET_AGY_BIN`, `FACET_AGY_MODEL`, `FACET_AGY_TIMEOUT`.

## 7. The two flows that matter

**Import (once):** resume PDF/DOCX → mechanical parse to markdown → *user
reviews and corrects it* → saved as `master_resume.md` → background agy pass
extracts `profile.json`. `/` is the landing page in every case and never
redirects; its primary button resolves to `/login` or `/tailor` depending on
the session.

**Cut a Facet:** paste or promote a JD → validated and queued (202 + job id;
the browser polls `/api/queue/{id}` and shows position) → local keyword
pre-check (warns on a weak match, never blocks) → agy tailoring under a
truthfulness mode →
`tailored_fields.json` → render PDF/DOCX/cover letter into `data/exports/` →
row in `applications`. User reviews, then marks **Set This Facet** once they
have actually applied.

## 8. Non-negotiable product boundaries (design, not oversight)

- **Nothing scrapes or logs into a job platform.** Postings arrive only via a
  provider's public API, an aggregator's API, or a feed the user subscribed to
  themselves. A scraper would risk *the user's* account ban.
- **Nothing auto-submits an application.** The extension's selector format has
  no `submit_selector` field at all, and no `.click()` on a final control.
- **`profile.json` is the only source of truth about the user.** Employers,
  titles, and dates are never touched. Truthfulness modes: `strict` (default,
  only what's explicit) and `inferred_adjacent` (may claim a skill directly
  implied by a real accomplishment, always reported separately in
  `inferred_skills`, never silently folded into `matching_skills`).
- **Local-only.** No telemetry; keys live in `data/settings.json` or env vars
  and are only ever sent to the provider they belong to, never echoed back.

## 9. Frontend conventions

**Sign-in links.** One row per link in `invites`; issuing a new one does NOT
invalidate an outstanding one, and setting a password kills all of them.
`invite_state()` distinguishes ok / used / expired / unknown, and every caller
must report which — collapsing them into one message is what locked two users
out on 2026-07-29. `accept_invite` validates link → account status → password
quality, in that order, and writes nothing until all three pass. Covered by
`scripts/test_invites.py`.

Pages: `/` (landing, public), `/login` + `/set-password` (auth), `/tailor`
(cut), `/tailor/[id]` (edit a saved cut), `/rough` (job search), `/cabinet`
(application list, editing sheet, calendar, charts), `/stone` (profile, master
resume, skill gaps), `/profile` (account), `/admin` (administrators only),
`/status`. `/test` is a `noindex` proving ground for the landing hero. A
first-run checklist appears on `/rough`, `/cabinet` and `/stone`.
Shared: `components/ui/` (Button, Panel, Sheet, Segmented, EmptyState,
Skeleton, Toaster, NavBar, AccountMenu, LoadingOverlay, AgyHealthBanner,
AmbientShader), `lib/api.ts` (typed client + `ApiError`/`isAborted`),
`lib/useJobs.ts`, `lib/useStatus.ts`, `lib/useSession.ts`, `lib/format.ts`,
`lib/useToasts.tsx`, `lib/motion.ts` (the CSS motion tokens as numbers, for
framer), `lib/handoff.ts` (sessionStorage Rough→Tailor handoff).

`AmbientShader` is the fixed background layer — one fullscreen WebGL fragment
shader, one draw call a frame, mounted once in the root layout. It stops
drawing on `visibilitychange`, draws a single frame under
`prefers-reduced-motion`, and leaves the CSS floor (`body::before`) showing if
the driver refuses a context. Every surface (`.panel`, `.card`, `.chrome`) is
translucent over it; that is what the `--glass-*` tokens tune.
`npm run check` runs `scripts/check-design-system.mjs`, which fails the build
if a component uses a class or `--custom-property` that globals.css never
defines — the failure mode that shipped four unstyled screens in July 2026.

**Design system — enforced by tokens in `app/globals.css`. Dark-first**: the
`:root` values are the dark theme. A light appearance follows
`prefers-color-scheme` through one override block, with no in-app switch, so
read a token from `:root` before assuming a value. The landing page and `/test`
stay dark (`.landing-dark`). Translucent `--glass-*` surfaces sit over a dark
floor, with `--surface-1` as the one opaque tone. **One** accent (cyan `--accent`
`#4fb4dc` as a fill, `--accent-text` `#82d1f1` as ink on dark / `#0a5f80` on
light; the same hue at two lightnesses, because neither value clears AA in both
roles) for the primary action and current state. `check-interface.mjs` contrast-checks
both palettes
only; green/amber/red reserved strictly for status. If it isn't reporting state,
it isn't coloured. `--glint` (cyan) is the single exception, allowed in the
ambient background, the hero, and the travelling `.wordmark` gradient — never on
a control. Depth = 1px border + translucent surface + one neutral shadow — no
glows, no coloured shadows, and no gradient text outside that wordmark. Inter for
UI, JetBrains Mono for numbers. Metadata is middot-separated plain text, not a
wall of pills; badges are rare and mean something.

**Sizing is rem, and that is load-bearing** — it is how the app answers the
reader's browser font setting (Dynamic Type). `--control-h` is `2rem`
(`1.625`/`2.375` for sm/lg), lifting to `2.75rem` under `pointer: coarse`; the
Tailwind type scale runs `0.6875rem`–`2.375rem` against a 16px root. Text
containers take `min-height`, never `height`, so a grown glyph pushes the box
instead of being clipped. `check-design-system.mjs` fails the build on a px
`font-size` or a px entry in the type scale.

Four motion durations (120/200/320/520ms) and four curves, matched to how far the
thing actually moves. All three relevant system settings are answered:
`prefers-reduced-motion` collapses every animation, `prefers-reduced-transparency`
reverts translucency, and `prefers-contrast: more` darkens supporting text to body
ink and takes control borders to full strength — with no layout movement in any of
the three.

Two rules that exist because breaking them shipped bugs: `.btn-cap` is a fixed
20px disc for **one icon**, never a label; and any `backdrop-filter` writes
`-webkit-` **first**, standard second, or the minifier keeps only the prefixed
form and the blur silently does nothing in Firefox.

**Performance is treated as a design constraint:** filter/sort/paginate in
SQLite so the browser holds one page; `content-visibility` on long lists;
debounced input with superseded requests aborted, not raced; optimistic
dismiss with undo. The landing page's WebGL gem (~600KB of three/gsap) was
deliberately replaced with inline SVG + CSS.

## 10. Testing — there is no framework, on purpose

Each non-trivial module carries one runnable check:

```
backend/.venv/bin/python -m services.paths           # path resolution + env overrides
backend/.venv/bin/python -m services.filelock        # cross-process exclusion (spawns a child)
backend/.venv/bin/python -m services.jobs            # queue, claiming, reconciliation
backend/.venv/bin/python -m services.agy_runner      # per-job input staging
backend/.venv/bin/python -m services.retention       # sweeps, quotas, fail-closed
backend/.venv/bin/python -m routers.tracker          # export path boundary
backend/.venv/bin/python -m control.provision        # full user lifecycle, temp root
backend/.venv/bin/python -m control.runtime          # systemd/docker command building
backend/.venv/bin/python -m control.cloudflare       # ingress + Access config
backend/.venv/bin/python -m control.backup           # the restore drill
backend/.venv/bin/python -m services.job_sources     # parsing, offline
backend/.venv/bin/python -m services.matching        # scoring
backend/.venv/bin/python -m services.resume_templates # renders all 7, reads the text back out
backend/.venv/bin/python -m services.logging_setup   # ring buffer + metrics
backend/.venv/bin/python -m services.health          # every status check
backend/.venv/bin/python scripts/check_all.py        # every suite + self-check, one command
cd frontend && npm run check                         # every check in the `check` script in package.json
cd frontend && npx tsc --noEmit && npm run lint && npm run build
node extension/check.mjs                             # manifest, permissions, no-submit gate
```

`scripts/check_all.py` discovers `scripts/test_*.py` by filename, so a new
suite is included the day it is written. It excludes `test_agy_roundtrip.py`,
which needs a live authenticated agy and writes into the real workspace.

Three of those suites had been broken since the multi-user refactor moved the
names they imported (`db.DB_PATH`, `agy_runner.WORKSPACE`). Two of them, while
broken, were also pointed at the *real* database — `test_calendar_sync.py`
opens by DELETEing rows. Any suite must redirect `FACET_DATA_DIR` /
`FACET_WORKSPACE_DIR` / `FACET_QUEUE_DB` **before** its first Facet import, and
then assert the path it got back is under that scratch root. The assert is the
part that matters: the redirect failing silently is what made this survive.

The frontend has three static checks beyond formatting, all in `npm run check`:
`check-design-system.mjs` (every class and custom property resolves),
`check-interface.mjs` (WCAG contrast of every text token against every surface,
form labels, explicit button `type`, icon-button names, `rel` on `_blank`), and
`src/lib/api.check.ts` (the response cache: reuse, invalidation, poll bypass,
dedupe). `check-design-system.mjs` also guards the rem type scale — a px
`font-size` in `globals.css`, or a px entry in `tailwind.config.ts`, fails it.

A fourth, `scripts/check-layout.mjs`, is deliberately *outside* `npm run check`:
it drives Playwright over every route at six widths looking for horizontal
overflow, clipped or misaligned content and page errors, so it needs a server to
point at. Run it against a local port or against production after deploying.

New non-trivial logic adds one `demo()`/`assert` check in the same style.
Don't introduce pytest/jest/vitest without being asked.

## 11. Gotchas that will bite an agent immediately

1. **Use `backend/.venv/bin/python`** — bare `python` on this machine is a
   3.8-era interpreter and dies on `set[str]` subscripting.
2. Port 8000/3000 may already hold a **running production instance**. Check
   with `ss -ltnp` before launching another. And never `pkill -f <name>` to
   clear one — `pkill -f "next-server"` killed the live frontend and 502'd the
   public site for four minutes. Kill by port PID: `lsof -ti:PORT`.
3. `agy` may be absent/unauthenticated. Everything except tailoring and
   extraction must still work; `/status` reports it.
4. Migrations are additive-only via `_POSTING_COLUMNS`. Never rewrite the
   table; existing user DBs must survive.
5. Live DB is real user data (670 postings). `workspace/` and `data/` are
   never to be deleted without explicit permission.
6. **Known open:** `posting_hash` still gives each re-listing its own row, but
   The Rough groups on `dedup_key` (canonical URL + title + company), so
   re-listings with the same URL collapse. Re-listings whose text or URL differs
   can still show twice (e.g. "Senior Python Engineer, EPAM").
