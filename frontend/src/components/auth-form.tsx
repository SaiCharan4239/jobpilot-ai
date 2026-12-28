"use client";

import { useState, type ReactNode } from "react";
import { ApiError, errorMessage, type FieldErrors } from "@/lib/api";
import { Button } from "./ui/button";
import { Field, FieldErrorContext, Input } from "./ui/fields";

export function AuthForm({
  title,
  description,
  fields,
  submit,
  onSubmit,
  renderError,
  children,
}: {
  title: string;
  description?: string;
  fields: ("email" | "password" | "new-password")[];
  submit: string;
  onSubmit: (values: { email: string; password: string }) => Promise<void>;
  renderError?: (error: ApiError, email: string) => ReactNode;
  children?: ReactNode;
}) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const errors: FieldErrors = error instanceof ApiError ? error.fields : {};
  const isNew = fields.includes("new-password");

  return (
    <FieldErrorContext value={errors}>
      <h1 className="text-3xl font-extrabold">{title}</h1>
      {description && <p className="mt-2 text-muted-foreground">{description}</p>}
      <form
        className="mt-6 grid gap-4"
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          setError(null);
          try {
            await onSubmit({ email, password });
          } catch (caught) {
            setError(caught);
            setBusy(false);
          }
        }}
      >
        {fields.includes("email") && (
          <Field label="Email" path="email">
            {(p) => (
              <Input {...p} type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />
            )}
          </Field>
        )}
        {(isNew || fields.includes("password")) && (
          <Field label={isNew ? "New password" : "Password"} path="password" hint={isNew ? "At least 10 characters" : undefined}>
            {(p) => (
              <Input
                {...p}
                type="password"
                required
                minLength={isNew ? 10 : undefined}
                maxLength={128}
                autoComplete={isNew ? "new-password" : "current-password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            )}
          </Field>
        )}
        {error != null && (
          <div role="alert" className="rounded-md bg-destructive/10 px-3 py-2.5 text-sm">
            {(error instanceof ApiError && renderError?.(error, email)) || errorMessage(error)}
          </div>
        )}
        <Button type="submit" disabled={busy}>
          {submit}
        </Button>
      </form>
      {children && <div className="mt-6 grid gap-2 text-sm">{children}</div>}
    </FieldErrorContext>
  );
}
