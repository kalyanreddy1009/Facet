/** Runnable self-check for the Cabinet tracker helpers:  npm run check
 *  Node 22.6+ strips the types itself. Throws on the first failure, so a
 *  broken helper fails the run rather than printing a warning. */
import type { Application } from "./api.ts";
import {
  applicationPayload,
  blankToNull,
  changedFields,
  draftFromApplication,
  interviewPatch,
  rebaseDraft,
  filterApplications,
  fromLocalInput,
  safeUrl,
  toLocalInput,
} from "./tracker.ts";

function assert(condition: boolean, message: string): void {
  if (!condition) throw new Error(`tracker check failed: ${message}`);
}

function application(overrides: Partial<Application>): Application {
  return {
    id: 1,
    company: "Acme",
    role_title: "Engineer",
    target_role: null,
    job_description: null,
    ats_score: null,
    resume_path: null,
    docx_path: null,
    cover_letter_path: null,
    recruiter_summary: null,
    status: "Saved",
    job_url: null,
    company_domain: null,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    notes: null,
    has_cut: false,
    ...overrides,
  };
}

const apps: Application[] = [
  application({ id: 1, company: "Zeta", role_title: "Designer", status: "Set", ats_score: 40, updated_at: "2026-03-01T10:00:00Z" }),
  application({ id: 2, company: "acme", role_title: "Backend Engineer", status: "Rejected", ats_score: 90, updated_at: "2026-05-01T10:00:00Z", notes: "referred by Priya" }),
  application({ id: 3, company: "Beta", role_title: "Analyst", status: "Interviewing", ats_score: null, updated_at: "2026-04-01 10:00:00" }),
  application({ id: 4, company: "Gamma", role_title: "Writer", status: "Saved", ats_score: 70, updated_at: "2026-02-01T10:00:00Z" }),
];

