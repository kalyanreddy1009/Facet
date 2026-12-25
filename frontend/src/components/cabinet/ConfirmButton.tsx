"use client";

import { useEffect, useRef, useState } from "react";
import { Trash2 } from "lucide-react";
import Button from "@/components/ui/Button";

interface ConfirmButtonProps {
  /** The first, quiet press. */
  label: string;
  /** Says exactly what the confirmation will do. */
  message: string;
  confirmLabel: string;
  onConfirm: () => void;
  disabled?: boolean;
  /** Names the item, so repeated buttons are told apart by a screen reader.
   *  The visible label stays at the start of the accessible name. */
  targetName?: string;
}

/** A destructive action that needs a second press. Cancel takes focus, so a
 *  reflex Enter does nothing. Escape while asking only cancels the question:
 *  stopping the event keeps it from reaching the sheet's own Escape handler,
 *  which would close the whole sheet. */
export default function ConfirmButton({
  label,
  message,
  confirmLabel,
  onConfirm,
  disabled,
  targetName,
}: ConfirmButtonProps) {
  const [asking, setAsking] = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  // Set when the question is dismissed, so focus goes back to the trigger
  // rather than falling to the body when the Cancel button unmounts.
  const restoreFocus = useRef(false);

  useEffect(() => {
    if (asking) {
      cancelRef.current?.focus();
    } else if (restoreFocus.current) {
      restoreFocus.current = false;
      triggerRef.current?.focus();
    }
  }, [asking]);

  const dismiss = () => {
    restoreFocus.current = true;
    setAsking(false);
  };

  if (!asking) {
    return (
      <Button
        ref={triggerRef}
        variant="quiet"
        icon={Trash2}
        disabled={disabled}
        aria-label={targetName ? `${label} ${targetName}` : undefined}
        className="text-danger-text"
        onClick={() => setAsking(true)}
      >
        {label}
      </Button>
    );
  }

  return (
    <div
      className="panel-raised p-3 flex flex-col gap-3 min-w-0"
      onKeyDown={(event) => {
        if (event.key !== "Escape") return;
        // React's root is `document` here, the node useModal listens on too, so
        // stopPropagation alone would still let Escape close the sheet.
        event.nativeEvent.stopImmediatePropagation();
        dismiss();
      }}
    >
      <p className="text-sm text-text break-words text-pretty">{message}</p>
      <div className="flex flex-wrap gap-2">
        <Button ref={cancelRef} onClick={dismiss}>
          Cancel
        </Button>
        <button
          type="button"
          className="btn btn-danger"
          onClick={() => {
            setAsking(false);
            onConfirm();
          }}
        >
          {confirmLabel}
        </button>
      </div>
    </div>
  );
}
