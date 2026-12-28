"use client";

import { X } from "lucide-react";
import { useState } from "react";
import { cn } from "@/lib/utils";
import { Input } from "./ui/fields";

function Chips({
  values,
  label = (v) => v,
  onRemove,
}: {
  values: string[];
  label?: (value: string) => string;
  onRemove: (value: string) => void;
}) {
  if (!values.length) return null;
  return (
    <ul className="flex flex-wrap gap-1.5">
      {values.map((value) => (
        <li
          key={value}
          className="flex max-w-full items-center gap-0.5 rounded bg-muted py-0.5 pr-0.5 pl-2.5 text-sm"
        >
          <span className="truncate">{label(value)}</span>
          <button
            type="button"
            onClick={() => onRemove(value)}
            aria-label={`Remove ${label(value)}`}
            className="grid size-8 place-items-center rounded hover:bg-border sm:size-6"
          >
            <X className="size-3.5" />
          </button>
        </li>
      ))}
    </ul>
  );
}

type Shared = { id?: string; values: string[]; onChange: (values: string[]) => void };

/** Free-text list. Enter or a comma adds an entry; pasted lists are split. */
export function TagInput({
  values,
  onChange,
  placeholder,
  className,
  ...props
}: Shared & { placeholder?: string; className?: string }) {
  const [draft, setDraft] = useState("");
  function add(text: string) {
    const known = new Set(values.map((v) => v.toLowerCase()));
    const added = text
      .split(/,(?![^()\n]*\))|\n/) // not at commas inside brackets
      .map((t) => t.trim())
      .filter((t) => t && !known.has(t.toLowerCase()) && known.add(t.toLowerCase()));
    if (added.length) onChange([...values, ...added]);
    setDraft("");
  }
  return (
    <div className={cn("grid gap-2", className)}>
      <Input
        {...props}
        value={draft}
        maxLength={2000}
        placeholder={placeholder}
        onChange={(e) => (e.target.value.includes(",") ? add(e.target.value) : setDraft(e.target.value))}
        onBlur={() => add(draft)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.nativeEvent.isComposing) {
            e.preventDefault();
            add(draft);
          }
        }}
      />
      <Chips values={values} onRemove={(v) => onChange(values.filter((x) => x !== v))} />
    </div>
  );
}

/** Pick several entries from a fixed list by typing part of the name. */
export function PickList({
  values,
  onChange,
  options,
  placeholder,
  ...props
}: Shared & { options: { code: string; name: string }[]; placeholder?: string }) {
  const [draft, setDraft] = useState("");
  const listId = `${props.id}-options`;
  const nameOf = (code: string) => options.find((o) => o.code === code)?.name ?? code;
  function choose(text: string) {
    const wanted = text.trim().toLowerCase();
    const hit = options.find((o) => o.name.toLowerCase() === wanted || o.code.toLowerCase() === wanted);
    if (hit) {
      if (!values.includes(hit.code)) onChange([...values, hit.code]);
      setDraft("");
      return true;
    }
    return false;
  }
  return (
    <div className="grid gap-2">
      <Input
        {...props}
        list={listId}
        value={draft}
        placeholder={placeholder}
        onChange={(e) => {
          // Choosing a suggestion fills in the full name; typing two letters must not match a code.
          const exact = options.some((o) => o.name.toLowerCase() === e.target.value.toLowerCase());
          if (!exact || !choose(e.target.value)) setDraft(e.target.value);
        }}
        onBlur={() => choose(draft)}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            choose(draft);
          }
        }}
      />
      <datalist id={listId}>
        {options
          .filter((o) => !values.includes(o.code))
          .map((o) => (
            <option key={o.code} value={o.name} />
          ))}
      </datalist>
      <Chips values={values} label={nameOf} onRemove={(v) => onChange(values.filter((x) => x !== v))} />
    </div>
  );
}