function demo(): void {
  // Filtering. Query matches company, role and notes, case-insensitively.
  const byNote = filterApplications(apps, { query: "  PRIYA ", status: "all", sort: "recent" });
  assert(byNote.length === 1 && byNote[0].id === 2, "notes are searched");
  const byRole = filterApplications(apps, { query: "analyst", status: "all", sort: "recent" });
  assert(byRole.length === 1 && byRole[0].id === 3, "role title is searched");

  // "active" hides Rejected and nothing else.
  const active = filterApplications(apps, { query: "", status: "active", sort: "recent" });
  assert(active.every((a) => a.status !== "Rejected") && active.length === 3, "active excludes Rejected");

  const exact = filterApplications(apps, { query: "", status: "Saved", sort: "recent" });
  assert(exact.length === 1 && exact[0].id === 4, "a single status filters exactly");

  // The input array is not reordered.
  const before = apps.map((a) => a.id).join(",");
  filterApplications(apps, { query: "", status: "all", sort: "company" });
  assert(apps.map((a) => a.id).join(",") === before, "filter does not mutate its input");

  // Recent: updated_at descending, with the SQLite form read as UTC.
  const recent = filterApplications(apps, { query: "", status: "all", sort: "recent" });
  assert(recent.map((a) => a.id).join(",") === "2,3,1,4", `recent order was ${recent.map((a) => a.id)}`);

  // Clarity: highest first, unscored last.
  const clarity = filterApplications(apps, { query: "", status: "all", sort: "clarity" });
  assert(clarity.map((a) => a.id).join(",") === "2,4,1,3", `clarity order was ${clarity.map((a) => a.id)}`);

  // Company: case-insensitive alphabetical.
  const company = filterApplications(apps, { query: "", status: "all", sort: "company" });
  assert(company.map((a) => a.company).join(",") === "acme,Beta,Gamma,Zeta", "company order");

  // Local datetime round trip, including a value that crosses midnight.
  const crossing = "2026-12-31T23:45";
  const iso = fromLocalInput(crossing);
  assert(iso !== null, "a valid local value parses");
  assert(toLocalInput(iso) === crossing, `round trip lost ${crossing}`);
  const nextDay = "2027-01-01T00:15";
  assert(toLocalInput(fromLocalInput(nextDay)) === nextDay, "round trip after midnight");
  assert(fromLocalInput("") === null, "empty is null");
  assert(fromLocalInput("2026-02-31T10:00") === null, "impossible day is rejected, not rolled over");
  assert(fromLocalInput("not a date") === null, "garbage is null");
  assert(toLocalInput(null) === "", "null stores nothing");
  assert(toLocalInput("nonsense") === "", "bad stored value shows nothing");

  // URLs: only http and https reach an href.
  assert(safeUrl("https://example.com/in/x") === "https://example.com/in/x", "https passes");
  assert(safeUrl("  http://a.b  ") === "http://a.b", "http passes, trimmed");
  assert(safeUrl("javascript:alert(1)") === null, "javascript blocked");
  assert(safeUrl("data:text/html,hi") === null, "data blocked");
  assert(safeUrl("acme.com") === null, "scheme-less input is not a link");
  assert(safeUrl(null) === null && safeUrl("   ") === null, "empty is null");

  assert(blankToNull("  ") === null && blankToNull(" x ") === "x", "blank to null");

  // Changed fields: only differences, and a null clearing a value counts.
  const original = { company: "Acme", notes: "a", job_url: null as string | null };
  const diff = changedFields(original, { company: "Acme", notes: "b", job_url: null });
  assert(Object.keys(diff).join(",") === "notes" && diff.notes === "b", "only the changed key");
  const cleared = changedFields({ notes: "a" as string | null }, { notes: null });
  assert("notes" in cleared && cleared.notes === null, "clearing sends null");
  assert(Object.keys(changedFields(original, { ...original })).length === 0, "no change sends nothing");

  // Draft round trip: an untouched application produces no changes.
  const base = application({ notes: "  keep  ", company_domain: "acme.com" });
  const payload = applicationPayload(draftFromApplication(base));
  assert(Object.keys(changedFields(payload, applicationPayload(draftFromApplication(base)))).length === 0, "untouched draft is unchanged");
  assert(payload.notes === "keep" && payload.job_url === null, "payload trims and nulls blanks");

  // Rebase: an untouched field follows the stored value; an edited one stays.
  const oldBase = draftFromApplication(application({ status: "Saved", notes: "old" }));
  const newBase = draftFromApplication(application({ status: "Cut", notes: "new" }));
  const typed = { ...oldBase, notes: "my own words" };
  const rebased = rebaseDraft(oldBase, newBase, typed);
  assert(rebased.status === "Cut", "an untouched status follows the background change");
  assert(rebased.notes === "my own words", "an edited note is kept");
  assert(rebaseDraft(oldBase, newBase, oldBase).notes === "new", "an untouched draft takes the new base");

  // Interview patch: diffed against the snapshot taken when the form opened.
  const opened = { round_name: "Phone", scheduled_local: "2026-12-31T23:45", contact_id: 4, notes: null, completed: false, outcome: null };
  assert(Object.keys(interviewPatch(opened, { ...opened })).length === 0, "an untouched form sends nothing");
  const typedNote = interviewPatch(opened, { ...opened, notes: "bring the portfolio" });
  assert(Object.keys(typedNote).join(",") === "notes" && typedNote.notes === "bring the portfolio", "only the typed field is sent");
  const moved = interviewPatch(opened, { ...opened, scheduled_local: "2027-01-01T00:15" });
  assert(typeof moved.scheduled_at === "string" && moved.scheduled_at === fromLocalInput("2027-01-01T00:15"), "a moved time is sent as an instant");
  assert(!("scheduled_at" in interviewPatch(opened, { ...opened, notes: "x" })), "an untouched time is never resent");
  const clearedContact = interviewPatch(opened, { ...opened, contact_id: null });
  assert("contact_id" in clearedContact && clearedContact.contact_id === null, "clearing a contact sends null");

  console.log("tracker: all checks passed");
}

demo();
