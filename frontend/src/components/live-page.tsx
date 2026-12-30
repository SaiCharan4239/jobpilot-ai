"use client";

import { ChevronDown, ChevronUp } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, type LiveEvent } from "@/lib/api";
import { Button } from "./ui/button";
import { Field, Input } from "./ui/fields";

/** The page that waits for a person, as the agent has it open. Clicks and text go to that page. */
export function LivePage({ id, company, wantsCode, refresh }: { id: string; company: string; wantsCode: boolean; refresh: () => void }) {
  const [picture, setPicture] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [code, setCode] = useState("");
  const [entered, setEntered] = useState(false);
  const [problem, setProblem] = useState("");
  const latest = useRef(refresh);
  useEffect(() => {
    latest.current = refresh;
  });

  useEffect(() => {
    let stopped = false;
    let shown = "";
    let timer: number;
    async function look() {
      try {
        const response = await fetch(`/api/applications/${id}/live`);
        if (stopped) return;
        if (response.status === 200) {
          const url = URL.createObjectURL(await response.blob());
          if (shown) URL.revokeObjectURL(shown);
          shown = url;
          setPicture(url);
        } else if (!response.ok) latest.current();
      } catch {
        // Offline for a moment: the next look tells.
      }
      if (!stopped) timer = window.setTimeout(look, 700);
    }
    void look();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      if (shown) URL.revokeObjectURL(shown);
    };
  }, [id]);

  const send = useCallback(
    async (...events: LiveEvent[]) => {
      try {
        await api("POST", `/applications/${id}/live`, { events });
        setProblem("");
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) latest.current();
        else setProblem("That did not reach the page. Try again.");
      }
    },
    [id],
  );

  return (
    <>
    {wantsCode && (
      <form
        className="mb-6 grid max-w-md gap-3 rounded-lg border p-5"
        onSubmit={(e) => {
          e.preventDefault();
          void send({ kind: "code", text: code });
          setCode("");
          setEntered(true);
        }}
      >
        <Field label={`Code from ${company}`} hint="Look for it in your email. JobPilot does not read your mailbox.">
          {(p) => <Input {...p} required maxLength={40} autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} />}
        </Field>
        <Button type="submit" className="justify-self-start">
          Enter code and send
        </Button>
        {entered && <p role="status" className="text-sm">Entered. The website is looking at it.</p>}
      </form>
    )}
    <section aria-label="Page of the company" className="mb-10 rounded-lg border bg-card p-4">
      {picture ? (
        // The picture changes every second and never leaves this page.
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={picture}
          alt="The page that the agent has open. Click in it to use it."
          className="w-full cursor-pointer rounded border"
          onClick={(e) => {
            const box = e.currentTarget.getBoundingClientRect();
            void send({ kind: "click", x: (e.clientX - box.left) / box.width, y: (e.clientY - box.top) / box.height });
          }}
        />
      ) : (
        <div role="status" className="grid aspect-[11/9] place-items-center rounded bg-muted text-muted-foreground">
          Opening the page
        </div>
      )}
      <form
        className="mt-3 flex flex-wrap gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (text) void send({ kind: "text", text });
          else void send({ kind: "key", key: "Enter" });
          setText("");
        }}
      >
        <Input aria-label="Text for the page" className="min-w-40 flex-1" value={text} maxLength={500} autoComplete="off" onChange={(e) => setText(e.target.value)} placeholder="Click a field above, then type here" />
        <Button type="submit" variant="outline">
          {text ? "Type it" : "Press Enter"}
        </Button>
        <Button variant="outline" onClick={() => send({ kind: "key", key: "Backspace" })}>
          Delete
        </Button>
        <Button variant="outline" size="icon" aria-label="Scroll up" onClick={() => send({ kind: "scroll", x: 0.5, y: 0.5, delta: -400 })}>
          <ChevronUp />
        </Button>
        <Button variant="outline" size="icon" aria-label="Scroll down" onClick={() => send({ kind: "scroll", x: 0.5, y: 0.5, delta: 400 })}>
          <ChevronDown />
        </Button>
      </form>
      {problem && (
        <p role="alert" className="mt-2 text-sm text-destructive">
          {problem}
        </p>
      )}
    </section>
    </>
  );
}
