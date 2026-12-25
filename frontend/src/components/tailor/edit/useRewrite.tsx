"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, waitForJob } from "@/lib/api";
import type { RewriteResult, Section, SectionValue } from "@/lib/cut";
import { startRewrite } from "./cutApi";

export type Rewrite =
  | { status: "idle" }
  | { status: "running"; section: Section; position: number | null; startedAt: number }
  | { status: "ready"; section: Section; result: RewriteResult }
  | { status: "failed"; section: Section; message: string };

/** The last proposal taken, so it can be taken back. */
export interface Applied {
  section: Section;
  before: SectionValue;
  after: SectionValue;
}

function cancelQuietly(jobId: number): void {
  // It may have finished between the decision and the call, and there is
  // nothing useful to tell anyone about that.
  api.cancelJob(jobId).catch(() => undefined);
}

/** One AI rewrite at a time for the whole page. */
export function useRewrite(applicationId: number) {
  const [rewrite, setRewrite] = useState<Rewrite>({ status: "idle" });
  const [applied, setApplied] = useState<Applied | null>(null);
  const live = useRef<{ controller: AbortController; jobId: number | null } | null>(null);

  const stop = useCallback(() => {
    const current = live.current;
    live.current = null;
    if (!current) return;
    current.controller.abort();
    if (current.jobId !== null) cancelQuietly(current.jobId);
  }, []);

  // Leaving the page must not leave a job holding the AI for nobody.
  useEffect(() => stop, [stop]);

  const start = useCallback(
    async (section: Section, guidance: string) => {
      stop();
      const run = { controller: new AbortController(), jobId: null as number | null };
      const { signal } = run.controller;
      live.current = run;
      setApplied(null);
      const startedAt = Date.now();
      setRewrite({ status: "running", section, position: null, startedAt });
      try {
        const { job_id } = await startRewrite(applicationId, section, guidance);
        // Cancelled before the server had named the job.
        if (signal.aborted) return cancelQuietly(job_id);
        run.jobId = job_id;
        const result = await waitForJob<RewriteResult>(
          job_id,
          (job) => {
            // An abort between polls is not seen by the next fetch, so the
            // loop has to be ended from here.
            if (signal.aborted) throw new ApiError("aborted");
            setRewrite({ status: "running", section, position: job.position, startedAt });
          },
          signal
        );
        if (signal.aborted) return;
        live.current = null;
        setRewrite({ status: "ready", section, result });
      } catch (err) {
        if (signal.aborted) return;
        live.current = null;
        const message = err instanceof Error ? err.message : "The rewrite failed";
        setRewrite({ status: "failed", section, message });
      }
    },
    [applicationId, stop]
  );

  const reset = useCallback(() => {
    stop();
    setRewrite({ status: "idle" });
    setApplied(null);
  }, [stop]);

  const accept = useCallback((change: Applied) => {
    setRewrite({ status: "idle" });
    setApplied(change);
  }, []);

  return { rewrite, applied, start, reset, accept, clearApplied: () => setApplied(null) };
}

export type RewriteControls = ReturnType<typeof useRewrite>;
