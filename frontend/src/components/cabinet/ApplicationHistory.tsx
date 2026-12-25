"use client";

import type { ApplicationEvent } from "@/lib/api";
import { parseDate } from "@/lib/format";
import { STATUSES } from "@/lib/tracker";

interface ApplicationHistoryProps {
  /** null while loading. */
  events: ApplicationEvent[] | null;
  failed: boolean;
}

/** Status changes, oldest first. A failed load says so without taking the
 *  rest of the sheet down with it. */
export default function ApplicationHistory({ events, failed }: ApplicationHistoryProps) {
  return (
    <section aria-labelledby="history-heading" className="flex flex-col gap-2">
      <h3 id="history-heading" className="text-sm font-semibold text-text">
        History
      </h3>
      {failed ? (
        <p className="text-sm text-danger-text">Couldn&apos;t load the history.</p>
      ) : events === null ? (
        <p className="text-sm text-text-faint">Loading history...</p>
      ) : events.length === 0 ? (
        <p className="text-sm text-text-faint">No status changes recorded yet.</p>
      ) : (
        <ol className="flex flex-col gap-2">
          {events.map((event) => (
            <li key={event.id} className="text-sm min-w-0">
              <p className="text-text break-words">
                {STATUSES.find((s) => s.value === event.status)?.label ?? event.status}
                <span className="text-xs text-text-faint tnum">
                  {" "}· {parseDate(event.occurred_at)?.toLocaleString() ?? ""}
                </span>
              </p>
              {event.note && <p className="text-xs text-text-dim break-words">{event.note}</p>}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
