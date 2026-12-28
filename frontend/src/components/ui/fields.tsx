"use client";

import { createContext, useContext, useId, type ComponentProps, type ReactNode } from "react";
import type { FieldErrors } from "@/lib/api";
import { cn } from "@/lib/utils";

const control =
  "w-full rounded-md border border-input bg-background px-3 text-base sm:text-sm placeholder:text-muted-foreground aria-invalid:border-destructive disabled:opacity-60";

export function Input({ className, ...props }: ComponentProps<"input">) {
  return <input className={cn(control, "h-11 sm:h-10", className)} {...props} />;
}

export function Textarea({ className, ...props }: ComponentProps<"textarea">) {
  return <textarea className={cn(control, "min-h-24 py-2 leading-relaxed", className)} {...props} />;
}

export function Select({ className, ...props }: ComponentProps<"select">) {
  return <select className={cn(control, "h-11 sm:h-10", className)} {...props} />;
}

export function Check({ label, ...props }: ComponentProps<"input"> & { label: ReactNode }) {
  return (
    <label className="flex min-h-11 items-center gap-2.5 text-sm sm:min-h-8">
      <input type="checkbox" className="size-[1.125rem] shrink-0 accent-primary" {...props} />
      {label}
    </label>
  );
}

/** Server-side errors by field path, such as `experience.0.company`. */
export const FieldErrorContext = createContext<FieldErrors>({});

export function Field({
  label,
  hint,
  path,
  className,
  children,
}: {
  label: string;
  hint?: string;
  path?: string;
  className?: string;
  children: (props: {
    id: string;
    "aria-invalid"?: true;
    "aria-describedby"?: string;
  }) => ReactNode;
}) {
  const id = useId();
  const errors = useContext(FieldErrorContext);
  const error =
    path === undefined
      ? undefined
      : (errors[path] ??
        Object.entries(errors).find(([key]) => key.startsWith(`${path}.`))?.[1]);
  const describedBy = error ? `${id}-error` : hint ? `${id}-hint` : undefined;
  return (
    <div className={cn("grid content-start gap-1.5", className)}>
      <label htmlFor={id} className="text-sm font-semibold">
        {label}
      </label>
      {children({
        id,
        ...(error ? { "aria-invalid": true as const } : {}),
        ...(describedBy ? { "aria-describedby": describedBy } : {}),
      })}
      {error ? (
        <p id={`${id}-error`} className="text-sm text-destructive">
          {error}
        </p>
      ) : (
        hint && (
          <p id={`${id}-hint`} className="text-sm text-muted-foreground">
            {hint}
          </p>
        )
      )}
    </div>
  );
}
