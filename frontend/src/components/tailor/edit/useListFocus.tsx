"use client";

import { useLayoutEffect, useRef } from "react";

/** Puts focus somewhere sensible after a list changes: a removed row takes its
 *  focused button with it, and a moved row loses focus when React re-inserts
 *  its node. Callers name candidate `data-focus` values, best first. */
export function useListFocus<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const pending = useRef<string[] | null>(null);

  useLayoutEffect(() => {
    if (!pending.current) return;
    for (const name of pending.current) {
      const target = ref.current?.querySelector<HTMLButtonElement>(`[data-focus="${name}"]`);
      if (target && !target.disabled) {
        target.focus();
        break;
      }
    }
    pending.current = null;
  });

  const focusNext = (...names: string[]) => {
    pending.current = names;
  };

  return { ref, focusNext };
}
