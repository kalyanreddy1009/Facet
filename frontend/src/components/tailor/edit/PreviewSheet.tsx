"use client";

import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import Button from "@/components/ui/Button";
import Segmented from "@/components/ui/Segmented";
import { Skeleton } from "@/components/ui/Skeleton";
import { isAborted } from "@/lib/api";
import type { CutDocument, CutEdits } from "@/lib/cut";
import { useModal } from "@/lib/useModal";
import { previewCut } from "./cutApi";
import PreviewFrame from "./PreviewFrame";

const DOCUMENTS: Array<{ value: CutDocument; label: string }> = [
  { value: "resume", label: "Resume" },
  { value: "cover_letter", label: "Cover letter" },
];

type Loaded = { request: string; html?: string; error?: string };

/** The current draft as it would print. Answers are tagged with the request
 *  that asked, so a slow reply for the other document is never shown. */
function Preview({ id, body, title }: { id: number; body: string; title: string }) {
  const [attempt, setAttempt] = useState(0);
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const request = `${attempt}:${body}`;

  useEffect(() => {
    const controller = new AbortController();
    previewCut(id, body, controller.signal)
      .then(({ html }) => {
        if (!controller.signal.aborted) setLoaded({ request, html });
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted || isAborted(err)) return;
        const error = err instanceof Error ? err.message : "The preview failed";
        setLoaded({ request, error });
      });
    return () => controller.abort();
  }, [id, body, request]);

  if (loaded?.request !== request) {
    return (
      <div role="status" className="flex-1 flex flex-col gap-3">
        <span className="sr-only">Loading preview</span>
        <Skeleton className="h-6 w-1/2" />
        <Skeleton className="flex-1 w-full" />
      </div>
    );
  }
  if (loaded.html === undefined) {
    return (
      <div className="flex flex-col items-start gap-3">
        <p role="alert" className="text-sm text-danger-text">
          {loaded.error}
        </p>
        <Button onClick={() => setAttempt((n) => n + 1)}>Try again</Button>
      </div>
    );
  }
  return <PreviewFrame html={loaded.html} title={title} />;
}

/** Wider than `Sheet`, because a page shrunk into 30rem cannot be read. It
 *  keeps the same keyboard contract through `useModal`. */
export default function PreviewSheet({
  applicationId,
  edits,
  coverLetterEmpty,
  onClose,
}: {
  applicationId: number;
  edits: CutEdits;
  coverLetterEmpty: boolean;
  /** Must be stable, or `useModal` re-takes focus on every render. */
  onClose: () => void;
}) {
  const [kind, setKind] = useState<CutDocument>("resume");
  const panelRef = useRef<HTMLDivElement>(null);
  useModal(true, onClose, panelRef);

  const label = kind === "resume" ? "Resume preview" : "Cover letter preview";

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <div className="absolute inset-0 bg-overlay" onClick={onClose} aria-hidden />
      <div
        ref={panelRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-label="Preview"
        className="relative w-[min(56rem,100vw)] h-full bg-surface-1 border-l border-border shadow-float flex flex-col outline-none"
      >
        <div className="pl-4 pr-20 py-3 divider shrink-0">
          <Segmented
            label="Document"
            value={kind}
            segments={DOCUMENTS}
            onChange={setKind}
          />
        </div>
        <div className="flex-1 min-h-0 flex flex-col p-3 sm:p-4">
          {kind === "cover_letter" && coverLetterEmpty ? (
            <p className="text-sm text-text-dim">The cover letter is empty.</p>
          ) : (
            <Preview
              key={kind}
              id={applicationId}
              title={label}
              body={JSON.stringify({ ...edits, document: kind })}
            />
          )}
        </div>
        {/* Drawn in the header but last in the DOM: Tab leaves the sandboxed
            page for whatever follows it, and that has to be Close. */}
        <button
          type="button"
          onClick={onClose}
          aria-label="Close preview"
          className="btn btn-ghost absolute top-3 right-3 min-w-[var(--control-h)]"
        >
          <X className="w-4 h-4" aria-hidden />
        </button>
      </div>
    </div>
  );
}
