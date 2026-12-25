"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, type TailorRequestBody } from "@/lib/api";
import type { CutResponse } from "@/lib/cut";

interface RecutHandlers {
  onDone: (cut: CutResponse) => void;
  onError: (message: string, hint?: string) => void;
}

/** A whole new cut for an application that already has one. */
export function useRecut({ onDone, onError }: RecutHandlers) {
  const [loading, setLoading] = useState(false);
  const [queuePosition, setQueuePosition] = useState<number | null>(null);
  const live = useRef<{ controller: AbortController; jobId: number | null } | null>(null);

  const stop = useCallback(() => {
    const current = live.current;
    live.current = null;
    if (!current) return;
    current.controller.abort();
    // It may have finished between the decision and the call.
    if (current.jobId !== null) api.cancelJob(current.jobId).catch(() => undefined);
  }, []);

  // Leaving the page must not leave a job holding the AI for nobody.
  useEffect(() => stop, [stop]);

  const start = async (body: TailorRequestBody) => {
    const run = { controller: new AbortController(), jobId: null as number | null };
    const { signal } = run.controller;
    live.current = run;
    setLoading(true);
    setQueuePosition(null);
    try {
      const response = await api.tailor(
        body,
        (job) => {
          run.jobId = job.id;
          if (signal.aborted) {
            // Cancelled before the job had an id, or between two polls.
            api.cancelJob(job.id).catch(() => undefined);
            throw new ApiError("aborted");
          }
          setQueuePosition(job.position);
        },
        signal
      );
      // A finished tailor job carries the whole saved facet.
      if (!signal.aborted) onDone(response as CutResponse);
    } catch (err) {
      if (signal.aborted) return;
      if (err instanceof ApiError) onError(err.message, err.hint);
      else onError(err instanceof Error ? err.message : "Cutting this facet failed");
    } finally {
      if (!signal.aborted) {
        live.current = null;
        setLoading(false);
      }
    }
  };

  const cancel = () => {
    stop();
    setLoading(false);
  };

  return { loading, queuePosition, start, cancel };
}
