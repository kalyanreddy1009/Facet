/**
 * Pure helpers for the Cabinet's application list and editor. No React, no
 * fetch, so tracker.check.ts can run them under plain Node.
 */

import type { Application, ApplicationInput } from "./api";

export type Status = Application["status"];

export const STATUSES: Array<{ value: Status; label: string; hint: string }> = [
  { value: "Saved", label: "Saved", hint: "not cut yet" },
  { value: "Cut", label: "Cut", hint: "tailored, not sent" },
  { value: "Set", label: "Set", hint: "sent" },
  { value: "Interviewing", label: "Interviewing", hint: "someone replied" },
  { value: "Offer", label: "Offer", hint: "they said yes" },
  { value: "Rejected", label: "Rejected", hint: "closed" },
];

export type StatusFilter = Status | "all" | "active";
export type SortKey = "recent" | "company" | "clarity";

export interface FilterOptions {
  query: string;
  status: StatusFilter;
  sort: SortKey;
}

/** Sorting key for a stored instant; unparseable values sort as oldest. */
function instant(value: string): number {
  return instantOrNull(value)?.getTime() ?? 0;
}

function matchesStatus(app: Application, status: StatusFilter): boolean {
  if (status === "all") return true;
  if (status === "active") return app.status !== "Rejected";
  return app.status === status;
}

function matchesQuery(app: Application, needle: string): boolean {
  if (!needle) return true;
  return [app.company, app.role_title, app.notes ?? ""].some((field) =>
    field.toLowerCase().includes(needle)
  );
}

/** Clarity sorts highest first with unscored rows last, so a new application
 *  without a score never floats above one that has earned a number. */
function compareBy(sort: SortKey): (a: Application, b: Application) => number {
  if (sort === "company") return (a, b) => a.company.localeCompare(b.company);
  if (sort === "clarity") {
    return (a, b) => {
      if (a.ats_score === null && b.ats_score === null) return 0;
      if (a.ats_score === null) return 1;
      if (b.ats_score === null) return -1;
      return b.ats_score - a.ats_score;
    };
  }
  return (a, b) => instant(b.updated_at) - instant(a.updated_at);
}

/** Returns a new array; the input is never reordered. */
export function filterApplications(
  apps: readonly Application[],
  options: FilterOptions
): Application[] {
  const needle = options.query.trim().toLowerCase();
  return apps
    .filter((app) => matchesStatus(app, options.status) && matchesQuery(app, needle))
    .sort(compareBy(options.sort));
}

/** Parses the ISO form and the SQLite form. Anything else is treated as
 *  absent, so a bad value never shows up as "Invalid Date". */
function instantOrNull(value: string): Date | null {
  const normalized = /^\d{4}-\d{2}-\d{2} \d{2}:/.test(value)
    ? `${value.replace(" ", "T")}Z`
    : value;
  const date = new Date(normalized);
  return Number.isNaN(date.getTime()) ? null : date;
}

const pad = (n: number) => String(n).padStart(2, "0");

/** A stored instant as the value a `datetime-local` input shows: local time,
 *  no zone. Local is the point; the input has no idea what zone it is in. */
export function toLocalInput(iso: string | null): string {
  if (!iso) return "";
  const date = instantOrNull(iso);
  if (!date) return "";
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(
    date.getHours()
  )}:${pad(date.getMinutes())}`;
}

const LOCAL_FORMAT = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/;

/** The inverse of `toLocalInput`. Built from parts rather than handed to
 *  `Date` as a string, so `2026-02-31` is rejected instead of rolled over to
 *  March. Empty or invalid input is null. */
export function fromLocalInput(value: string): string | null {
  const match = LOCAL_FORMAT.exec(value.trim());
  if (!match) return null;
  const [year, month, day, hour, minute] = match.slice(1).map(Number);
  const date = new Date(year, month - 1, day, hour, minute);
  const intact =
    date.getFullYear() === year &&
    date.getMonth() === month - 1 &&
    date.getDate() === day &&
    date.getHours() === hour &&
    date.getMinutes() === minute;
  return intact ? date.toISOString() : null;
}

/** The URL unchanged if it is http or https, otherwise null. A `javascript:`
 *  or `data:` link never reaches an href. */
export function safeUrl(value: string | null | undefined): string | null {
  const trimmed = (value ?? "").trim();
  if (!trimmed) return null;
  try {
    const { protocol } = new URL(trimmed);
    return protocol === "http:" || protocol === "https:" ? trimmed : null;
  } catch {
    return null;
  }
}

export function blankToNull(value: string): string | null {
  const trimmed = value.trim();
  return trimmed ? trimmed : null;
}

/** Only the keys whose values differ, so a PATCH sends what changed and
 *  nothing else. A key present on one side only counts as a change. */
export function changedFields<T extends object>(original: T, draft: T): Partial<T> {
  const keys = new Set<keyof T>([
    ...(Object.keys(original) as Array<keyof T>),
    ...(Object.keys(draft) as Array<keyof T>),
  ]);
  const changed: Partial<T> = {};
  for (const key of keys) {
    if (original[key] !== draft[key]) changed[key] = draft[key];
  }
  return changed;
}

/** What the application sheet edits, as text. Optional fields are "" here and
 *  null on the wire; `applicationPayload` is the one place that converts. */
export interface ApplicationDraft {
  company: string;
  role_title: string;
  status: Status;
  job_url: string;
  company_domain: string;
  notes: string;
  job_description: string;
}

export function draftFromApplication(app: Application): ApplicationDraft {
  return {
    company: app.company,
    role_title: app.role_title,
    status: app.status,
    job_url: app.job_url ?? "",
    company_domain: app.company_domain ?? "",
    notes: app.notes ?? "",
    job_description: app.job_description ?? "",
  };
}

export function applicationPayload(draft: ApplicationDraft): ApplicationInput {
  return {
    company: draft.company.trim(),
    role_title: draft.role_title.trim(),
    status: draft.status,
    job_url: blankToNull(draft.job_url),
    company_domain: blankToNull(draft.company_domain),
    notes: blankToNull(draft.notes),
    job_description: blankToNull(draft.job_description),
  };
}

/** A background refresh moved the stored values. Fields the person has not
 *  touched (draft still equals the old stored value) follow the new value;
 *  fields they edited keep their text, so nothing they typed is overwritten. */
export function rebaseDraft(
  oldBase: ApplicationDraft,
  newBase: ApplicationDraft,
  draft: ApplicationDraft
): ApplicationDraft {
  const next = { ...draft };
  for (const key of Object.keys(draft) as Array<keyof ApplicationDraft>) {
    if (draft[key] === oldBase[key]) Object.assign(next, { [key]: newBase[key] });
  }
  return next;
}

/** An interview's editable fields, as the form holds them: the time as the
 *  input's own text, so an untouched time compares equal to itself. */
export interface InterviewFields {
  round_name: string | null;
  scheduled_local: string;
  contact_id: number | null;
  notes: string | null;
  completed: boolean;
  outcome: string | null;
}

/** The PATCH body: only the fields that differ from `before`, with the time
 *  converted back to a UTC instant. Empty when nothing changed. */
export function interviewPatch(
  before: InterviewFields,
  after: InterviewFields
): Partial<Omit<InterviewFields, "scheduled_local">> & { scheduled_at?: string | null } {
  const { scheduled_local: whenLocal, ...rest } = changedFields(before, after);
  if (whenLocal === undefined) return rest;
  return { ...rest, scheduled_at: fromLocalInput(whenLocal) };
}
