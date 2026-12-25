"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import clsx from "clsx";
import { RefreshCw } from "lucide-react";
import {
  ApiError,
  api,
  type Application,
  type CalendarConfidence,
  type CalendarConfig,
  type CalendarSuggestion,
} from "@/lib/api";
import { parseDate } from "@/lib/format";
import Button from "@/components/ui/Button";
import ConfirmButton from "@/components/cabinet/ConfirmButton";

/** Words, not scores. "Medium" tells a person nothing about why Facet
 *  thought the event was an interview. */
const CONFIDENCE: Record<CalendarConfidence, { text: string; tone: string }> = {
  high: { text: "Matched a contact", tone: "badge-ok" },
  medium: { text: "Matched the company", tone: "badge-accent" },
  low: { text: "Looks like an interview", tone: "" },
};

interface CalendarPanelProps {
  applications: Application[];
  /** An interview was added from a suggestion; the page should reload. */
  onChanged: () => void;
}

/** What the person has chosen for one suggestion so far. */
interface Choice {
  applicationId: string;
  roundName: string;
}

interface SyncNote {
  tone: "ok" | "error";
  text: string;
}

function messageOf(err: unknown): string {
  return err instanceof ApiError ? err.message : "Something went wrong with the calendar";
}

/** The chosen application, but only while it still exists. One deleted since
 *  the pick was made counts as unpicked, so Add stays disabled. */
function chosenId(pick: Choice, applications: Application[]): string {
  return applications.some((a) => String(a.id) === pick.applicationId) ? pick.applicationId : "";
}

/** The suggestion's own match is the starting point, so a person only has to
 *  confirm it rather than pick from scratch. */
function pickFor(suggestion: CalendarSuggestion, picks: Record<number, Choice>): Choice {
  return (
    picks[suggestion.id] ?? {
      applicationId: suggestion.application_id ? String(suggestion.application_id) : "",
      roundName: "",
    }
  );
}

