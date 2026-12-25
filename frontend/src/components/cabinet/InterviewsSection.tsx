"use client";

import { useEffect, useRef, useState } from "react";
import { Plus } from "lucide-react";
import { ApiError, api, type Contact, type Interview } from "@/lib/api";
import { parseDate } from "@/lib/format";
import { fromLocalInput, interviewPatch, toLocalInput, type InterviewFields } from "@/lib/tracker";
import Button from "@/components/ui/Button";
import ConfirmButton from "@/components/cabinet/ConfirmButton";
import InterviewForm, { type InterviewFormValues } from "@/components/cabinet/InterviewForm";

interface InterviewsSectionProps {
  applicationId: number;
  /** This application's interviews only. */
  interviews: Interview[];
  /** This application's contacts only, for the contact select. */
  contacts: Contact[];
  onChanged: () => void;
  /** True while an interview form has unsaved text. */
  onDirtyChange: (dirty: boolean) => void;
}

/** Where focus goes once the form closes: the trigger if it still exists,
 *  otherwise the heading. A deleted row's button is gone, so the heading. */
type FocusTarget = "add" | "heading" | `edit-${number}`;

function messageOf(err: unknown): string {
  return err instanceof ApiError ? err.message : "Couldn't save that interview";
}

/** Unscheduled sorts last, the same rule the Cabinet's interview list uses. */
function byWhen(a: Interview, b: Interview): number {
  const at = parseDate(a.scheduled_at)?.getTime() ?? Infinity;
  const bt = parseDate(b.scheduled_at)?.getTime() ?? Infinity;
  return at - bt;
}

function fieldsOf(row: Interview): InterviewFields {
  return {
    round_name: row.round_name || null,
    scheduled_local: toLocalInput(row.scheduled_at),
    contact_id: row.contact_id,
    notes: row.notes || null,
    completed: Boolean(row.completed),
    outcome: row.outcome || null,
  };
}

