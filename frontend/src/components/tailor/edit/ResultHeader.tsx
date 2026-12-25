import { AlertTriangle, FileDown, FileText, Mail } from "lucide-react";
import Panel from "@/components/ui/Panel";
import ScoreRing from "../ScoreRing";
import { API_BASE, type TailorResponse } from "@/lib/api";

function downloadsFor({ application }: TailorResponse) {
  const base = `/api/applications/${application.id}`;
  return [
    { path: application.resume_path, href: `${base}/resume-file`, label: "Resume PDF", icon: FileDown },
    { path: application.docx_path, href: `${base}/docx-file`, label: "Resume DOCX", icon: FileText },
    { path: application.cover_letter_path, href: `${base}/cover-letter-file`, label: "Cover letter", icon: Mail },
  ].filter((file) => file.path !== null);
}

/** Weak-match warning, score, title and downloads of a saved facet. */
export default function ResultHeader({
  result,
  note,
  children,
}: {
  result: TailorResponse;
  /** Says something about the downloads, such as that they are behind. */
  note?: string;
  children?: React.ReactNode;
}) {
  const { tailored_fields: fields, application, weak_match } = result;

  return (
    <>
      {weak_match && (
        <div className="panel p-4 flex items-start gap-2.5">
          <AlertTriangle className="w-4 h-4 text-warn shrink-0 mt-px" aria-hidden />
          <div>
            <p className="text-sm font-medium text-text">Weak match</p>
            <p className="text-sm text-text-dim mt-0.5 text-pretty">
              This description overlaps little with your Stone. Read the bullets closely before you
              send anything.
            </p>
          </div>
        </div>
      )}

      <Panel className="p-5 flex flex-col sm:flex-row items-center gap-6">
        {fields.match_score !== null && <ScoreRing score={fields.match_score} />}
        <div className="flex-1 min-w-0 flex flex-col gap-3 text-center sm:text-left">
          <div>
            <p className="text-base font-semibold text-text break-words">
              {application.role_title} · {application.company}
            </p>
            <p className="text-sm text-text-faint mt-0.5">
              Same layout every time - only the emphasis changed.
            </p>
          </div>
          <div className="flex flex-wrap justify-center sm:justify-start gap-2">
            {downloadsFor(result).map((file) => (
              <a key={file.href} href={`${API_BASE}${file.href}`} className="btn btn-default" download>
                <file.icon className="w-3.5 h-3.5" aria-hidden />
                {file.label}
              </a>
            ))}
          </div>
          {note && <p className="text-sm text-text-dim">{note}</p>}
          {!application.resume_path && (
            <p className="text-sm text-text-dim">
              PDF export isn&apos;t available on this server. Your Word file is ready, and you can
              save it as a PDF from Word.
            </p>
          )}
          {children}
        </div>
      </Panel>
    </>
  );
}