export default function CalendarPanel({ applications, onChanged }: CalendarPanelProps) {
  const [config, setConfig] = useState<CalendarConfig | null>(null);
  const [configError, setConfigError] = useState<string | null>(null);
  const [suggestions, setSuggestions] = useState<CalendarSuggestion[] | null>(null);
  const [suggestionsError, setSuggestionsError] = useState<string | null>(null);
  const [address, setAddress] = useState("");
  const [busy, setBusy] = useState<"connect" | "sync" | "disconnect" | null>(null);
  // A set, so one row finishing does not clear the busy state of another.
  const [rowBusy, setRowBusy] = useState<Set<number>>(() => new Set());
  const [connectError, setConnectError] = useState<string | null>(null);
  const [syncNote, setSyncNote] = useState<SyncNote | null>(null);
  const [rowError, setRowError] = useState<string | null>(null);
  const [picks, setPicks] = useState<Record<number, Choice>>({});
  // Where focus lands after a suggestion is handled: its row is about to go,
  // and focus would otherwise fall to the body.
  const headingRef = useRef<HTMLHeadingElement>(null);

  // Each load starts with no synchronous state writes; the results arrive
  // after the await, so an effect can safely call it.
  const loadSuggestions = useCallback(async () => {
    try {
      setSuggestions(await api.calendarSuggestions());
      setSuggestionsError(null);
    } catch (err) {
      setSuggestionsError(messageOf(err));
    }
  }, []);

  const load = useCallback(async () => {
    try {
      const next = await api.calendarConfig();
      setConfig(next);
      setConfigError(null);
      if (next.configured) await loadSuggestions();
      else setSuggestions([]);
    } catch (err) {
      setConfigError(messageOf(err));
    }
  }, [loadSuggestions]);

  useEffect(() => {
    void load();
  }, [load]);

  const connect = async () => {
    const value = address.trim();
    if (!value) return;
    setBusy("connect");
    setConnectError(null);
    try {
      const next = await api.connectCalendar(value);
      setConfig(next);
      setAddress("");
      await loadSuggestions();
    } catch (err) {
      // The address stays in the box on failure, so it can be corrected.
      setConnectError(messageOf(err));
    } finally {
      setBusy(null);
    }
  };

  const sync = async () => {
    setBusy("sync");
    setSyncNote(null);
    try {
      const result = await api.syncCalendar();
      if ("error" in result) {
        setSyncNote({ tone: "error", text: `${result.error}. ${result.hint}` });
      } else if ("skipped" in result) {
        setSyncNote({ tone: "ok", text: result.skipped });
      } else {
        const n = result.new_suggestions;
        setSyncNote({
          tone: "ok",
          text: n === 0 ? "No new events look like interviews." : `${n} new ${n === 1 ? "suggestion" : "suggestions"}.`,
        });
      }
      await loadSuggestions();
    } catch (err) {
      setSyncNote({ tone: "error", text: messageOf(err) });
    } finally {
      setBusy(null);
    }
  };

  const disconnect = async () => {
    setBusy("disconnect");
    setSyncNote(null);
    try {
      setConfig(await api.disconnectCalendar());
      setSuggestions([]);
    } catch (err) {
      setSyncNote({ tone: "error", text: messageOf(err) });
    } finally {
      setBusy(null);
    }
  };

  const setPick = (suggestion: CalendarSuggestion, patch: Partial<Choice>) => {
    setPicks((prev) => ({
      ...prev,
      [suggestion.id]: { ...pickFor(suggestion, prev), ...patch },
    }));
  };

  const confirm = async (suggestion: CalendarSuggestion) => {
    const pick = pickFor(suggestion, picks);
    const chosen = chosenId(pick, applications);
    if (!chosen) {
      setRowError("Choose the application this interview belongs to first.");
      return;
    }
    setRowBusy((prev) => new Set(prev).add(suggestion.id));
    setRowError(null);
    try {
      await api.confirmCalendarSuggestion(suggestion.id, {
        application_id: Number(chosen),
        round_name: pick.roundName.trim() || undefined,
      });
      onChanged();
      await loadSuggestions();
      headingRef.current?.focus();
    } catch (err) {
      setRowError(messageOf(err));
      // 409 means it was already handled elsewhere; the list is stale.
      if (err instanceof ApiError && err.status === 409) await loadSuggestions();
    } finally {
      setRowBusy((prev) => {
        const next = new Set(prev);
        next.delete(suggestion.id);
        return next;
      });
    }
  };

  const dismiss = async (id: number) => {
    setRowError(null);
    try {
      await api.dismissCalendarSuggestion(id);
      await loadSuggestions();
      headingRef.current?.focus();
    } catch (err) {
      setRowError(messageOf(err));
    }
  };

  const heading = (
    <h3
      id="calendar-heading"
      ref={headingRef}
      tabIndex={-1}
      className="text-sm font-semibold text-text outline-none"
    >
      Calendar
    </h3>
  );

  if (config === null) {
    return (
      <section aria-labelledby="calendar-heading" className="panel p-4 flex flex-col gap-3 min-w-0">
        {heading}
        {configError ? (
          <div className="flex flex-col gap-2 items-start">
            <p role="alert" className="text-sm text-danger-text break-words">{configError}</p>
            <Button onClick={() => void load()}>Try again</Button>
          </div>
        ) : (
          <p className="text-sm text-text-faint" role="status">Checking your calendar...</p>
        )}
      </section>
    );
  }

  return (
    <section aria-labelledby="calendar-heading" className="panel p-4 flex flex-col gap-4 min-w-0">
      {heading}

      {!config.configured ? (
        <form
          className="flex flex-col gap-2 min-w-0"
          onSubmit={(event) => {
            event.preventDefault();
            void connect();
          }}
        >
          <label className="label" htmlFor="calendar-ics">
            Secret calendar address (.ics)
          </label>
          <input
            id="calendar-ics"
            type="password"
            autoComplete="off"
            spellCheck={false}
            className="field"
            aria-describedby="calendar-help"
            value={address}
            onChange={(e) => setAddress(e.target.value)}
          />
          <p id="calendar-help" className="text-xs text-text-faint text-pretty">
            Facet reads this calendar only. The address stays on your Facet server.
          </p>
          {connectError && (
            <p role="alert" className="text-sm text-danger-text break-words">{connectError}</p>
          )}
          <div>
            <Button type="submit" variant="primary" loading={busy === "connect"} disabled={!address.trim()}>
              Connect calendar
            </Button>
          </div>
        </form>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-3 min-w-0">
          <p className="mono text-xs text-text-dim break-all min-w-0">{config.masked_url}</p>
          <div className="flex flex-wrap gap-2">
            <Button icon={RefreshCw} loading={busy === "sync"} onClick={() => void sync()}>
              Check now
            </Button>
            <ConfirmButton
              label="Disconnect"
              message="Facet stops reading this calendar and forgets the address. Interviews you already added stay."
              confirmLabel="Disconnect"
              onConfirm={() => void disconnect()}
            />
          </div>
        </div>
      )}

      {syncNote && (
        <p
          role={syncNote.tone === "error" ? "alert" : "status"}
          className={clsx("text-sm break-words text-pretty", syncNote.tone === "error" ? "text-danger-text" : "text-text-dim")}
        >
          {syncNote.text}
        </p>
      )}

      {config.configured && (
        <Suggestions
        suggestions={suggestions}
        suggestionsError={suggestionsError}
        applications={applications}
        picks={picks}
        rowBusy={rowBusy}
        rowError={rowError}
        onPick={setPick}
        onConfirm={(s) => void confirm(s)}
        onDismiss={(id) => void dismiss(id)}
        onRetry={() => void loadSuggestions()}
        />
      )}
    </section>
  );
}

