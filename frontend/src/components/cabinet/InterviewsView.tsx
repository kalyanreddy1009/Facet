"use client";

import { useState, type ReactNode } from "react";
import Link from "next/link";
import { CalendarPlus, CalendarX } from "lucide-react";
import type { Application, Contact, Interview } from "@/lib/api";
import Panel from "@/components/ui/Panel";
import Button from "@/components/ui/Button";
import EmptyState from "@/components/ui/EmptyState";
import CalendarPanel from "@/components/cabinet/CalendarPanel";
import { parseDate } from "@/lib/format";

interface InterviewsViewProps {
  interviews: Interview[];
  /** All applications, for the calendar panel's match picker. */
  applications: Application[];
  applicationsById: Map<number, Application>;
  contactsById: Map<number, Contact>;
  /** Opens the application's editor, where interviews are changed. */
  onEdit: (applicationId: number) => void;
  onChanged: () => void;
}

/** Escapes per RFC 5545 — an unescaped comma in a company name silently
 *  truncates the event title in most calendar apps. */
function icsEscape(value: string): string {
  return value.replace(/([,;\\])/g, "\\$1").replace(/\n/g, "\\n");
}

function downloadIcs(interview: Interview, application: Application, start: Date) {
  const end = new Date(start.getTime() + 3_600_000);
  const stamp = (d: Date) => `${d.toISOString().replace(/[-:]/g, "").split(".")[0]}Z`;

  const ics = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//Facet//Cabinet//EN",
    "BEGIN:VEVENT",
    `UID:facet-interview-${interview.id}@local`,
    `DTSTAMP:${stamp(new Date())}`,
    `DTSTART:${stamp(start)}`,
    `DTEND:${stamp(end)}`,
    `SUMMARY:${icsEscape(`${interview.round_name || "Interview"} - ${application.company}`)}`,
    `DESCRIPTION:${icsEscape(`${application.role_title} at ${application.company}`)}`,
    "END:VEVENT",
    "END:VCALENDAR",
  ].join("\r\n");

  const url = URL.createObjectURL(new Blob([ics], { type: "text/calendar" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `interview-${interview.id}.ics`;
  link.click();
  URL.revokeObjectURL(url);
}

/** Unscheduled sorts last whichever direction the list runs. */
function sortByTime(list: Interview[], direction: 1 | -1): Interview[] {
  const keyOf = (i: Interview) => parseDate(i.scheduled_at)?.getTime() ?? null;
  return [...list].sort((a, b) => {
    const at = keyOf(a);
    const bt = keyOf(b);
    if (at === null || bt === null) return (at === null ? 1 : 0) - (bt === null ? 1 : 0);
    return (at - bt) * direction;
  });
}

export default function InterviewsView({
  interviews,
  applications,
  applicationsById,
  contactsById,
  onEdit,
  onChanged,
}: InterviewsViewProps) {
  // Read once per mount, for the same reason ActionQueue does: the split must
  // not shift under the reader between renders.
  const [now] = useState(() => Date.now());

  // Completed, or dated in the past, is history. Unscheduled is upcoming:
  // it is still something to do.
  const isPast = (i: Interview) => {
    if (i.completed) return true;
    const when = parseDate(i.scheduled_at);
    return when !== null && when.getTime() < now;
  };
  const upcoming = sortByTime(interviews.filter((i) => !isPast(i)), 1);
  const past = sortByTime(interviews.filter(isPast), -1);

  const card = (interview: Interview): ReactNode => {
    const application = applicationsById.get(interview.application_id);
    if (!application) return null;
    const contact = interview.contact_id ? contactsById.get(interview.contact_id) : null;
    const when = parseDate(interview.scheduled_at);

    return (
      <Panel key={interview.id} className="p-4 min-w-0">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="text-base font-semibold text-text break-words">
              {application.company} · {interview.round_name || "Interview"}
            </p>
            <p className="text-sm text-text-dim mt-0.5 tnum">
              {when ? when.toLocaleString() : "Unscheduled"}
            </p>
          </div>
          <div className="flex flex-wrap gap-2 shrink-0">
            <Button onClick={() => onEdit(application.id)}>Edit</Button>
            {when && (
              <Button icon={CalendarPlus} onClick={() => downloadIcs(interview, application, when)}>
                Add to calendar
              </Button>
            )}
          </div>
        </div>

        {contact && (
          <p className="text-sm text-text-dim mt-2 break-words">
            {contact.name}
            {contact.role_title ? `, ${contact.role_title}` : ""}
            {contact.email ? ` · ${contact.email}` : ""}
          </p>
        )}

        {interview.completed ? <p className="text-xs text-text-dim mt-2">Completed</p> : null}
        {interview.outcome && (
          <p className="text-sm text-text-dim mt-2 break-words">Outcome: {interview.outcome}</p>
        )}

        <p className="text-xs text-text-faint mt-2 break-all">
          Facet used: {application.resume_path || application.docx_path || "not yet cut"}
        </p>

        {interview.notes && (
          <p className="text-sm text-text-dim mt-2 text-pretty break-words">{interview.notes}</p>
        )}
      </Panel>
    );
  };

  return (
    <div className="flex flex-col gap-6 min-w-0">
      <CalendarPanel applications={applications} onChanged={onChanged} />

      {interviews.length === 0 ? (
        <EmptyState
          icon={CalendarX}
          title="No interviews yet"
          body="Add one against an application, or confirm the ones the calendar spots above. Facet never files an interview without asking."
          action={
            <Link href="#applications" className="btn btn-default">
              Open applications
            </Link>
          }
        />
      ) : (
        <>
          <div className="flex flex-col gap-2">
            <h3 className="text-sm font-semibold text-text">Upcoming</h3>
            {upcoming.length === 0 ? (
              <p className="text-sm text-text-faint">Nothing upcoming.</p>
            ) : (
              upcoming.map(card)
            )}
          </div>
          {past.length > 0 && (
            <div className="flex flex-col gap-2">
              <h3 className="text-sm font-semibold text-text">Past</h3>
              {past.map(card)}
            </div>
          )}
        </>
      )}
    </div>
  );
}
