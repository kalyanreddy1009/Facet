"use client";

import { useCallback, useEffect, useState } from "react";
import { ApiError } from "@/lib/api";
import {
  changedEdits,
  draftFromCut,
  draftKey,
  draftProblem,
  isDirty,
  openDraft,
  rebaseDraft,
  removeStoredDrafts,
  writeStoredDraft,
  type CutDraft,
  type CutEdits,
  type CutResponse,
} from "@/lib/cut";
import { saveCut } from "./cutApi";

export interface SaveFailure {
  conflict: boolean;
  message: string;
}

const tabStorage = () => window.sessionStorage;


/** Keeps the unsaved draft in the tab and warns before the page is unloaded. */
function useDraftGuard(cut: CutResponse, base: CutDraft, draft: CutDraft, dirty: boolean): void {
  useEffect(() => {
    if (dirty) writeStoredDraft(tabStorage, cut, base, draft);
    else removeStoredDrafts(tabStorage, [draftKey(cut)]);
  }, [cut, base, draft, dirty]);

  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      // Older browsers only prompt when this is set.
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
}

/** Draft, saved state and saving for one facet. */
export function useCutEditing(initial: CutResponse, onSaved: () => void) {
  const [state, setState] = useState(() => ({
    cut: initial,
    ...openDraft(tabStorage, initial),
  }));
  /** The template the picker reports when none is stored. Not a change. */
  const [fallback, setFallback] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [failure, setFailure] = useState<SaveFailure | null>(null);
  const { cut, base, draft } = state;
  const dirty = isDirty(base, draft);
  useDraftGuard(cut, base, draft, dirty);

  const edit = useCallback((change: (draft: CutDraft) => CutDraft) => {
    setState((s) => ({ ...s, draft: change(s.draft) }));
  }, []);

  /** What preview and save send, naming the template the person can see. */
  const edits = (): CutEdits => {
    const changes = changedEdits(base, draft);
    return draft.template === null && fallback
      ? { ...changes, resume_template: fallback }
      : changes;
  };

  const save = async () => {
    const problem = draftProblem(draft);
    setFailure(problem ? { conflict: false, message: problem } : null);
    if (problem || saving) return;
    const sent = draft;
    setSaving(true);
    try {
      const next = await saveCut(cut, edits());
      // What was sent is saved; anything typed since is written again below.
      removeStoredDrafts(tabStorage, [draftKey(cut)]);
      const nextBase = draftFromCut(next);
      setState((s) => ({
        ...s,
        cut: next,
        base: nextBase,
        draft: rebaseDraft(sent, nextBase, s.draft),
        restored: false,
      }));
      onSaved();
    } catch (err) {
      const conflict = err instanceof ApiError && err.status === 409;
      const message = err instanceof Error ? err.message : "Saving failed";
      setFailure({ conflict, message });
    } finally {
      setSaving(false);
    }
  };

  const chooseTemplate = (template: string) => {
    // The picker's first report, when nothing is stored, is not a choice.
    if (draft.template === null && fallback === null) setFallback(template);
    else edit((d) => ({ ...d, template }));
  };

  const discard = () => {
    setFailure(null);
    setState((s) => ({ ...s, draft: s.base, restored: false }));
  };

  /** A new cut replaces everything, unsaved text included. */
  const replace = (next: CutResponse) => {
    const fresh = draftFromCut(next);
    removeStoredDrafts(tabStorage, [draftKey(cut)]);
    setFailure(null);
    setState((s) => ({ ...s, cut: next, base: fresh, draft: fresh, restored: false }));
  };

  const discardOld = () => {
    removeStoredDrafts(tabStorage, state.old.map((item) => item.key));
    setState((s) => ({ ...s, old: [] }));
  };

  return {
    ...state,
    dirty,
    saving,
    failure,
    template: draft.template ?? fallback,
    edit,
    edits,
    save,
    discard,
    discardOld,
    replace,
    chooseTemplate,
    fail: (message: string) => setFailure({ conflict: false, message }),
  };
}

export type CutEditing = ReturnType<typeof useCutEditing>;
