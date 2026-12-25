import type { TailoredFields } from "@/lib/api";
import Section from "./Section";

export default function SkillAlignment({ fields }: { fields: TailoredFields }) {
  return (
    <Section title="Skill alignment">
      <div className="flex flex-wrap gap-1.5">
        {fields.matching_skills.map((skill) => (
          <span key={`m-${skill}`} className="badge">
            {skill}
          </span>
        ))}
        {/* Inferred claims are the one thing here you have to review, so they
            carry the warn tone. Everything else stays neutral. */}
        {fields.inferred_skills.map((skill) => (
          <span key={`i-${skill}`} className="badge badge-warn">
            {skill} · inferred
          </span>
        ))}
      </div>
      {fields.missing_and_absent.length > 0 && (
        <>
          <p className="text-sm text-text-faint mt-4 text-pretty">
            Asked for by the posting, left out because your Stone doesn&apos;t support it:
          </p>
          <p className="text-sm text-text-dim mt-1">{fields.missing_and_absent.join(" · ")}</p>
        </>
      )}
    </Section>
  );
}
