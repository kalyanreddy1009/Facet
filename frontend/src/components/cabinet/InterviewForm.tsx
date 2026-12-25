"use client";

import { useEffect, useState } from "react";
import type { Contact, Interview } from "@/lib/api";
import { changedFields, fromLocalInput, toLocalInput } from "@/lib/tracker";
import Button from "@/components/ui/Button";

/** What the form hands back. `scheduled_local` is the input's own text, so
 *  the caller can tell an untouched time from an edited one without a round
 *  trip through the zone. Blank optional fields are null. */
export interface InterviewFormValues {
  round_name: string | null;
  scheduled_local: string;
  contact_id: number | null;
  notes: string | null;
  completed: boolean;
  outcome: string | null;
}

interface InterviewFormProps {
  /** null when adding. Completed and outcome only appear when editing. */
  initial: Interview | null;
  contacts: Contact[];
  busy: boolean;
  error: string | null;
  onSubmit: (values: InterviewFormValues) => void;
  onCancel: () => void;
  /** Stable setter from the parent, so it is not re-run on every render. */
  onDirtyChange: (dirty: boolean) => void;
}

/** The form's text state. Every field is a string or boolean so the snapshot
 *  can be diffed with `changedFields`. */
interface Draft {
  round: string;
  when: string;
  contact: string;
  notes: string;
  completed: boolean;
  outcome: string;
}

function draftOf(initial: Interview | null): Draft {
  return {
    round: initial?.round_name ?? "",
    when: toLocalInput(initial?.scheduled_at ?? null),
    contact: initial?.contact_id ? String(initial.contact_id) : "",
    notes: initial?.notes ?? "",
    completed: Boolean(initial?.completed),
    outcome: initial?.outcome ?? "",
  };
}

export default function InterviewForm({
  initial,
  contacts,
  busy,
  error,
  onSubmit,
  onCancel,
  onDirtyChange,
}: InterviewFormProps) {
  const [start] = useState(() => draftOf(initial));
  const [draft, setDraft] = useState(start);
  const [whenError, setWhenError] = useState<string | null>(null);

  const dirty = Object.keys(changedFields(start, draft)).length > 0;
  useEffect(() => {
    onDirtyChange(dirty);
  }, [dirty, onDirtyChange]);
  useEffect(() => () => onDirtyChange(false), [onDirtyChange]);

  // A contact deleted since the form opened is no longer offered, so it is
  // not sent either. Derived rather than stored, so there is nothing to sync.
  const contactId = contacts.some((c) => String(c.id) === draft.contact) ? draft.contact : "";

  const update = <K extends keyof Draft>(key: K, value: Draft[K]) =>
    setDraft((prev) => ({ ...prev, [key]: value }));

  const submit = () => {
    // A half-typed date gives "" from the input, which is fine (unscheduled).
    // Anything else that fails to parse is rejected rather than silently dropped.
    if (draft.when && !fromLocalInput(draft.when)) {
      setWhenError("Enter a full date and time");
      document.getElementById("interview-when")?.focus();
      return;
    }
    setWhenError(null);
    onSubmit({
      round_name: draft.round.trim() || null,
      scheduled_local: draft.when,
      contact_id: contactId ? Number(contactId) : null,
      notes: draft.notes.trim() || null,
      completed: draft.completed,
      outcome: draft.outcome.trim() || null,
    });
  };

  return (
    <form
      className="panel-raised p-3 flex flex-col gap-3 min-w-0"
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      <div className="flex flex-col gap-1.5">
        <label className="label" htmlFor="interview-round">Round name</label>
        <input
          id="interview-round"
          className="field"
          placeholder="e.g. Phone screen"
          value={draft.round}
          onChange={(e) => update("round", e.target.value)}
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <label className="label" htmlFor="interview-when">Date and time</label>
        <input
          id="interview-when"
          type="datetime-local"
          className="field"
          value={draft.when}
          aria-invalid={whenError ? true : undefined}
          aria-describedby={whenError ? "interview-when-error" : undefined}
          onChange={(e) => {
            update("when", e.target.value);
            setWhenError(null);
          }}
        />
        {whenError && (
          <p id="interview-when-error" className="text-xs text-danger-text">{whenError}</p>
        )}
      </div>
      <div className="flex flex-col gap-1.5">
        <label className="label" htmlFor="interview-contact">Contact</label>
        <select
          id="interview-contact"
          className="field"
          value={contactId}
          onChange={(e) => update("contact", e.target.value)}
        >
          <option value="">No contact</option>
          {contacts.map((contact) => (
            <option key={contact.id} value={String(contact.id)}>
              {contact.name}
            </option>
          ))}
        </select>
      </div>
      <div className="flex flex-col gap-1.5">
        <label className="label" htmlFor="interview-notes">Notes</label>
        <textarea
          id="interview-notes"
          className="field resize-y"
          rows={2}
          value={draft.notes}
          onChange={(e) => update("notes", e.target.value)}
        />
      </div>
      {initial && (
        <>
          <div className="flex items-center gap-2">
            <input
              id="interview-completed"
              type="checkbox"
              checked={draft.completed}
              onChange={(e) => update("completed", e.target.checked)}
            />
            <label className="text-sm text-text" htmlFor="interview-completed">Completed</label>
          </div>
          <div className="flex flex-col gap-1.5">
            <label className="label" htmlFor="interview-outcome">Outcome</label>
            <input
              id="interview-outcome"
              className="field"
              placeholder="e.g. Moved to the next round"
              value={draft.outcome}
              onChange={(e) => update("outcome", e.target.value)}
            />
          </div>
        </>
      )}
      {error && (
        <p role="alert" className="text-sm text-danger-text break-words">{error}</p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" loading={busy}>
          {initial ? "Save interview" : "Add interview"}
        </Button>
        <Button onClick={onCancel}>Cancel</Button>
      </div>
    </form>
  );
}
