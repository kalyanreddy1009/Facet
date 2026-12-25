"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import ConfirmButton from "@/components/cabinet/ConfirmButton";
import TemplatePicker from "@/components/tailor/TemplatePicker";
import LoadingOverlay from "@/components/ui/LoadingOverlay";
import Toaster from "@/components/ui/Toaster";
import { draftProblem, type CutResponse } from "@/lib/cut";
import { useToasts } from "@/lib/useToasts";
import ActionBar from "./ActionBar";
import ClaimPanels from "./ClaimPanels";
import DraftNotices from "./DraftNotices";
import EditorSections from "./EditorSections";
import PreviewSheet from "./PreviewSheet";
import ResultHeader from "./ResultHeader";
import SkillAlignment from "./SkillAlignment";
import { useCutEditing, type CutEditing } from "./useCutEditing";
import { useRecut } from "./useRecut";
import { useRewrite } from "./useRewrite";

function CutAgain({ editing, onConfirm }: { editing: CutEditing; onConfirm: () => void }) {
  return (
    <div className="flex justify-start">
      <ConfirmButton
        label="Cut again"
        message="This replaces the text here, including your edits, with a new cut."
        confirmLabel="Cut again"
        disabled={editing.saving}
        onConfirm={onConfirm}
      />
    </div>
  );
}

/** While a new cut runs the editor is inert, so focus is on the overlay. When
 *  it ends, focus goes back to where the cut was asked for. */
function useFocusAfter(running: boolean, target: React.RefObject<HTMLDivElement | null>) {
  const was = useRef(false);
  useEffect(() => {
    if (was.current && !running) target.current?.querySelector("button")?.focus();
    was.current = running;
  }, [running, target]);
}

/** The loaded facet: what was cut, every field of it, and what to do next. */
export default function CutEditor({
  initial,
  onReload,
}: {
  initial: CutResponse;
  /** Given the version on screen, whose unsaved edits are being given up. */
  onReload: (current: CutResponse) => void;
}) {
  const { toasts, push, dismiss, hold, resume } = useToasts();
  const editing = useCutEditing(
    initial,
    useCallback(() => push("Saved", { tone: "success" }), [push])
  );
  const { cut, draft, dirty } = editing;
  const { application } = cut;
  const rewrite = useRewrite(application.id);
  const recut = useRecut({
    onDone: editing.replace,
    onError: (message, hint) => push(message, { hint }),
  });
  const [previewing, setPreviewing] = useState(false);
  const closePreview = useCallback(() => setPreviewing(false), []);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const cutAgainRef = useRef<HTMLDivElement>(null);
  useFocusAfter(recut.loading, cutAgainRef);
  const description = application.job_description?.trim() ? application.job_description : null;

  const discard = () => {
    rewrite.reset();
    editing.discard();
    // The button that had focus is disabled once there is nothing to discard.
    headingRef.current?.focus();
  };

  const openPreview = () => {
    const problem = draftProblem(draft);
    if (problem) editing.fail(problem);
    else setPreviewing(true);
  };

  const cutAgain = () => {
    if (!description) return;
    rewrite.reset();
    void recut.start({
      application_id: application.id,
      company: application.company,
      role_title: application.role_title,
      job_description: description,
      job_url: application.job_url ?? undefined,
      target_role: application.target_role ?? undefined,
      truthfulness_mode: cut.truthfulness_mode,
      resume_template: editing.template ?? undefined,
    });
  };

  return (
    <>
      <div className="flex flex-col gap-4" inert={recut.loading}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h1 ref={headingRef} tabIndex={-1} className="text-2xl font-semibold text-text">
            Edit facet
          </h1>
          <Link href="/cabinet" className="btn btn-ghost">
            Back to Cabinet
          </Link>
        </div>
        <DraftNotices
          editing={editing}
          onDiscard={discard}
          onDiscardOld={() => {
            editing.discardOld();
            headingRef.current?.focus();
          }}
        />
        <ResultHeader
          result={cut}
          note={dirty ? "Downloads have the last saved version." : undefined}
        />
        <ClaimPanels issues={cut.claim_issues ?? []} />
        <TemplatePicker
          value={editing.template}
          onChange={editing.chooseTemplate}
          disabled={recut.loading}
        />
        <SkillAlignment fields={cut.tailored_fields} />
        {!description && (
          <p className="text-sm text-text-faint">
            This application has no job description, so AI rewrites and a new cut are unavailable.
          </p>
        )}
        <EditorSections
          roles={cut.roles}
          draft={draft}
          edit={editing.edit}
          rewrite={description ? rewrite : null}
        />
        {description && (
          <div ref={cutAgainRef}>
            <CutAgain editing={editing} onConfirm={cutAgain} />
          </div>
        )}
        <ActionBar
          dirty={dirty}
          saving={editing.saving}
          failure={editing.failure}
          onSave={() => void editing.save()}
          onPreview={openPreview}
          onDiscard={discard}
          onReload={() => onReload(cut)}
        />

        {previewing && (
          <PreviewSheet
            applicationId={application.id}
            edits={editing.edits()}
            coverLetterEmpty={draft.coverLetter.trim() === ""}
            onClose={closePreview}
          />
        )}
      </div>
      {recut.loading && (
        <LoadingOverlay
          queuePosition={recut.queuePosition}
          onCancel={() => {
            recut.cancel();
            push("Cut cancelled", { tone: "info" });
          }}
        />
      )}
      <Toaster toasts={toasts} onDismiss={dismiss} onHold={hold} onResume={resume} />
    </>
  );
}
