"use client";

import Link from "next/link";
import { useState } from "react";
import { AuthForm } from "@/components/auth-form";
import { api } from "@/lib/api";

export default function RegisterPage() {
  const [sentTo, setSentTo] = useState<string | null>(null);
  if (sentTo) {
    return (
      <>
        <h1 className="text-3xl font-extrabold">Check your email</h1>
        <p className="mt-2 text-muted-foreground">
          We sent a message to <strong className="text-foreground">{sentTo}</strong>. Open the link in
          it to confirm your address.
        </p>
        <p className="mt-6 text-sm">
          Wrong address?{" "}
          <button type="button" className="font-semibold underline" onClick={() => setSentTo(null)}>
            Go back
          </button>
        </p>
      </>
    );
  }
  return (
    <AuthForm
      title="Create your account"
      fields={["email", "new-password"]}
      submit="Create account"
      onSubmit={async (values) => {
        await api("POST", "/auth/register", values);
        setSentTo(values.email);
      }}
    >
      <p>
        Already have an account?{" "}
        <Link className="font-semibold underline underline-offset-4" href="/login">
          Log in
        </Link>
      </p>
    </AuthForm>
  );
}
