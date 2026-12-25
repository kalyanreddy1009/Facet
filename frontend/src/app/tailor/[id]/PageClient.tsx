"use client";

/** A saved facet, reopened. Loading it is all this file does; the editor
 *  takes over once there is something to edit. */

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { FileQuestion, PlugZap } from "lucide-react";
import CutEditor from "@/components/tailor/edit/CutEditor";
import { fetchCut } from "@/components/tailor/edit/cutApi";
import NotEditable from "@/components/tailor/edit/NotEditable";
import Button from "@/components/ui/Button";
import EmptyState from "@/components/ui/EmptyState";
import { Skeleton } from "@/components/ui/Skeleton";
import { api, ApiError, isAborted, type Application } from "@/lib/api";
import { draftKey, removeStoredDrafts, type CutResponse } from "@/lib/cut";

type Load =
  | { status: "loading" }
  | { status: "ready"; cut: CutResponse }
  | { status: "missing"; message: string }
  | { status: "uncut"; application: Application }
  | { status: "error"; message: string; hint?: string };

function failed(err: unknown): Load {
  const message = err instanceof Error ? err.message : "Loading this facet failed";
  if (err instanceof ApiError && err.status === 404) return { status: "missing", message };
  return { status: "error", message, hint: err instanceof ApiError ? err.hint : undefined };
}

/** A 404 for the facet does not mean the application is gone. */
async function explain(id: number, err: unknown): Promise<Load> {
  const load = failed(err);
  if (load.status !== "missing" || !/saved facet/i.test(load.message)) return load;
  try {
    const applications = await api.listApplications();
    const application = applications.find((item) => item.id === id);
    return application ? { status: "uncut", application } : load;
  } catch (lookup) {
    return failed(lookup);
  }
}

function Loading() {
  return (
    <div role="status" className="flex flex-col gap-4">
      <span className="sr-only">Loading your facet</span>
      <Skeleton className="h-8 w-40" />
      <Skeleton className="h-36 w-full" />
      <Skeleton className="h-24 w-full" />
      <Skeleton className="h-64 w-full" />
    </div>
  );
}

function Missing({ message }: { message: string }) {
  return (
    <EmptyState
      icon={FileQuestion}
      title="There is no facet here"
      body={message}
      action={
        <div className="flex flex-wrap justify-center gap-2">
          <Link href="/tailor" className="btn btn-primary">
            Cut a facet
          </Link>
          <Link href="/cabinet" className="btn btn-default">
            Open your Cabinet
          </Link>
        </div>
      }
    />
  );
}

export default function CutPage({ id }: { id: string }) {
  const applicationId = /^[1-9]\d{0,14}$/.test(id) ? Number(id) : null;
  const [attempt, setAttempt] = useState(0);
  const [load, setLoad] = useState<Load>({ status: "loading" });
  /** The draft given up by "Reload the latest", removed once that has worked. */
  const dropping = useRef<string | null>(null);

  useEffect(() => {
    if (applicationId === null) return;
    const controller = new AbortController();
    fetchCut(applicationId, controller.signal)
      .then((cut) => {
        if (controller.signal.aborted) return;
        if (dropping.current) {
          removeStoredDrafts(() => window.sessionStorage, [dropping.current]);
          dropping.current = null;
        }
        setLoad({ status: "ready", cut });
      })
      .catch(async (err: unknown) => {
        if (controller.signal.aborted || isAborted(err)) return;
        const next = await explain(applicationId, err);
        if (!controller.signal.aborted) setLoad(next);
      });
    return () => controller.abort();
  }, [applicationId, attempt]);

  const retry = () => {
    setLoad({ status: "loading" });
    setAttempt((n) => n + 1);
  };

  const reloadLatest = (current: CutResponse) => {
    dropping.current = draftKey(current);
    retry();
  };

  return (
    <main className="max-w-shell mx-auto px-5 sm:px-8 py-8 sm:py-10">
      <div className="max-w-4xl">
        {applicationId === null ? (
          <Missing message="That address does not name an application." />
        ) : load.status === "loading" ? (
          <Loading />
        ) : load.status === "missing" ? (
          <Missing message={load.message} />
        ) : load.status === "uncut" ? (
          <NotEditable application={load.application} />
        ) : load.status === "error" ? (
          <div role="alert">
            <EmptyState
              icon={PlugZap}
              title={load.message}
              body={load.hint ?? "Your saved facet is safe. Try again in a moment."}
              action={<Button onClick={retry}>Try again</Button>}
            />
          </div>
        ) : (
          <CutEditor initial={load.cut} onReload={reloadLatest} />
        )}
      </div>
    </main>
  );
}
