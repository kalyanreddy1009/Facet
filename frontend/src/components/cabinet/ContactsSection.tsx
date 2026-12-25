"use client";

import { useEffect, useRef, useState } from "react";
import { Plus } from "lucide-react";
import { ApiError, api, type Contact, type ContactInput } from "@/lib/api";
import { blankToNull, changedFields, safeUrl } from "@/lib/tracker";
import Button from "@/components/ui/Button";
import ConfirmButton from "@/components/cabinet/ConfirmButton";

interface ContactsSectionProps {
  applicationId: number;
  /** This application's contacts only. */
  contacts: Contact[];
  onChanged: () => void;
  /** True while the contact editor has unsaved text. */
  onDirtyChange: (dirty: boolean) => void;
}

type ContactFields = Omit<ContactInput, "application_id">;

interface ContactDraft {
  name: string;
  role_title: string;
  email: string;
  phone: string;
  linkedin_url: string;
  notes: string;
}

/** Where focus goes once the editor closes. A deleted row's buttons are gone,
 *  so a delete falls back to the heading. */
type FocusTarget = "add" | "heading" | `edit-${number}`;

const EMPTY_DRAFT: ContactDraft = {
  name: "",
  role_title: "",
  email: "",
  phone: "",
  linkedin_url: "",
  notes: "",
};

const EMAIL = /^\S+@\S+\.\S+$/;

function draftFrom(contact: Contact): ContactDraft {
  return {
    name: contact.name,
    role_title: contact.role_title ?? "",
    email: contact.email ?? "",
    phone: contact.phone ?? "",
    linkedin_url: contact.linkedin_url ?? "",
    notes: contact.notes ?? "",
  };
}

function fieldsOf(draft: ContactDraft): ContactFields {
  return {
    name: draft.name.trim(),
    role_title: blankToNull(draft.role_title),
    email: blankToNull(draft.email),
    phone: blankToNull(draft.phone),
    linkedin_url: blankToNull(draft.linkedin_url),
    notes: blankToNull(draft.notes),
  };
}

function messageOf(err: unknown): string {
  return err instanceof ApiError ? err.message : "Couldn't save that contact";
}

