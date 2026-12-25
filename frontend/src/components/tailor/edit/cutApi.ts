/** The four calls in backend/routers/cuts.py. */

import { request } from "@/lib/api";
import type { CutEdits, CutResponse, Section } from "@/lib/cut";

const cutPath = (id: number) => `/api/applications/${id}/cut`;

/** The signal is always passed: it keeps this read out of the API cache, so
 *  "Reload the latest" really is the latest. */
export function fetchCut(id: number, signal: AbortSignal): Promise<CutResponse> {
  return request<CutResponse>(cutPath(id), { signal });
}

/** `cut` is the saved version being edited: the server refuses the save if
 *  either the version or the Stone's roles have moved on since. */
export function saveCut(cut: CutResponse, edits: CutEdits): Promise<CutResponse> {
  const { version, roles_key } = cut;
  return request<CutResponse>(cutPath(cut.application.id), {
    method: "PATCH",
    body: JSON.stringify({ ...edits, version, roles_key }),
    // Saving re-renders the Word and PDF files before it answers.
    timeout: 60_000,
  });
}

export function previewCut(
  id: number,
  body: string,
  signal: AbortSignal
): Promise<{ html: string }> {
  return request<{ html: string }>(`${cutPath(id)}/preview`, {
    method: "POST",
    body,
    signal,
    timeout: 30_000,
  });
}

export function startRewrite(
  id: number,
  section: Section,
  guidance: string
): Promise<{ job_id: number }> {
  return request<{ job_id: number }>(`${cutPath(id)}/regenerate`, {
    method: "POST",
    body: JSON.stringify({ section, guidance: guidance.trim() || undefined }),
  });
}
