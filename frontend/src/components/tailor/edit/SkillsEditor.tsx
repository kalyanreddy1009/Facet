"use client";

import { useState } from "react";
import { Plus } from "lucide-react";
import Button from "@/components/ui/Button";
import { LIMITS, moveItem, newItem, removeItem, type DraftItem } from "@/lib/cut";
import ItemControls from "./ItemControls";
import { useListFocus } from "./useListFocus";

export default function SkillsEditor({
  items,
  onChange,
}: {
  items: DraftItem[];
  onChange: (items: DraftItem[]) => void;
}) {
  const [entry, setEntry] = useState("");
  const { ref, focusNext } = useListFocus<HTMLDivElement>();
  const full = items.length >= LIMITS.skills;
  const text = entry.trim();
  const repeat = items.some((item) => item.text.trim() === text);
  const canAdd = text !== "" && !repeat && !full;

  const add = () => {
    if (!canAdd) return;
    focusNext("add");
    onChange([...items, newItem(text)]);
    setEntry("");
  };

  const remove = (key: string, index: number) => {
    const neighbour = items[index + 1] ?? items[index - 1];
    focusNext(...(neighbour ? [`${neighbour.key}-down`, `${neighbour.key}-up`] : []), "add");
    onChange(removeItem(items, key));
  };

  const move = (key: string, step: -1 | 1) => {
    const [same, other] = step < 0 ? ["up", "down"] : ["down", "up"];
    focusNext(`${key}-${same}`, `${key}-${other}`);
    onChange(moveItem(items, key, step));
  };

  return (
    <div ref={ref} className="flex flex-col gap-3">
      <ol className="flex flex-col gap-1.5">
        {items.map((item, index) => (
          <li key={item.key} className="panel-inset pl-3 pr-1 py-1 flex items-center gap-2">
            <span className="text-sm text-text flex-1 min-w-0 break-words">{item.text}</span>
            <ItemControls
              itemKey={item.key}
              name={item.text}
              first={index === 0}
              last={index === items.length - 1}
              onMove={(step) => move(item.key, step)}
              onRemove={() => remove(item.key, index)}
            />
          </li>
        ))}
      </ol>
      <div className="flex items-end gap-2">
        <label className="flex flex-col gap-1.5 flex-1 min-w-0">
          <span className="label">Add a skill</span>
          <input
            className="field"
            data-focus="add"
            value={entry}
            maxLength={LIMITS.skillChars}
            onChange={(e) => setEntry(e.target.value)}
            onKeyDown={(e) => {
              // Enter that confirms an input-method candidate is not a submit.
              if (e.key !== "Enter" || e.nativeEvent.isComposing) return;
              e.preventDefault();
              add();
            }}
          />
        </label>
        <Button icon={Plus} disabled={!canAdd} onClick={add}>
          Add
        </Button>
      </div>
      {text !== "" && repeat && <p className="text-xs text-text-faint">That skill is already listed.</p>}
    </div>
  );
}
