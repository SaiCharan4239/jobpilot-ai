import Link from "next/link";
import { Button } from "@/components/ui/button";

export default function NotFound() {
  return (
    <main className="mx-auto grid min-h-dvh max-w-md place-content-center gap-4 p-6">
      <h1 className="text-2xl font-bold">Page not found</h1>
      <p className="text-muted-foreground">The address may be wrong, or the item was deleted.</p>
      <Button asChild className="justify-self-start">
        <Link href="/">Go to the dashboard</Link>
      </Button>
    </main>
  );
}
