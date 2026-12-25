"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import Sheet from "@/components/ui/Sheet";
import Button from "@/components/ui/Button";
import { API_BASE, ApiError, api, type Application, type ApplicationEvent, type Contact, type Interview } from "@/lib/api";
import { writeTailorHandoff } from "@/lib/handoff";
import {
  STATUSES,
  applicationPayload,
  changedFields,
  draftFromApplication,
  rebaseDraft,
  safeUrl,
  type ApplicationDraft,
} from "@/lib/tracker";
import ApplicationHistory from "@/components/cabinet/ApplicationHistory";
import ConfirmButton from "@/components/cabinet/ConfirmButton";
import ContactsSection from "@/components/cabinet/ContactsSection";
import InterviewsSection from "@/components/cabinet/InterviewsSection";

interface ApplicationSheetProps {
  /** null adds a new application. */
  application: Application | null;
  /** This application's contacts and interviews only. */
  contacts: Contact[];
  interviews: Interview[];
  onClose: () => void;
  /** Called after any successful write, so the page reloads its data. */
  onChanged: () => void;
}

interface FieldErrors {
  company?: string;
  role_title?: string;
  job_url?: string;
}

const EMPTY_DRAFT: ApplicationDraft = {
  company: "",
  role_title: "",
  status: "Saved",
  job_url: "",
  company_domain: "",
  notes: "",
  job_description: "",
};

/** Order matters: the first invalid field in this order takes focus. */
const FIELD_IDS: Record<keyof FieldErrors, string> = {
  company: "application-company",
  role_title: "application-role",
  job_url: "application-job-url",
};

const FILES = [
  { label: "Resume (PDF)", key: "resume_path", file: "resume-file" },
  { label: "Resume (Word)", key: "docx_path", file: "docx-file" },
  { label: "Cover letter", key: "cover_letter_path", file: "cover-letter-file" },
] as const;

function validate(draft: ApplicationDraft): FieldErrors {
  const found: FieldErrors = {};
  if (!draft.company.trim()) found.company = "Enter the company";
  if (!draft.role_title.trim()) found.role_title = "Enter the role";
  if (draft.job_url.trim() && !safeUrl(draft.job_url)) {
    found.job_url = "Use a full link starting with https://";
  }
  return found;
}

function messageOf(err: unknown): string {
  return err instanceof ApiError ? err.message : "Couldn't save that application";
}

