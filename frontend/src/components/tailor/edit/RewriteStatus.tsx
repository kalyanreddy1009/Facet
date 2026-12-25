"use client";

import { useEffect, useRef, useState } from "react";
import { Loader2 } from "lucide-react";
import Button from "@/components/ui/Button";
import { formatElapsed } from "@/lib/format";

export function waitingText(position: number | null): string {
  return position !== null && position > 0 ? `Waiting, ${position} in the queue` : "Rewriting";
}

/** Progress of a running rewrite, inline so the other sections stay usable. */
export default function RewriteStatus({
  position,
  startedAt,
  onCancel,
}: {
  position: number | null;
  startedAt: number;
  onCancel: () => void;
}) {
  const [elapsed, setElapsed] = useState(0);
  const cancelRef = useRef<HTMLButtonElement>(null);

  // Takes focus because the button that started the rewrite is gone.
  useEffect(() => cancelRef.current?.focus(), []);

  useEffect(() => {
    const timer = setInterval(
      () => setElapsed(Math.floor((Date.now() - startedAt) / 1000)),
      1000
    );
    return () => clearInterval(timer);
  }, [startedAt]);

  return (
    <div className="preflight flex-wrap items-center">
      <Loader2 className="w-4 h-4 text-text-faint animate-spin shrink-0" aria-hidden />
      <p className="text-sm text-text flex-1 min-w-0">
        {waitingText(position)}{" "}
        <span className="text-text-faint tnum">{formatElapsed(elapsed)} elapsed</span>
      </p>
      <Button ref={cancelRef} className="btn-sm" onClick={onCancel}>
        Cancel
      </Button>
    </div>
  );
}
