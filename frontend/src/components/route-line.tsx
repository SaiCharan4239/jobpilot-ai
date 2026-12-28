import { Check } from "lucide-react";
import Link from "next/link";

export type Stop = { label: string; detail: string; done: boolean; href: string };

/** Setup progress drawn as a flight route: solid where flown, dashed where still ahead. */
export function RouteLine({ stops }: { stops: Stop[] }) {
  const next = stops.findIndex((s) => !s.done);
  return (
    <ol className="grid sm:grid-cols-4">
      {stops.map((stop, i) => (
        <li key={stop.label} className="relative pb-6 pl-10 last:pb-0 sm:pt-10 sm:pb-0 sm:pl-0">
          {i < stops.length - 1 && (
            <span
              aria-hidden
              className={`absolute top-3 left-3 h-full border-l-2 sm:h-0 sm:w-full sm:border-t-2 sm:border-l-0 ${
                stop.done ? "border-primary" : "border-dashed border-input"
              }`}
            />
          )}
          <span
            aria-hidden
            className={`absolute top-0 left-0 grid size-[1.625rem] place-items-center rounded-full border-2 ${
              stop.done
                ? "border-primary bg-primary text-primary-foreground"
                : i === next
                  ? "border-primary bg-background"
                  : "border-input bg-background"
            }`}
          >
            {stop.done && <Check className="size-4" strokeWidth={3} />}
          </span>
          <Link href={stop.href} className="font-bold underline-offset-4 hover:underline">
            {stop.label}
            <span className="sr-only">{stop.done ? ", done" : ", to do"}</span>
          </Link>
          <p className="mt-0.5 pr-4 text-sm text-muted-foreground">{stop.detail}</p>
        </li>
      ))}
    </ol>
  );
}
