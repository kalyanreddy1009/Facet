import Panel from "@/components/ui/Panel";

/** A titled panel, shared by the read-only result and the editor. */
export default function Section({
  title,
  titleId,
  action,
  children,
}: {
  title: string;
  /** Lets a field inside be labelled by the section's own heading. */
  titleId?: string;
  action?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <Panel className="p-5 min-w-0">
      {/* Reserves the height of the optional `.btn-sm` action so a section
          with one and a section without still line up. */}
      <div className="flex items-center justify-between gap-3 mb-3 min-h-[var(--control-h-sm)]">
        <h2 id={titleId} className="label min-w-0 break-words">
          {title}
        </h2>
        {action}
      </div>
      {children}
    </Panel>
  );
}