export default function ContactsSection({
  applicationId,
  contacts,
  onChanged,
  onDirtyChange,
}: ContactsSectionProps) {
  // "new" adds a contact; an id edits it; null shows only the list.
  const [editing, setEditing] = useState<number | "new" | null>(null);
  const [start, setStart] = useState<ContactDraft>(EMPTY_DRAFT);
  const [draft, setDraft] = useState<ContactDraft>(EMPTY_DRAFT);
  const [nameError, setNameError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const sectionRef = useRef<HTMLElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const pendingFocus = useRef<FocusTarget | null>(null);

  // The contact being edited was removed elsewhere: leave the editor so Add
  // and Edit work again. Adjusted during render, not in an effect.
  if (typeof editing === "number" && !contacts.some((c) => c.id === editing)) {
    setEditing(null);
  }

  const dirty =
    editing !== null && Object.keys(changedFields(fieldsOf(start), fieldsOf(draft))).length > 0;
  useEffect(() => {
    onDirtyChange(dirty);
  }, [dirty, onDirtyChange]);

  // Runs after each commit; moves focus only while nothing else holds it.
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

  const open = (next: number | "new", from: ContactDraft) => {
    setEditing(next);
    setStart(from);
    setDraft(from);
    setNameError(null);
    setFormError(null);
  };

  /** The trigger that opened the open editor; it is back once the editor closes. */
  const returnTarget = (): FocusTarget =>
    editing === "new" ? "add" : editing === null ? "heading" : `edit-${editing}`;

  const close = (target: FocusTarget) => {
    pendingFocus.current = target;
    setEditing(null);
    setFormError(null);
  };

  const save = async () => {
    const fields = fieldsOf(draft);
    if (!fields.name) {
      setNameError("Enter a name");
      document.getElementById("contact-name")?.focus();
      return;
    }
    if (fields.email && !EMAIL.test(fields.email)) {
      setFormError("Enter an email like name@company.com");
      return;
    }
    if (fields.linkedin_url && !safeUrl(fields.linkedin_url)) {
      setFormError("The LinkedIn address needs to start with https://");
      return;
    }
    setBusy(true);
    setFormError(null);
    try {
      if (editing === "new") {
        await api.createContact({ application_id: applicationId, ...fields });
      } else if (typeof editing === "number") {
        const changes = changedFields(fieldsOf(start), fields);
        if (Object.keys(changes).length > 0) await api.updateContact(editing, changes);
      }
    } catch (err) {
      setFormError(messageOf(err));
      return;
    } finally {
      setBusy(false);
    }
    close(returnTarget());
    onChanged();
  };

  const remove = async (id: number) => {
    setFormError(null);
    try {
      await api.deleteContact(id);
    } catch (err) {
      setFormError(messageOf(err));
      return;
    }
    pendingFocus.current = "heading";
    onChanged();
  };

  const update = (key: keyof ContactDraft, value: string) => {
    setDraft((prev) => ({ ...prev, [key]: value }));
    if (key === "name") setNameError(null);
  };

  const editor = (
    <form
      className="panel-raised p-3 flex flex-col gap-3 min-w-0"
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      <div className="flex flex-col gap-1.5">
        <label className="label" htmlFor="contact-name">Name</label>
        <input
          id="contact-name"
          className="field"
          value={draft.name}
          aria-invalid={nameError ? true : undefined}
          aria-describedby={nameError ? "contact-name-error" : undefined}
          onChange={(e) => update("name", e.target.value)}
        />
        {nameError && (
          <p id="contact-name-error" className="text-xs text-danger-text">{nameError}</p>
        )}
      </div>
      {(
        [
          ["contact-role", "role_title", "Role", "e.g. Hiring manager"],
          ["contact-email", "email", "Email", "name@company.com"],
          ["contact-phone", "phone", "Phone", ""],
          ["contact-linkedin", "linkedin_url", "LinkedIn", "https://"],
        ] as const
      ).map(([id, key, label, placeholder]) => (
        <div key={id} className="flex flex-col gap-1.5">
          <label className="label" htmlFor={id}>{label}</label>
          <input
            id={id}
            aria-label={label}
            className="field"
            placeholder={placeholder}
            value={draft[key]}
            onChange={(e) => update(key, e.target.value)}
          />
        </div>
      ))}
      <div className="flex flex-col gap-1.5">
        <label className="label" htmlFor="contact-notes">Notes</label>
        <textarea
          id="contact-notes"
          className="field resize-y"
          rows={2}
          value={draft.notes}
          onChange={(e) => update("notes", e.target.value)}
        />
      </div>
      {formError && (
        <p role="alert" className="text-sm text-danger-text break-words">{formError}</p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" loading={busy}>
          Save contact
        </Button>
        <Button onClick={() => close(returnTarget())}>Cancel</Button>
      </div>
    </form>
  );

  return (
    <section ref={sectionRef} aria-labelledby="contacts-heading" className="flex flex-col gap-3 min-w-0">
      <div className="flex items-center justify-between gap-3">
        <h3
          id="contacts-heading"
          ref={headingRef}
          tabIndex={-1}
          className="text-sm font-semibold text-text outline-none"
        >
          Contacts
        </h3>
        {editing === null && (
          <Button icon={Plus} data-focus-key="add" onClick={() => open("new", EMPTY_DRAFT)}>
            Add contact
          </Button>
        )}
      </div>

      {contacts.length === 0 && editing === null && (
        <p className="text-sm text-text-faint text-pretty">
          No contacts yet. Add the recruiter or hiring manager so calendar invitations can match.
        </p>
      )}

      {contacts.length > 0 && (
        <ul className="flex flex-col gap-2">
          {contacts.map((contact) => (
            <li key={contact.id} className="panel-raised p-3 min-w-0">
              {editing === contact.id ? (
                editor
              ) : (
                <div className="flex flex-col gap-2 min-w-0">
                  <div className="min-w-0">
                    <p className="text-sm font-semibold text-text break-words">{contact.name}</p>
                    {contact.role_title && (
                      <p className="text-xs text-text-dim break-words">{contact.role_title}</p>
                    )}
                  </div>
                  <div className="flex flex-col gap-0.5 text-sm min-w-0">
                    {contact.email && (
                      <a className="text-accent-text break-all" href={`mailto:${contact.email}`}>
                        {contact.email}
                      </a>
                    )}
                    {contact.phone && (
                      <a className="text-accent-text break-all" href={`tel:${contact.phone}`}>
                        {contact.phone}
                      </a>
                    )}
                    {safeUrl(contact.linkedin_url) && (
                      <a
                        className="text-accent-text break-all"
                        href={safeUrl(contact.linkedin_url) ?? undefined}
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        LinkedIn profile
                      </a>
                    )}
                  </div>
                  {contact.notes && (
                    <p className="text-xs text-text-faint break-words text-pretty">{contact.notes}</p>
                  )}
                  <div className="flex flex-wrap items-center gap-2">
                    <Button
                      variant="quiet"
                      data-focus-key={`edit-${contact.id}`}
                      aria-label={`Edit ${contact.name}`}
                      disabled={editing !== null}
                      onClick={() => open(contact.id, draftFrom(contact))}
                    >
                      Edit
                    </Button>
                    <ConfirmButton
                      label="Delete"
                      targetName={contact.name}
                      message="This deletes the contact. Interviews that name them keep their dates."
                      confirmLabel="Delete"
                      onConfirm={() => void remove(contact.id)}
                    />
                  </div>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}

      {editing === "new" && editor}
      {formError && editing === null && (
        <p role="alert" className="text-sm text-danger-text break-words">{formError}</p>
      )}
    </section>
  );
}
