"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { CheckCircle2, Circle } from "lucide-react";
import Button from "@/components/ui/Button";
import Panel from "@/components/ui/Panel";
import {
  getOnboarding,
  nextStep,
  setOnboardingDismissed,
  shouldShow,
  STEP_COPY,
  type OnboardingState,
} from "@/lib/progress";

interface GettingStartedProps {
  /** The page this is rendered on. Its own step shows no link back to itself. */
  currentPath: string;
  /** A value that changes when the data may have moved on, so the checklist refetches. */
  refreshKey?: string;
}

function focusPageHeading(): void {
  const heading = document.querySelector<HTMLElement>("main h1");
  if (!heading) return;
  if (!heading.hasAttribute("tabindex")) heading.tabIndex = -1;
  heading.focus();
}

/** A help, not a prerequisite. If the checklist cannot load, the page is
 *  still fully usable, so a failed load renders nothing rather than an error. */
export default function GettingStarted({ currentPath, refreshKey }: GettingStartedProps) {
  const [state, setState] = useState<OnboardingState | null>(null);
  const [failed, setFailed] = useState(false);
  const [hiding, setHiding] = useState(false);
  const [hideError, setHideError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    getOnboarding()
      .then((next) => {
        if (live) setState(next);
      })
      .catch(() => {
        // Deliberately silent: the checklist is optional guidance, so a failed
        // load hides it instead of putting an error on a page that works without it.
        if (live) setFailed(true);
      });
    return () => {
      live = false;
    };
  }, [refreshKey]);

  if (failed || !state || hiding || !shouldShow(state)) return null;

  const next = nextStep(state.steps);
  const doneCount = state.steps.filter((step) => step.done).length;

  const hide = () => {
    setHiding(true);
    setHideError(null);
    setOnboardingDismissed(true)
      .then((saved) => {
        // The checklist unmounts with its button, which would drop focus on the
        // body. The page heading is the sensible place for it to land.
        focusPageHeading();
        setState(saved);
      })
      .catch(() => {
        // The save failed, so the checklist comes back and says why.
        setHiding(false);
        setHideError("Couldn't save that. The checklist will stay until you try again.");
      });
  };

  return (
    <Panel className="mb-6 p-5 flex flex-col gap-4 min-w-0">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h2 className="text-base font-semibold text-text">Getting started</h2>
        <p className="text-sm text-text-faint tnum">
          {doneCount} of {state.steps.length} done
        </p>
      </div>

      <ol className="flex flex-col gap-3">
        {state.steps.map((step) => {
          const copy = STEP_COPY[step.id];
          const isNext = next?.id === step.id;
          return (
            <li key={step.id} className="flex items-start gap-3 min-w-0">
              {step.done ? (
                <CheckCircle2 className="w-4 h-4 mt-0.5 shrink-0 text-ok-text" aria-hidden />
              ) : (
                <Circle className="w-4 h-4 mt-0.5 shrink-0 text-text-faint" aria-hidden />
              )}
              <span className="sr-only">{step.done ? "Done: " : "To do: "}</span>
              <div className="min-w-0 flex flex-col gap-1.5">
                <p className={`text-sm break-words ${step.done ? "text-text-dim" : "font-semibold text-text"}`}>
                  {copy.title}
                </p>
                {isNext && (
                  <>
                    <p className="text-sm text-text-dim max-w-prose text-pretty">{copy.body}</p>
                    {copy.href !== currentPath && (
                      <Link href={copy.href} className="btn btn-primary self-start">
                        {copy.linkLabel}
                      </Link>
                    )}
                  </>
                )}
              </div>
            </li>
          );
        })}
      </ol>

      <div className="flex flex-wrap items-center gap-3">
        <Button variant="quiet" onClick={hide}>
          Hide this
        </Button>
        {hideError && (
          <p role="alert" className="text-sm text-warn-text">
            {hideError}
          </p>
        )}
      </div>
    </Panel>
  );
}
