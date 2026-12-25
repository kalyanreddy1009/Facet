import { ArrowDown, ArrowUp, X } from "lucide-react";

const ICON_BUTTON = "btn btn-ghost btn-sm min-w-[var(--control-h-sm)]";

/** Move up, move down and remove for one list row. `data-focus` is how
 *  `useListFocus` finds a button again after the row has moved. */
export default function ItemControls({
  itemKey,
  name,
  first,
  last,
  onMove,
  onRemove,
}: {
  itemKey: string;
  /** What the row is, for the labels: "bullet 2 of Acme". */
  name: string;
  first: boolean;
  last: boolean;
  onMove: (step: -1 | 1) => void;
  onRemove: () => void;
}) {
  return (
    <div className="flex justify-end gap-1 shrink-0">
      <button
        type="button"
        className={ICON_BUTTON}
        data-focus={`${itemKey}-up`}
        aria-label={`Move ${name} up`}
        disabled={first}
        onClick={() => onMove(-1)}
      >
        <ArrowUp className="w-3.5 h-3.5" aria-hidden />
      </button>
      <button
        type="button"
        className={ICON_BUTTON}
        data-focus={`${itemKey}-down`}
        aria-label={`Move ${name} down`}
        disabled={last}
        onClick={() => onMove(1)}
      >
        <ArrowDown className="w-3.5 h-3.5" aria-hidden />
      </button>
      <button type="button" className={ICON_BUTTON} aria-label={`Remove ${name}`} onClick={onRemove}>
        <X className="w-3.5 h-3.5" aria-hidden />
      </button>
    </div>
  );
}
