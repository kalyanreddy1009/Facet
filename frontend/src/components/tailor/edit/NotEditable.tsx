import Link from "next/link";
import { Scissors } from "lucide-react";
import EmptyState from "@/components/ui/EmptyState";
import type { Application } from "@/lib/api";
import { writeTailorHandoff } from "@/lib/handoff";

/** The application exists but has no saved facet to edit. */
export default function NotEditable({ application }: { application: Application }) {
  const hasFiles = Boolean(
    application.resume_path || application.docx_path || application.cover_letter_path
  );
  const job = `${application.role_title} at ${application.company}`;

  return (
    <EmptyState
      icon={Scissors}
      title={hasFiles ? "This one was cut before editing existed" : "Not cut yet"}
      body={
        hasFiles
          ? `Cutting ${job} again replaces its files with a version you can edit here.`
          : `Cut a facet for ${job} and you can edit it here.`
      }
      action={
        <Link
          href="/tailor"
          className="btn btn-primary"
          onClick={() => writeTailorHandoff(application)}
        >
          Cut a facet
        </Link>
      }
    />
  );
}
