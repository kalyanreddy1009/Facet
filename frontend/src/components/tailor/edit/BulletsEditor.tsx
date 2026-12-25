"use client";

import { Plus } from "lucide-react";
import Button from "@/components/ui/Button";
import {
  LIMITS,
  moveItem,
  newItem,
  removeItem,
  rowsFor,
  updateItem,
  type DraftItem,
} from "@/lib/cut";
import ItemControls from "./ItemControls";
import { useListFocus } from "./useListFocus";

export default function BulletsEditor({
  company,
  items,
  onChange,
}: {
  company: string;
  items: DraftItem[];
  onChange: (items: DraftItem[]) => void;
}) {
  const { ref, focusNext } = useListFocus<HTMLDivElement>();

  const add = () => {
    const item = newItem("");
    focusNext(`${item.key}-field`);
    onChange([...items, item]);
  };

  const remove = (key: string, index: number) => {
    const neighbour = items[index + 1] ?? items[index - 1];
    focusNext(neighbour ? `${neighbour.key}-field` : "add");
    onChange(removeItem(items, key));
  };

  const move = (key: string, step: -1 | 1) => {
    const [same, other] = step < 0 ? ["up", "down"] : ["down", "up"];
    focusNext(`${key}-${same}`, `${key}-${other}`);
    onChange(moveItem(items, key, step));
  };

  return (
    <div ref={ref} className="flex flex-col gap-3">
      {items.length === 0 && <p className="text-sm text-text-faint">No bullets for this role.</p>}
      <ol className="flex flex-col gap-3">
        {items.map((item, index) => {
          const name = `bullet ${index + 1} of ${company}`;
          return (
            <li key={item.key} className="flex flex-col sm:flex-row sm:items-start gap-1.5">
              <textarea
                className="field resize-y sm:flex-1 min-w-0"
                data-focus={`${item.key}-field`}
                aria-label={`Bullet ${index + 1} of ${company}`}
                rows={rowsFor(item.text, 2)}
                maxLength={LIMITS.bulletChars}
                value={item.text}
                onChange={(e) => onChange(updateItem(items, item.key, e.target.value))}
              />
              <ItemControls
                itemKey={item.key}
                name={name}
                first={index === 0}
                last={index === items.length - 1}
                onMove={(step) => move(item.key, step)}
                onRemove={() => remove(item.key, index)}
              />
            </li>
          );
        })}
      </ol>
      <Button
        icon={Plus}
        data-focus="add"
        className="btn-sm self-start"
        aria-label={`Add bullet to ${company}`}
        disabled={items.length >= LIMITS.bulletsPerRole}
        onClick={add}
      >
        Add bullet
      </Button>
    </div>
  );
}
