import { Eye, Save } from "lucide-react";
import ConfirmButton from "@/components/cabinet/ConfirmButton";
import Button from "@/components/ui/Button";
import type { SaveFailure } from "./useCutEditing";

interface ActionBarProps {
  dirty: boolean;
  saving: boolean;
  failure: SaveFailure | null;
  onSave: () => void;
  onPreview: () => void;
  onDiscard: () => void;
  onReload: () => void;
}

/** Save, preview and discard, kept in reach, with whatever went wrong. */
export default function ActionBar(props: ActionBarProps) {
  const { dirty, saving, failure } = props;
  return (
    <div className="cut-bar flex flex-col gap-3">
      {failure && (
        <div className="flex flex-col items-start gap-2">
          <p role="alert" className="text-sm text-danger-text break-words">
            {failure.message}
          </p>
          {failure.conflict && (
            <ConfirmButton
              label="Reload the latest"
              message="This discards the edits here and loads the saved version."
              confirmLabel="Discard and reload"
              onConfirm={props.onReload}
            />
          )}
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button
          variant="primary"
          icon={Save}
          disabled={!dirty}
          loading={saving}
          onClick={props.onSave}
        >
          Save changes
        </Button>
        <Button icon={Eye} onClick={props.onPreview}>
          Preview
        </Button>
        <ConfirmButton
          label="Discard changes"
          message="This puts back the last saved version."
          confirmLabel="Discard"
          disabled={!dirty || saving}
          onConfirm={props.onDiscard}
        />
      </div>
    </div>
  );
}
