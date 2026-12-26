"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import { Briefcase, Plus, SearchX } from "lucide-react";
import { API_BASE, type Application } from "@/lib/api";
import { timeAgo } from "@/lib/format";
import { STATUSES, filterApplications, type SortKey, type StatusFilter } from "@/lib/tracker";
import Button from "@/components/ui/Button";
import EmptyState from "@/components/ui/EmptyState";

const PAGE_SIZE = 25;

/** Good news reads green, a closed door reads red, and everything in between
 *  stays neutral so the one that needs a look stands out. */
const TONE: Record<Application["status"], string> = {
  Saved: "",
  Cut: "badge-accent",
  Set: "badge-accent",
  Interviewing: "badge-ok",
  Offer: "badge-ok",
  Rejected: "badge-danger",
};

interface ApplicationsViewProps {
  applications: Application[];
  onOpen: (id: number) => void;
  onAdd: () => void;
}

export default function ApplicationsView({ applications, onOpen, onAdd }: ApplicationsViewProps) {
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState<StatusFilter>("all");
  const [sort, setSort] = useState<SortKey>("recent");
  const [shown, setShown] = useState(PAGE_SIZE);

  const matches = useMemo(
    () => filterApplications(applications, { query, status, sort }),
    [applications, query, status, sort]
  );
  const visible = matches.slice(0, shown);
  const activeCount = applications.filter((a) => a.status !== "Rejected").length;

  const clearFilters = () => {
    setQuery("");
    setStatus("all");
    setShown(PAGE_SIZE);
  };

  if (applications.length === 0) {
    return (
      <EmptyState
        icon={Briefcase}
        title="No applications yet"
        body="Add one by hand, or cut a facet on The Rough and it lands here."
        action={
          <div className="flex flex-wrap justify-center gap-2">
            <Button variant="primary" icon={Plus} onClick={onAdd}>
              Add application
            </Button>
            <Link href="/rough" className="btn btn-default">
              Find a job on The Rough
            </Link>
          </div>
        }
      />
    );
  }

  return (
    <div className="flex flex-col gap-4 min-w-0">
      <div className="flex flex-wrap items-center gap-2">
        <input
          type="search"
          className="field min-w-0 sm:flex-1 sm:basis-56"
          aria-label="Search applications"
          placeholder="Search company, role or notes"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setShown(PAGE_SIZE);
          }}
        />
        {/* `.field` is always as wide as its container, so the pair needs a real
            width here: sized to its content it pushed the page sideways. */}
        <div className="grid w-full min-w-0 grid-cols-2 gap-2 sm:w-96">
          <select
            className="field min-w-0"
            aria-label="Filter by status"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value as StatusFilter);
              setShown(PAGE_SIZE);
            }}
          >
            <option value="all">All ({applications.length})</option>
            <option value="active">Active ({activeCount})</option>
            {STATUSES.map((s) => (
              <option key={s.value} value={s.value}>
                {`${s.label} (${applications.filter((a) => a.status === s.value).length})`}
              </option>
            ))}
          </select>
          <select
            className="field min-w-0"
            aria-label="Sort applications"
            value={sort}
            onChange={(e) => {
              setSort(e.target.value as SortKey);
              setShown(PAGE_SIZE);
            }}
          >
            <option value="recent">Recently updated</option>
            <option value="company">Company A-Z</option>
            <option value="clarity">Clarity score</option>
          </select>
        </div>
        <Button variant="primary" icon={Plus} className="w-full sm:w-auto" onClick={onAdd}>
          Add application
        </Button>
      </div>

      {matches.length === 0 ? (
        <EmptyState
          icon={SearchX}
          title="Nothing matches"
          body="No application fits these filters."
          action={<Button onClick={clearFilters}>Clear filters</Button>}
        />
      ) : (
        <>
          <ul className="flex flex-col gap-2">
            {visible.map((app) => {
              const label = STATUSES.find((s) => s.value === app.status)?.label ?? app.status;
              return (
                <li key={app.id}>
                  <button
                    type="button"
                    onClick={() => onOpen(app.id)}
                    className="panel row-hover w-full min-w-0 p-4 text-left flex flex-wrap items-center justify-between gap-3"
                  >
                    <span className="min-w-0">
                      <span className="block text-sm font-semibold text-text truncate">
                        {app.company} · {app.role_title}
                      </span>
                      <span className="block text-xs text-text-faint mt-0.5">
                        Updated {timeAgo(app.updated_at)}
                      </span>
                    </span>
                    <span className="flex items-center gap-2 shrink-0">
                      {app.ats_score !== null && (
                        <span className="text-xs text-text-faint tnum">Clarity {app.ats_score}</span>
                      )}
                      <span className={clsx("badge", TONE[app.status])}>{label}</span>
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-xs text-text-faint tnum">
              Showing {visible.length} of {matches.length}
            </p>
            {matches.length > shown && (
              <Button onClick={() => setShown((n) => n + PAGE_SIZE)}>Show more</Button>
            )}
          </div>
        </>
      )}

      <div className="flex flex-wrap items-center gap-2 text-sm text-text-dim">
        <span>Export all applications:</span>
        <a href={`${API_BASE}/api/tracker/export?format=csv`} download className="btn btn-default">
          Spreadsheet (CSV)
        </a>
        <a href={`${API_BASE}/api/tracker/export?format=json`} download className="btn btn-default">
          Full details (JSON)
        </a>
        <span className="text-xs text-text-faint">Saved facets and files are not included.</span>
      </div>
    </div>
  );
}