export default function ApplicationSheet({
  application,
  contacts,
  interviews,
  onClose,
  onChanged,
}: ApplicationSheetProps) {
  // The stored values this draft is compared against. Kept in state so a
  // background refresh can be folded into the draft (see below), and so an
  // unsaved edit is measured from what the person actually started from.
  const latest = application ? draftFromApplication(application) : EMPTY_DRAFT;
  const [base, setBase] = useState<ApplicationDraft>(latest);
  const [draft, setDraft] = useState<ApplicationDraft>(latest);
  const [seen, setSeen] = useState<Application | null>(application);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [askingDiscard, setAskingDiscard] = useState(false);
  const [contactsDirty, setContactsDirty] = useState(false);
  const [interviewsDirty, setInterviewsDirty] = useState(false);
  const [events, setEvents] = useState<ApplicationEvent[] | null>(null);
  const [eventsFailed, setEventsFailed] = useState(false);
  const keepEditingRef = useRef<HTMLButtonElement>(null);
  const discardRef = useRef<HTMLDivElement>(null);
  // The element focused before the discard question appeared, so Keep
  // editing can put focus straight back where it was.
  const returnFocus = useRef<HTMLElement | null>(null);

  // A background reload (a status changed elsewhere) hands us a new
  // application. Untouched fields follow it; typed ones stay. This runs during
  // render rather than in an effect, so the corrected draft is what renders.
  if (application !== seen) {
    setSeen(application);
    setBase(latest);
    setDraft((current) => rebaseDraft(base, latest, current));
  }

  // Save is enabled only for the application's own fields. The close guard
  // counts the sections too, since their unsaved text would be lost as well.
  const fieldsDirty =
    Object.keys(changedFields(applicationPayload(base), applicationPayload(draft))).length > 0;
  const dirty = fieldsDirty || contactsDirty || interviewsDirty;
  const anyFiles = application !== null && FILES.some((item) => application[item.key] !== null);

  // The close path reads state through a ref, so its identity holds still
  // while typing. A new onClose per keystroke would re-run Sheet's focus
  // handling and pull focus back to the panel.
  const stateRef = useRef({ dirty, asking: askingDiscard });
  useEffect(() => {
    stateRef.current = { dirty, asking: askingDiscard };
  });

  const keepEditing = useCallback(() => {
    setAskingDiscard(false);
    returnFocus.current?.focus();
  }, []);

  const requestClose = useCallback(() => {
    if (stateRef.current.asking) {
      // Already asking: bring the question back into view instead of closing.
      discardRef.current?.focus();
      discardRef.current?.scrollIntoView({ block: "nearest" });
      return;
    }
    if (stateRef.current.dirty) {
      returnFocus.current = document.activeElement as HTMLElement | null;
      setAskingDiscard(true);
      return;
    }
    onClose();
  }, [onClose]);

  /** A link out of the sheet loses typed text just as closing does, so it asks
   *  the same question first. True when the link may go ahead. */
  const guardLink = (event: React.MouseEvent): boolean => {
    if (!dirty) return true;
    event.preventDefault();
    requestClose();
    return false;
  };

  useEffect(() => {
    if (askingDiscard) keepEditingRef.current?.focus();
  }, [askingDiscard]);

  // Escape while the question shows means Keep editing. Captured on window so
  // it runs before Sheet's own Escape listener, which would otherwise close.
  useEffect(() => {
    if (!askingDiscard) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.stopImmediatePropagation();
      keepEditing();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [askingDiscard, keepEditing]);

  const applicationId = application?.id ?? null;
  const updatedAt = application?.updated_at ?? null;
  useEffect(() => {
    if (applicationId === null) return;
    let live = true;
    api.applicationEvents(applicationId).then(
      (rows) => {
        if (!live) return;
        setEvents(rows);
        setEventsFailed(false);
      },
      () => {
        if (live) setEventsFailed(true);
      }
    );
    return () => {
      live = false;
    };
  }, [applicationId, updatedAt]);

  const update = (key: keyof ApplicationDraft, value: string) => {
    setDraft((prev) => ({ ...prev, [key]: value }));
    if (key === "company" || key === "role_title" || key === "job_url") {
      setErrors((prev) => ({ ...prev, [key]: undefined }));
    }
  };

  const save = async () => {
    const found = validate(draft);
    setErrors(found);
    const first = (Object.keys(found) as Array<keyof FieldErrors>)[0];
    if (first) {
      document.getElementById(FIELD_IDS[first])?.focus();
      return;
    }

    setBusy(true);
    setFormError(null);
    try {
      if (application) {
        const changes = changedFields(applicationPayload(base), applicationPayload(draft));
        await api.updateApplication(application.id, changes);
      } else {
        await api.createApplication(applicationPayload(draft));
      }
    } catch (err) {
      // The typed text stays put; only the message is new.
      setFormError(messageOf(err));
      return;
    } finally {
      setBusy(false);
    }
    onChanged();
    if (!application) onClose();
  };

  const remove = async () => {
    if (!application) return;
    setDeleteError(null);
    try {
      await api.deleteApplication(application.id);
    } catch (err) {
      setDeleteError(messageOf(err));
      return;
    }
    onChanged();
    onClose();
  };

  return (
    <Sheet
      open
      onClose={requestClose}
      title={application ? application.company : "New application"}
      description={application ? application.role_title : "Track a role you are applying to"}
    >
      <div className="flex flex-col gap-6 min-w-0">
        <form
          className="flex flex-col gap-4 min-w-0"
          onSubmit={(event) => {
            event.preventDefault();
            void save();
          }}
        >
          <Field id="application-company" label="Company" error={errors.company}>
            <input
              id="application-company"
              className="field"
              value={draft.company}
              aria-invalid={errors.company ? true : undefined}
              aria-describedby={errors.company ? "application-company-error" : undefined}
              onChange={(e) => update("company", e.target.value)}
            />
          </Field>

          <Field id="application-role" label="Role" error={errors.role_title}>
            <input
              id="application-role"
              className="field"
              value={draft.role_title}
              aria-invalid={errors.role_title ? true : undefined}
              aria-describedby={errors.role_title ? "application-role-error" : undefined}
              onChange={(e) => update("role_title", e.target.value)}
            />
          </Field>

          <div className="flex flex-col gap-1.5">
            <label className="label" htmlFor="application-status">Status</label>
            <select
              id="application-status"
              className="field"
              value={draft.status}
              onChange={(e) => update("status", e.target.value)}
            >
              {STATUSES.map((status) => (
                <option key={status.value} value={status.value}>
                  {`${status.label} - ${status.hint}`}
                </option>
              ))}
            </select>
          </div>

          <Field id="application-job-url" label="Job link" error={errors.job_url}>
            <input
              id="application-job-url"
              className="field"
              placeholder="https://"
              value={draft.job_url}
              aria-invalid={errors.job_url ? true : undefined}
              aria-describedby={errors.job_url ? "application-job-url-error" : undefined}
              onChange={(e) => update("job_url", e.target.value)}
            />
          </Field>

          <div className="flex flex-col gap-1.5">
            <label className="label" htmlFor="application-domain">Company email domain</label>
            <input
              id="application-domain"
              className="field"
              placeholder="acme.com"
              value={draft.company_domain}
              aria-describedby="application-domain-hint"
              onChange={(e) => update("company_domain", e.target.value)}
            />
            <p id="application-domain-hint" className="text-xs text-text-faint">
              Used to match calendar invitations, e.g. acme.com
            </p>
          </div>

          <div className="flex flex-col gap-1.5">
            <label className="label" htmlFor="application-notes">Notes</label>
            <textarea
              id="application-notes"
              className="field resize-y"
              rows={3}
              value={draft.notes}
              onChange={(e) => update("notes", e.target.value)}
            />
          </div>

          {!application && (
            <div className="flex flex-col gap-1.5">
              <label className="label" htmlFor="application-description">Job description</label>
              <textarea
                id="application-description"
                className="field resize-y"
                rows={5}
                value={draft.job_description}
                onChange={(e) => update("job_description", e.target.value)}
              />
            </div>
          )}

          {formError && (
            <p role="alert" className="text-sm text-danger-text break-words">{formError}</p>
          )}

          <div>
            <Button type="submit" variant="primary" loading={busy} disabled={!fieldsDirty}>
              {application ? "Save changes" : "Add application"}
            </Button>
          </div>
        </form>

        {askingDiscard && (
          <div
            ref={discardRef}
            tabIndex={-1}
            className="panel-raised p-3 flex flex-col gap-3 min-w-0 outline-none"
          >
            <p className="text-sm text-text">Discard changes?</p>
            <div className="flex flex-wrap gap-2">
              <Button ref={keepEditingRef} onClick={keepEditing}>Keep editing</Button>
              <button type="button" className="btn btn-danger" onClick={onClose}>Discard</button>
            </div>
          </div>
        )}

        {application && (
          <>
            <section aria-labelledby="files-heading" className="flex flex-col gap-2">
              <h3 id="files-heading" className="text-sm font-semibold text-text">Files</h3>
              <div className="flex flex-wrap gap-2">
                {FILES.filter((item) => application[item.key] !== null).map((item) => (
                  <a
                    key={item.file}
                    href={`${API_BASE}/api/applications/${application.id}/${item.file}`}
                    className="btn btn-default"
                    download
                  >
                    {item.label}
                  </a>
                ))}
                {FILES.every((item) => application[item.key] === null) && (
                  <p className="text-sm text-text-faint">No files yet.</p>
                )}
              </div>
              {application.has_cut ? (
                <Link
                  href={`/tailor/${application.id}`}
                  className="btn btn-default self-start"
                  onClick={guardLink}
                >
                  Open the facet
                </Link>
              ) : (
                <Link
                  href="/tailor"
                  className="btn btn-default self-start"
                  onClick={(event) => {
                    if (guardLink(event)) writeTailorHandoff(application);
                  }}
                >
                  {anyFiles ? "Cut it again" : "Cut a facet"}
                </Link>
              )}
            </section>

            <ContactsSection
              applicationId={application.id}
              contacts={contacts}
              onChanged={onChanged}
              onDirtyChange={setContactsDirty}
            />

            <InterviewsSection
              applicationId={application.id}
              interviews={interviews}
              contacts={contacts}
              onChanged={onChanged}
              onDirtyChange={setInterviewsDirty}
            />

            <ApplicationHistory events={events} failed={eventsFailed} />

            <div className="pt-4 border-t border-border flex flex-col gap-2 min-w-0">
              <ConfirmButton
                label="Delete application"
                targetName={application.company}
                message="This deletes the application, its contacts, interviews, history and generated files. It can't be undone."
                confirmLabel="Delete application"
                onConfirm={() => void remove()}
              />
              {deleteError && (
                <p role="alert" className="text-sm text-danger-text break-words">{deleteError}</p>
              )}
            </div>
          </>
        )}
      </div>
    </Sheet>
  );
}

function Field({ id, label, error, children }: { id: string; label: string; error?: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5">
      <label className="label" htmlFor={id}>{label}</label>
      {children}
      {error && <p id={`${id}-error`} className="text-xs text-danger-text">{error}</p>}
    </div>
  );
}