export default function InterviewsSection({
  applicationId,
  interviews,
  contacts,
  onChanged,
  onDirtyChange,
}: InterviewsSectionProps) {
  const [editing, setEditing] = useState<number | "new" | null>(null);
  // The row as it was when its form opened. The form diffs against this, so a
  // background change to a field the person did not touch is not written back.
  const [snapshot, setSnapshot] = useState<Interview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [formDirty, setFormDirty] = useState(false);
  const sectionRef = useRef<HTMLElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const pendingFocus = useRef<FocusTarget | null>(null);

  // The record being edited was removed elsewhere: leave the form, so Add and
  // Edit work again. Adjusted during render, not in an effect.
  if (typeof editing === "number" && !interviews.some((i) => i.id === editing)) {
    setEditing(null);
    setSnapshot(null);
  }

  // Runs after each commit. Focus moves only if nothing else holds it, so a
  // later re-render cannot pull focus away from where the person is working.
  useEffect(() => {
    const target = pendingFocus.current;
    if (target === null) return;
    const section = sectionRef.current;
    const active = document.activeElement;
    if (active && active !== document.body && section?.contains(active) === false) return;
    pendingFocus.current = null;
    const node = section?.querySelector<HTMLElement>(`[data-focus-key="${target}"]`);
    (node ?? headingRef.current)?.focus();
  });

  useEffect(() => {
    onDirtyChange(editing !== null && formDirty);
  }, [editing, formDirty, onDirtyChange]);

  // Opening a form clears the last error, so a message about one form does
  // not sit above another.
  const open = (next: number | "new", row: Interview | null = null) => {
    setError(null);
    setSnapshot(row);
    setEditing(next);
  };

  const close = (target: FocusTarget) => {
    setError(null);
    pendingFocus.current = target;
    setEditing(null);
    setSnapshot(null);
  };

  const save = async (values: InterviewFormValues) => {
    setBusy(true);
    setError(null);
    try {
      if (editing === "new") {
        await api.createInterview({
          application_id: applicationId,
          round_name: values.round_name,
          scheduled_at: fromLocalInput(values.scheduled_local),
          contact_id: values.contact_id,
          notes: values.notes,
        });
      } else if (typeof editing === "number" && snapshot) {
        const patch = interviewPatch(fieldsOf(snapshot), values);
        if (Object.keys(patch).length > 0) await api.updateInterview(editing, patch);
      }
    } catch (err) {
      setError(messageOf(err));
      return;
    } finally {
      setBusy(false);
    }
    close(editing === "new" ? "add" : editing === null ? "heading" : `edit-${editing}`);
    onChanged();
  };

  const remove = async (interview: Interview) => {
    setError(null);
    try {
      await api.deleteInterview(interview.id);
    } catch (err) {
      setError(messageOf(err));
      return;
    }
    pendingFocus.current = "heading";
    onChanged();
  };

  return (
    <section ref={sectionRef} aria-labelledby="app-interviews-heading" className="flex flex-col gap-3 min-w-0">
      <div className="flex items-center justify-between gap-3">
        <h3
          id="app-interviews-heading"
          ref={headingRef}
          tabIndex={-1}
          className="text-sm font-semibold text-text outline-none"
        >
          Interviews
        </h3>
        {editing === null && (
          <Button icon={Plus} data-focus-key="add" onClick={() => open("new")}>
            Add interview
          </Button>
        )}
      </div>

      {editing === "new" && (
        <InterviewForm
          initial={null}
          contacts={contacts}
          busy={busy}
          error={error}
          onSubmit={save}
          onCancel={() => close("add")}
          onDirtyChange={setFormDirty}
        />
      )}

      {interviews.length === 0 && editing === null && (
        <p className="text-sm text-text-faint text-pretty">No interviews logged for this application.</p>
      )}

      <ul className="flex flex-col gap-2">
        {[...interviews].sort(byWhen).map((interview) => {
          const when = parseDate(interview.scheduled_at);
          const name = `${interview.round_name || "Interview"} ${when ? when.toLocaleString() : "unscheduled"}`;
          if (editing === interview.id && snapshot) {
            return (
              <li key={interview.id}>
                <InterviewForm
                  initial={snapshot}
                  contacts={contacts}
                  busy={busy}
                  error={error}
                  onSubmit={save}
                  onCancel={() => close(`edit-${interview.id}`)}
                  onDirtyChange={setFormDirty}
                />
              </li>
            );
          }
          const contact = interview.contact_id
            ? contacts.find((c) => c.id === interview.contact_id)?.name
            : undefined;
          return (
            <li key={interview.id} className="panel-raised p-3 flex flex-col gap-2 min-w-0">
              <div className="flex flex-wrap items-center gap-2 min-w-0">
                <p className="text-sm font-semibold text-text break-words min-w-0">
                  {interview.round_name || "Interview"}
                </p>
                {interview.completed ? <span className="badge badge-ok">Done</span> : null}
              </div>
              <p className="text-xs text-text-dim tnum">
                {when ? when.toLocaleString() : "Unscheduled"}
                {contact ? ` · ${contact}` : ""}
              </p>
              {interview.outcome && (
                <p className="text-xs text-text-dim break-words">Outcome: {interview.outcome}</p>
              )}
              {interview.notes && (
                <p className="text-xs text-text-faint break-words text-pretty">{interview.notes}</p>
              )}
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  variant="quiet"
                  data-focus-key={`edit-${interview.id}`}
                  aria-label={`Edit ${name}`}
                  disabled={editing !== null}
                  onClick={() => open(interview.id, interview)}
                >
                  Edit
                </Button>
                <ConfirmButton
                  label="Delete"
                  targetName={name}
                  message="This deletes the interview. It can't be undone."
                  confirmLabel="Delete"
                  onConfirm={() => void remove(interview)}
                />
              </div>
            </li>
          );
        })}
      </ul>

      {error && editing === null && (
        <p role="alert" className="text-sm text-danger-text break-words">
          {error}
        </p>
      )}
    </section>
  );
}
