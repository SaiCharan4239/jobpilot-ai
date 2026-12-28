"use client";

import Link from "next/link";
import { useState } from "react";
import { AuthForm } from "@/components/auth-form";
import { api } from "@/lib/api";

export default function ForgotPasswordPage() {
  const [sent, setSent] = useState(false);
  if (sent) {
    return (
      <>
        <h1 className="text-3xl font-extrabold">Check your email</h1>
        <p className="mt-2 text-muted-foreground">
          If the address has an account, a reset link is on its way.
        </p>
      </>
    );
  }
  return (
    <AuthForm
      title="Reset your password"
      description="We will email you a link to choose a new one."
      fields={["email"]}
      submit="Send link"
      onSubmit={async ({ email }) => {
        await api("POST", "/auth/forgot-password", { email });
        setSent(true);
      }}
    >
      <Link className="underline underline-offset-4" href="/login">
        Back to log in
      </Link>
    </AuthForm>
  );
}
