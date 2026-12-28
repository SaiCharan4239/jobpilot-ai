"use client";

import Link from "next/link";
import { useState } from "react";
import { AuthForm } from "@/components/auth-form";
import { api } from "@/lib/api";

function Resend({ email }: { email: string }) {
  const [sent, setSent] = useState(false);
  if (sent) return <p>If the address needs confirming, a new link is on its way.</p>;
  return (
    <p>
      Confirm your email address before logging in.{" "}
      <button
        type="button"
        className="font-semibold underline"
        onClick={() => void api("POST", "/auth/resend-verification", { email }).then(() => setSent(true), () => {})}
      >
        Send a new link
      </button>
    </p>
  );
}

export default function LoginPage() {
  return (
    <AuthForm
      title="Log in"
      fields={["email", "password"]}
      submit="Log in"
      onSubmit={async (values) => {
        await api("POST", "/auth/login", values);
        window.location.assign("/"); // full load, so nothing cached from another account remains
      }}
      renderError={(e, email) => e.code === "email_not_verified" && <Resend email={email} />}
    >
      <Link className="underline underline-offset-4" href="/forgot-password">
        Forgot your password?
      </Link>
      <p>
        New here?{" "}
        <Link className="font-semibold underline underline-offset-4" href="/register">
          Create an account
        </Link>
      </p>
    </AuthForm>
  );
}
