"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { AuthForm } from "@/components/auth-form";
import { api } from "@/lib/api";

function Verify() {
  const token = useSearchParams().get("token") ?? "";
  return (
    <AuthForm
      title="Confirm your email"
      description="Enter the password you chose when you signed up."
      fields={["password"]}
      submit="Confirm and log in"
      onSubmit={async ({ password }) => {
        await api("POST", "/auth/verify-email", { token, password });
        window.location.assign("/");
      }}
      renderError={(e) => e.fields.token && "This link is incomplete. Open it from the email again."}
    >
      <Link className="underline underline-offset-4" href="/forgot-password">
        Forgot your password?
      </Link>
      <Link className="underline underline-offset-4" href="/login">
        Log in to get a new link
      </Link>
    </AuthForm>
  );
}

export default function VerifyPage() {
  return (
    <Suspense>
      <Verify />
    </Suspense>
  );
}
