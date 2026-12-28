"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { toast } from "sonner";
import { AuthForm } from "@/components/auth-form";
import { api } from "@/lib/api";

function Reset() {
  const token = useSearchParams().get("token") ?? "";
  const router = useRouter();
  return (
    <AuthForm
      title="Choose a new password"
      description="This logs you out on every device."
      fields={["new-password"]}
      submit="Save password"
      onSubmit={async ({ password }) => {
        await api("POST", "/auth/reset-password", { token, password });
        toast.success("Password saved. Log in with it now.");
        router.push("/login");
      }}
      renderError={(e) => e.fields.token && "This link is incomplete. Open it from the email again."}
    >
      <Link className="underline underline-offset-4" href="/forgot-password">
        Get a new link
      </Link>
    </AuthForm>
  );
}

export default function ResetPasswordPage() {
  return (
    <Suspense>
      <Reset />
    </Suspense>
  );
}
