"use client";

import { useId } from "react";
import CopyButton from "@/components/ui/CopyButton";
import {
  applyProposal,
  LIMITS,
  roleSection,
  rowsFor,
  sectionValue,
  type CutDraft,
  type CutRole,
  type Section as SectionName,
  type TextSection,
} from "@/lib/cut";
import BulletsEditor from "./BulletsEditor";
import RegenerateControl from "./RegenerateControl";
import Section from "./Section";
import SkillsEditor from "./SkillsEditor";
import type { RewriteControls } from "./useRewrite";

interface EditorProps {
  draft: CutDraft;
  edit: (change: (draft: CutDraft) => CutDraft) => void;
  /** Null when there is no job description for the AI to work from. */
  rewrite: RewriteControls | null;
}

function Rewrite({
  section,
  name,
  draft,
  edit,
  rewrite,
}: EditorProps & { section: SectionName; name: string }) {
  if (!rewrite) return null;
  return (
    <div className="mt-3">
      <RegenerateControl
        section={section}
        name={name}
        value={sectionValue(draft, section)}
        onApply={(value) => edit((d) => applyProposal(d, section, value))}
        controls={rewrite}
      />
    </div>
  );
}

const FIELD_OF = {
  summary: "summary",
  cover_letter: "coverLetter",
  recruiter_summary: "recruiter",
} as const;

function TextEditor({
  section,
  title,
  minimumRows,
  ...editor
}: EditorProps & {
  section: TextSection;
  title: string;
  minimumRows: number;
}) {
  const titleId = useId();
  const field = FIELD_OF[section];
  const value = editor.draft[field];
  return (
    <Section title={title} titleId={titleId} action={<CopyButton text={value} />}>
      <textarea
        className="field resize-y"
        aria-labelledby={titleId}
        rows={rowsFor(value, minimumRows)}
        maxLength={LIMITS.textChars}
        value={value}
        onChange={(e) => {
          const text = e.target.value;
          editor.edit((d) => ({ ...d, [field]: text }));
        }}
      />
      <Rewrite {...editor} section={section} name={title.toLowerCase()} />
    </Section>
  );
}

function RoleEditor({ role, ...editor }: EditorProps & { role: CutRole }) {
  return (
    <div className="panel-inset p-3 sm:p-4 min-w-0">
      <h3 className="text-sm font-semibold text-text mb-3 break-words">
        {role.title} · {role.company}
      </h3>
      <BulletsEditor
        company={role.company || role.title}
        items={editor.draft.bullets[role.id] ?? []}
        onChange={(items) =>
          editor.edit((d) => ({ ...d, bullets: { ...d.bullets, [role.id]: items } }))
        }
      />
      <Rewrite
        {...editor}
        section={roleSection(role.id)}
        name={`bullets for ${role.title} at ${role.company}`}
      />
    </div>
  );
}

/** Every editable section, always open. */
export default function EditorSections({ roles, ...editor }: EditorProps & { roles: CutRole[] }) {
  return (
    <>
      <TextEditor {...editor} section="summary" title="Executive summary" minimumRows={4} />

      <Section title="Skills">
        <SkillsEditor
          items={editor.draft.skills}
          onChange={(skills) => editor.edit((d) => ({ ...d, skills }))}
        />
        <Rewrite {...editor} section="skills" name="skills" />
      </Section>

      <Section title="Tailored bullets">
        <div className="flex flex-col gap-3">
          {roles.map((role) => (
            <RoleEditor key={role.id} {...editor} role={role} />
          ))}
        </div>
      </Section>

      <TextEditor {...editor} section="cover_letter" title="Cover letter" minimumRows={10} />
      <TextEditor
        {...editor}
        section="recruiter_summary"
        title="Recruiter pitch"
        minimumRows={4}
      />
    </>
  );
}