interface SuggestionsProps {
  suggestions: CalendarSuggestion[] | null;
  suggestionsError: string | null;
  applications: Application[];
  picks: Record<number, Choice>;
  rowBusy: Set<number>;
  rowError: string | null;
  onPick: (suggestion: CalendarSuggestion, patch: Partial<Choice>) => void;
  onConfirm: (suggestion: CalendarSuggestion) => void;
  onDismiss: (id: number) => void;
  onRetry: () => void;
}

function Suggestions({
  suggestions,
  suggestionsError,
  applications,
  picks,
  rowBusy,
  rowError,
  onPick,
  onConfirm,
  onDismiss,
  onRetry,
}: SuggestionsProps) {
  if (suggestionsError) {
    return (
      <div className="flex flex-col gap-2 items-start">
        <p role="alert" className="text-sm text-danger-text break-words">{suggestionsError}</p>
        <Button onClick={onRetry}>Try again</Button>
      </div>
    );
  }
  if (suggestions === null) {
    return <p className="text-sm text-text-faint" role="status">Looking for interviews...</p>;
  }
  if (suggestions.length === 0) {
    return (
      <p className="text-sm text-text-faint text-pretty">
        No suggestions waiting. Check now to look at the calendar again.
      </p>
    );
  }

  return (
    <div className="flex flex-col gap-3 min-w-0">
      <p className="label">Suggested interviews</p>
      {rowError && <p role="alert" className="text-sm text-danger-text break-words">{rowError}</p>}
      <ul className="flex flex-col gap-3">
        {suggestions.map((suggestion) => {
          const pick = pickFor(suggestion, picks);
          const chosen = chosenId(pick, applications);
          const title = suggestion.event_title;
          const when = parseDate(suggestion.scheduled_at);
          const confidence = CONFIDENCE[suggestion.confidence];
          const selectId = `suggestion-app-${suggestion.id}`;
          const roundId = `suggestion-round-${suggestion.id}`;
          return (
            <li key={suggestion.id} className="panel-raised p-3 flex flex-col gap-3 min-w-0">
              <div className="flex flex-col gap-1 min-w-0">
                <p className="text-sm font-semibold text-text break-words">{suggestion.event_title}</p>
                <p className="text-xs text-text-dim tnum">{when ? when.toLocaleString() : "Time not given"}</p>
                <span className={clsx("badge self-start", confidence.tone)}>{confidence.text}</span>
              </div>
              <div className="flex flex-col gap-1.5">
                <label className="label" htmlFor={selectId}>
                  Application
                </label>
                <select
                  id={selectId}
                  aria-label={`Application for ${title}`}
                  className="field"
                  value={chosen}
                  onChange={(e) => onPick(suggestion, { applicationId: e.target.value })}
                >
                  <option value="">Choose an application</option>
                  {applications.map((app) => (
                    <option key={app.id} value={String(app.id)}>
                      {app.company} · {app.role_title}
                    </option>
                  ))}
                </select>
              </div>
              <div className="flex flex-col gap-1.5">
                <label className="label" htmlFor={roundId}>
                  Round name
                </label>
                <input
                  id={roundId}
                  aria-label={`Round name for ${title}`}
                  className="field"
                  placeholder="e.g. Phone screen"
                  value={pick.roundName}
                  onChange={(e) => onPick(suggestion, { roundName: e.target.value })}
                />
              </div>
              <div className="flex flex-wrap gap-2">
                <Button
                  variant="primary"
                  loading={rowBusy.has(suggestion.id)}
                  aria-label={`Add interview for ${title}`}
                  disabled={!chosen}
                  onClick={() => onConfirm(suggestion)}
                >
                  Add interview
                </Button>
                <Button variant="quiet" aria-label={`Dismiss ${title}`} onClick={() => onDismiss(suggestion.id)}>
                  Dismiss
                </Button>
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
