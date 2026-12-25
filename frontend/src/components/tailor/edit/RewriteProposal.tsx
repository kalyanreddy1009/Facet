import Button from "@/components/ui/Button";
import type { ClaimIssue } from "@/lib/api";
import type { SectionValue } from "@/lib/cut";
import { IssueList } from "./ClaimPanels";

function Version({ title, value }: { title: string; value: SectionValue }) {
  return (
    <div className="panel-inset p-3 min-w-0 break-words">
      <p className="label mb-2">{title}</p>
      {typeof value === "string" ? (
        <p className="text-sm text-text whitespace-pre-line">{value || "(empty)"}</p>
      ) : (
        <ul className="list-disc pl-4 flex flex-col gap-1.5 text-sm text-text">
          {value.map((line, i) => (
            <li key={i}>{line}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** The AI's wording beside the current one. Nothing changes until a choice. */
export default function RewriteProposal({
  current,
  proposed,
  issues,
  onUse,
  onKeep,
}: {
  current: SectionValue;
  proposed: SectionValue;
  issues: ClaimIssue[];
  onUse: () => void;
  onKeep: () => void;
}) {
  return (
    <div className="panel-raised p-3 flex flex-col gap-3">
      <p className="text-sm text-text">
        A rewrite is ready.
      </p>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <Version title="Current" value={current} />
        <Version title="Proposed" value={proposed} />
      </div>
      {issues.length > 0 && (
        <>
          <p className="text-sm text-warn-text">Check these details in the proposal.</p>
          <IssueList issues={issues} />
        </>
      )}
      <div className="flex flex-wrap gap-2">
        <Button variant="primary" onClick={onUse}>
          Use this
        </Button>
        <Button onClick={onKeep}>Keep mine</Button>
      </div>
    </div>
  );
}
