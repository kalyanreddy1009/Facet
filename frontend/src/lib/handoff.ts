import type { Application } from "./api";

/** Handoff from a job posting into the tailoring form.
 *  sessionStorage, not a query string: a job description is far too big for a
 *  URL, and it shouldn't outlive the tab. */
export const TAILOR_HANDOFF_KEY = "facet:tailor-job";

/** Where a half-typed cut is parked between page views. Same namespace, same
 *  storage, different lifetime: the handoff is one-shot, the draft survives
 *  until it is submitted or emptied. */
export const TAILOR_DRAFT_KEY = "facet:tailor-draft";

export interface TailorHandoff {
  company: string;
  role_title: string;
  job_description: string;
  job_url: string;
  /** Set when the posting is already in the Cabinet, so cutting it updates
   *  that application instead of adding a second one. */
  application_id?: number;
}

/** Fills the tailoring form from a Cabinet row, and names the row so the cut
 *  lands on it rather than on a second application for the same job. */
export function writeTailorHandoff(application: Application): void {
  const handoff: TailorHandoff = {
    company: application.company,
    role_title: application.role_title,
    job_description: application.job_description ?? "",
    job_url: application.job_url ?? "",
    application_id: application.id,
  };
  try {
    sessionStorage.setItem(TAILOR_HANDOFF_KEY, JSON.stringify(handoff));
  } catch {
    // Storage is off or full: the form opens empty, and typing still works.
  }
}

export function readHandoff(): TailorHandoff | null {
  if (typeof window === "undefined") return null;
  const raw = sessionStorage.getItem(TAILOR_HANDOFF_KEY);
  if (!raw) return null;
  sessionStorage.removeItem(TAILOR_HANDOFF_KEY); // one-shot: a reload starts clean
  try {
    return JSON.parse(raw) as TailorHandoff;
  } catch {
    return null;
  }
}
