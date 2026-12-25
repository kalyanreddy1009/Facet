"use client";

import Link from "next/link";
import { PencilLine } from "lucide-react";
import CopyButton from "@/components/ui/CopyButton";
import type { TailorResponse } from "@/lib/api";
import type { CutRole } from "@/lib/cut";
import ClaimPanels from "./edit/ClaimPanels";
import ResultHeader from "./edit/ResultHeader";
import Section from "./edit/Section";
import SkillAlignment from "./edit/SkillAlignment";

interface TailorResultProps {
  /** `roles` is absent on jobs that finished before cuts were saved. */
  result: TailorResponse & { roles?: CutRole[] };
}

function TextBlock({ title, text }: { title: string; text: string }) {
  if (text.trim() === "") return null;
  return (
    <Section title={title} action={<CopyButton text={text} />}>
      <p className="text-base text-text text-pretty whitespace-pre-line break-words">{text}</p>
    </Section>
  );
}

function Bullets({ result }: TailorResultProps) {
  return (
    <Section title="Tailored bullets">
      <div className="flex flex-col gap-3">
        {Object.entries(result.tailored_fields.role_bullets).map(([roleId, bullets]) => {
          const role = result.roles?.find((r) => String(r.id) === roleId);
          return (
            <div key={roleId} className="panel-inset p-4 break-words">
              {role && (
                <h3 className="text-sm font-semibold text-text mb-2">
                  {role.title} · {role.company}
                </h3>
              )}
              <ul className="flex flex-col gap-2">
                {bullets.map((bullet, i) => (
                  <li key={i} className="text-sm text-text flex gap-2.5 text-pretty">
                    <span className="text-text-ghost select-none" aria-hidden>
                      -
                    </span>
                    <span className="min-w-0">{bullet}</span>
                  </li>
                ))}
              </ul>
            </div>
          );
        })}
      </div>
    </Section>
  );
}

export default function TailorResult({ result }: TailorResultProps) {
  const fields = result.tailored_fields;

  return (
    <div className="flex flex-col gap-4">
      <ResultHeader result={result}>
        <Link
          href={`/tailor/${result.application.id}`}
          className="btn btn-primary self-center sm:self-start"
        >
          <PencilLine className="w-3.5 h-3.5" aria-hidden />
          Edit and preview
        </Link>
      </ResultHeader>
      <ClaimPanels issues={result.claim_issues ?? []} />
      <TextBlock title="Executive summary" text={fields.tailored_summary} />
      <SkillAlignment fields={fields} />
      <Bullets result={result} />
      <TextBlock title="Cover letter" text={fields.cover_letter_body} />
      <TextBlock title="Recruiter pitch" text={fields.recruiter_summary} />
    </div>
  );
}
