import Link from "next/link";
import { AlertTriangle } from "lucide-react";
import type { ClaimIssue } from "@/lib/api";
import Section from "./Section";

export function IssueList({ issues }: { issues: ClaimIssue[] }) {
  return (
    <ul className="flex flex-col gap-2">
      {issues.map((issue, i) => (
        <li key={i} className="panel-inset p-4 flex flex-col gap-1 break-words">
          <p className="label">{issue.where}</p>
          <p className="text-sm text-text text-pretty">{issue.text}</p>
          <p className="text-xs text-text-faint text-pretty">{issue.reason}</p>
        </li>
      ))}
    </ul>
  );
}

function IssueIntro({ children }: { children: React.ReactNode }) {
  return (
    <p className="flex items-start gap-2 text-sm text-text-dim mb-3 text-pretty">
      <AlertTriangle className="w-4 h-4 text-warn shrink-0 mt-px" aria-hidden />
      <span>{children}</span>
    </p>
  );
}

/** What the claim checker removed, and what it left for the person to check. */
export default function ClaimPanels({ issues }: { issues: ClaimIssue[] }) {
  const removed = issues.filter((issue) => issue.kind !== "check_text");
  const toCheck = issues.filter((issue) => issue.kind === "check_text");

  return (
    <>
      {removed.length > 0 && (
        <Section title="Left out of your resume">
          <IssueIntro>
            These claims aren&apos;t supported by your Stone, so they were removed. If one is true,
            add it to your Stone and cut again.
          </IssueIntro>
          <IssueList issues={removed} />
          <Link href="/stone" className="btn btn-ghost btn-sm mt-3">
            Open your Stone
          </Link>
        </Section>
      )}

      {toCheck.length > 0 && (
        <Section title="Check before you send">
          <IssueIntro>
            Facet didn&apos;t change this text, but couldn&apos;t find these details in your Stone.
          </IssueIntro>
          <IssueList issues={toCheck} />
        </Section>
      )}
    </>
  );
}
