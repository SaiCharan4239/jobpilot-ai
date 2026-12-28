"use client";

import { LoadError } from "@/components/ui/page";

export default function ErrorPage({ reset }: { error: Error; reset: () => void }) {
  return <LoadError message="This page could not be shown. Try again in a moment." retry={reset} />;
}
