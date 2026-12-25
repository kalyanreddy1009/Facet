"use client";

import { useEffect, useId, useRef, useState } from "react";
import { Undo2, Wand2 } from "lucide-react";
import Button from "@/components/ui/Button";
import { LIMITS, sameValue, type Section, type SectionValue } from "@/lib/cut";
import RewriteProposal from "./RewriteProposal";
import RewriteStatus, { waitingText } from "./RewriteStatus";
import type { RewriteControls } from "./useRewrite";

interface RegenerateControlProps {
  section: Section;
  /** For the accessible names: "summary", "bullets for Acme". */
  name: string;
  value: SectionValue;
  onApply: (value: SectionValue) => void;
  controls: RewriteControls;
}

/** The optional instruction and the button that sends it. */
function GuidanceForm({
  busy,
  onSubmit,
  onClose,
}: {
  /** Another rewrite is running; the text is kept until it is done. */
  busy: boolean;
  onSubmit: (guidance: string) => void;
  onClose: () => void;
}) {
  const [guidance, setGuidance] = useState("");
  const id = useId();
  const ref = useRef<HTMLTextAreaElement>(null);

  useEffect(() => ref.current?.focus(), []);

  return (
    <div className="flex flex-col gap-2">
      <label className="label" htmlFor={id}>
        What should change? (optional)
      </label>
      <textarea
        ref={ref}
        id={id}
        aria-label="What should change?"
        className="field resize-y"
        rows={2}
        maxLength={LIMITS.guidanceChars}
        value={guidance}
        onChange={(e) => setGuidance(e.target.value)}
      />
      <p className="text-xs text-text-faint">The rewrite starts from the last saved version.</p>
      <div className="flex flex-wrap gap-2">
        <Button icon={Wand2} disabled={busy} onClick={() => onSubmit(guidance)}>
          Rewrite
        </Button>
        <Button variant="quiet" onClick={onClose}>
          Close
        </Button>
        {busy && <span className="text-xs text-text-faint">Finish the other rewrite first.</span>}
      </div>
    </div>
  );
}

/** When a rewrite ends and focus has nowhere to be (Cancel is gone), moves it
 *  to what arrived. Someone typing elsewhere is left alone. */
function useFocusOutcome(outcome: string | null) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const active = document.activeElement;
    if (outcome && (!active || active === document.body)) ref.current?.focus();
  }, [outcome]);
  return ref;
}

function announcement(rewrite: RewriteControls["rewrite"], mine: boolean): string {
  if (!mine) return "";
  if (rewrite.status === "running") return waitingText(rewrite.position);
  return rewrite.status === "ready" ? "A rewrite is ready." : "";
}

export default function RegenerateControl({
  section,
  name,
  value,
  onApply,
  controls,
}: RegenerateControlProps) {
  const { rewrite, applied } = controls;
  const [open, setOpen] = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const returnFocus = useRef(false);

  useEffect(() => {
    if (!returnFocus.current || !triggerRef.current) return;
    returnFocus.current = false;
    triggerRef.current.focus();
  });

  const mine = rewrite.status !== "idle" && rewrite.section === section;
  const busy = rewrite.status === "running" || rewrite.status === "ready";
  const outcomeRef = useFocusOutcome(
    mine && (rewrite.status === "ready" || rewrite.status === "failed") ? rewrite.status : null
  );
  const canUndo = applied?.section === section && sameValue(value, applied.after);
  /** Every way out of a rewrite puts focus back on the button that opens it. */
  const returning = (action: () => void) => () => {
    returnFocus.current = true;
    action();
  };

  const body = () => {
    if (mine && rewrite.status === "running") {
      return (
        <RewriteStatus
          position={rewrite.position}
          startedAt={rewrite.startedAt}
          onCancel={returning(controls.reset)}
        />
      );
    }
    if (mine && rewrite.status === "ready") {
      const proposed = rewrite.result.value;
      return (
        <div ref={outcomeRef} tabIndex={-1}>
          <RewriteProposal
            current={value}
            proposed={proposed}
            issues={rewrite.result.claim_issues}
            onUse={returning(() => {
              onApply(proposed);
              controls.accept({ section, before: value, after: proposed });
            })}
            onKeep={returning(controls.reset)}
          />
        </div>
      );
    }
    return (
      <>
        {mine && rewrite.status === "failed" && (
          <div ref={outcomeRef} tabIndex={-1}>
            <p role="alert" className="text-sm text-danger-text">
              {rewrite.message}
            </p>
          </div>
        )}
        {open ? (
          <GuidanceForm
            busy={busy}
            onClose={returning(() => setOpen(false))}
            onSubmit={(guidance) => {
              setOpen(false);
              void controls.start(section, guidance);
            }}
          />
        ) : (
          <div className="flex flex-wrap items-center gap-2">
            <Button
              ref={triggerRef}
              variant="quiet"
              icon={Wand2}
              className="btn-sm"
              aria-label={`Rewrite with AI: ${name}`}
              disabled={busy}
              onClick={() => setOpen(true)}
            >
              Rewrite with AI
            </Button>
            {canUndo && (
              <Button
                icon={Undo2}
                className="btn-sm"
                onClick={returning(() => {
                  onApply(applied.before);
                  controls.clearApplied();
                })}
              >
                Undo
              </Button>
            )}
            {busy && <span className="text-xs text-text-faint">Finish the other rewrite first.</span>}
          </div>
        )}
      </>
    );
  };

  return (
    <div className="flex flex-col gap-2">
      {/* Stays mounted, so changes to its text are announced. */}
      <p role="status" className="sr-only">
        {announcement(rewrite, mine)}
      </p>
      {body()}
    </div>
  );
}
