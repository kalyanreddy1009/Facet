"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import Button from "@/components/ui/Button";
import Panel from "@/components/ui/Panel";
import { Skeleton } from "@/components/ui/Skeleton";
import { getSkillGaps, gapSentence, type SkillGapsState } from "@/lib/progress";

interface SkillGapsProps {
  /** A value that changes when the Stone or the cuts may have moved on, so the list refetches. */
  refreshKey?: string;
}

/** Long lists stay short by default; the rest sit behind one button. */
const SHOWN_BY_DEFAULT = 8;

export default function SkillGaps({ refreshKey }: SkillGapsProps) {
  const [data, setData] = useState<SkillGapsState | null>(null);
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");
  const [attempt, setAttempt] = useState(0);
  const [expanded, setExpanded] = useState(false);

  useEffect(() => {
    let live = true;
    getSkillGaps()
      .then((next) => {
        if (!live) return;
        setData(next);
        setStatus("ready");
      })
      .catch(() => {
        if (live) setStatus("error");
      });
    return () => {
      live = false;
    };
  }, [refreshKey, attempt]);

  const heading = (
    <h2 className="text-base font-semibold text-text">Skills that keep coming up</h2>
  );

  if (status === "loading") {
    return (
      <Panel className="mt-4 p-5 flex flex-col gap-4 min-w-0">
        {heading}
        <Skeleton className="h-3 w-full max-w-md" />
        <Skeleton className="h-3 w-40" />
      </Panel>
    );
  }

  if (status === "error" || !data) {
    return (
      <Panel className="mt-4 p-5 flex flex-col gap-3 items-start min-w-0">
        {heading}
        <p className="text-sm text-text-dim">Couldn&apos;t load the skills list.</p>
        <Button
          onClick={() => {
            setStatus("loading");
            setAttempt((n) => n + 1);
          }}
        >
          Try again
        </Button>
      </Panel>
    );
  }

  const visible = expanded ? data.gaps : data.gaps.slice(0, SHOWN_BY_DEFAULT);

  return (
    <Panel className="mt-4 p-5 flex flex-col gap-4 min-w-0">
      {heading}
      <p className="text-sm text-text-dim max-w-prose text-pretty">
        Asked for by the jobs you cut for, and not in your Stone. If one is true, add it above. If it
        isn&apos;t, it may be worth learning.
      </p>

      {data.based_on === 0 && (
        <p className="text-sm text-text-faint">
          Cut a facet and Facet will list the skills those jobs ask for that your Stone doesn&apos;t
          show.
        </p>
      )}

      {data.based_on > 0 && data.gaps.length === 0 && (
        <p className="text-sm text-text-faint">
          Nothing missing so far. Your Stone covers what those jobs asked for.
        </p>
      )}

      {visible.length > 0 && (
        <ul className="flex flex-col gap-3">
          {visible.map((gap) => (
            <li key={gap.skill} className="flex flex-col gap-1 min-w-0">
              <p className="text-sm font-semibold text-text break-words">{gap.skill}</p>
              <p className="text-xs text-text-dim">{gapSentence(gap)}</p>
              <p className="flex flex-wrap gap-x-3 gap-y-1 text-sm min-w-0">
                {gap.applications.map((application) => (
                  <Link
                    key={application.id}
                    href={`/cabinet#application-${application.id}`}
                    aria-label={`${application.company}, ${application.role_title}`}
                    className="text-accent-text break-words underline-offset-2 hover:underline"
                  >
                    {application.company}
                  </Link>
                ))}
              </p>
            </li>
          ))}
        </ul>
      )}

      {data.gaps.length > SHOWN_BY_DEFAULT && (
        <div>
          <Button
            variant="quiet"
            aria-expanded={expanded}
            onClick={() => setExpanded((open) => !open)}
          >
            {expanded ? "Show fewer" : `Show all ${data.gaps.length}`}
          </Button>
        </div>
      )}
    </Panel>
  );
}
