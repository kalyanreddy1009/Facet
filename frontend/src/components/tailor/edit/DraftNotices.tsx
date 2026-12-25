import ConfirmButton from "@/components/cabinet/ConfirmButton";
import CopyButton from "@/components/ui/CopyButton";
import type { CutEditing } from "./useCutEditing";

/** What this tab remembered: edits put back, or edits that no longer fit. */
export default function DraftNotices({
  editing,
  onDiscard,
  onDiscardOld,
}: {
  editing: CutEditing;
  onDiscard: () => void;
  onDiscardOld: () => void;
}) {
  const oldText = editing.old
    .map((item) => item.text)
    .filter(Boolean)
    .join("\n\n");

  return (
    <>
      {editing.old.length > 0 && (
        <div className="preflight flex-wrap items-center">
          <p className="text-sm text-text-dim flex-1 min-w-0" role="status">
            This tab holds unsaved edits to an older version, so they were not restored.
          </p>
          {oldText !== "" && <CopyButton text={oldText} label="Copy my old text" />}
          <ConfirmButton
            label="Discard it"
            message="This deletes the old unsaved edits from this tab."
            confirmLabel="Discard"
            onConfirm={onDiscardOld}
          />
        </div>
      )}
      {editing.restored && editing.dirty && (
        <div className="preflight flex-wrap items-center">
          <p className="text-sm text-text-dim flex-1 min-w-0" role="status">
            Restored edits you had not saved.
          </p>
          <ConfirmButton
            label="Discard changes"
            message="This puts back the last saved version."
            confirmLabel="Discard"
            disabled={editing.saving}
            onConfirm={onDiscard}
          />
        </div>
      )}
    </>
  );
}
