"use client";

import { useState } from "react";
import { toast } from "sonner";
import { api, errorMessage, type ApplicationDetail, type Interview } from "@/lib/api";
import { forgetLists, INTERVIEWS, STAGES, STATUS, type Stage } from "@/lib/applications";
import { formatDate, formatDay, localDay, localTime } from "@/lib/utils";
import { Button } from "./ui/button";
import { Confirm, Dialog } from "./ui/dialog";
import { Field, Input, Select, Textarea } from "./ui/fields";
import { Section } from "./ui/page";

type Send = (method: "POST" | "PUT" | "PATCH" | "DELETE", path: string, body?: object) => Promise<boolean>;

/** What happens after sending: stage, interviews, follow-up, notes and the history. */
export function Tracking({ application: a, update }: { application: ApplicationDetail; update: (a: ApplicationDetail) => void }) {
  const send: Send = async (method, path, body) => {
    try {
      update(await api<ApplicationDetail>(method, path, body));
      void forgetLists();
      return true;
    } catch (error) {
      toast.error(errorMessage(error));
      return false;
    }
  };
  const url = `/applications/${a.id}`;
  const over = a.stage === "rejected" || a.stage === "withdrawn";
  return (
    <>
      {a.stage && (
        <Section title="Progress" description="Tell JobPilot when the company answers.">
          <StageForm key={a.stage + a.history.length} stage={a.stage} save={(body) => send("POST", `${url}/stage`, body)} />
        </Section>
      )}
      {a.stage && (
        <Section title="Interviews" description="You are reminded a day and an hour before. Times are those of this computer.">
          {a.interviews.length > 0 && (
            <ul className="mb-4 divide-y border-y">
              {a.interviews.map((i) => (
                <li key={i.id} className="flex flex-wrap items-start justify-between gap-3 py-3">
                  <div className="min-w-0 text-sm">
                    <p className="text-base font-semibold">
                      {INTERVIEWS[i.kind]}, {i.kind === "assessment" && "due "}
                      {formatDate(i.starts_at, true)}
                    </p>
                    {i.minutes && <p>{i.minutes} minutes</p>}
                    {i.place && <p className="break-words">{/^https?:\/\//.test(i.place) ? <a className="underline underline-offset-4" href={i.place} target="_blank" rel="noreferrer">{i.place}</a> : i.place}</p>}
                    {i.people && <p>With {i.people}</p>}
                    {i.notes && <p className="whitespace-pre-wrap text-muted-foreground">{i.notes}</p>}
                  </div>
                  <div className="flex gap-2">
                    <InterviewDialog interview={i} save={(body) => send("PUT", `/interviews/${i.id}`, body)} />
                    <Confirm
                      trigger={
                        <Button variant="ghost" size="sm">
                          Remove
                        </Button>
                      }
                      title="Remove this appointment?"
                      description="Its details are deleted, and you are not reminded of it."
                      action="Remove it"
                      onConfirm={async () => {
                        await send("DELETE", `/interviews/${i.id}`);
                      }}
                    />
                  </div>
                </li>
              ))}
            </ul>
          )}
          <InterviewDialog save={(body) => send("POST", `${url}/interviews`, body)} />
        </Section>
      )}
      {a.stage && !over && (
        <Section title="Follow-up" description="JobPilot reminds you on that day at 8 in the morning.">
          <FollowUp key={`${a.follow_up_on}`} application={a} send={send} />
        </Section>
      )}
      <Section title="Notes">
        <Notes key={`${a.notes}${a.confirmation?.reference}`} application={a} send={send} />
      </Section>
      <Section title="History">
        <ol className="grid gap-3 text-sm">
          {a.history.map((e) => (
            <li key={e.id}>
              <span className="font-semibold">{EVENTS[e.kind] ?? STAGES[e.kind as Stage]?.label ?? STATUS[e.kind as keyof typeof STATUS]?.label ?? e.kind}</span>
              <span className="text-muted-foreground">
                {" "}
                {e.happened_on && e.happened_on !== localDay(new Date(e.at)) ? `on ${formatDay(e.happened_on)}, entered ` : ""}
                {formatDate(e.at, true)}, by {e.by === "user" ? "you" : "JobPilot"}
              </span>
              {e.note && <span className="block whitespace-pre-wrap">{e.note}</span>}
            </li>
          ))}
        </ol>
      </Section>
    </>
  );
}

const EVENTS: Record<string, string> = {
  queued: "Application started",
  interview_added: "Appointment added",
  interview_moved: "Appointment moved",
  interview_removed: "Appointment removed",
  followed_up: "Followed up",
};

function StageForm({ stage, save }: { stage: Stage; save: (body: object) => Promise<boolean> }) {
  const [value, setValue] = useState(stage);
  const [day, setDay] = useState(localDay);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <form
      className="grid max-w-xl gap-4 sm:grid-cols-2"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        if (await save({ stage: value, happened_on: day || null, note: note.trim() || null })) toast.success("Progress saved");
        setBusy(false);
      }}
    >
      <Field label="Stage">
        {(p) => (
          <Select {...p} value={value} onChange={(e) => setValue(e.target.value as Stage)}>
            {Object.entries(STAGES).map(([key, s]) => (
              <option key={key} value={key}>
                {s.label}
              </option>
            ))}
          </Select>
        )}
      </Field>
      {(value !== stage || note) && (
        <Field label="Since">{(p) => <Input {...p} type="date" max={localDay()} value={day} onChange={(e) => setDay(e.target.value)} />}</Field>
      )}
      <Field label="Comment for the history" className="sm:col-span-2">
        {(p) => <Input {...p} value={note} maxLength={5000} onChange={(e) => setNote(e.target.value)} />}
      </Field>
      <Button type="submit" className="justify-self-start" disabled={busy || (value === stage && !note.trim())}>
        Save progress
      </Button>
    </form>
  );
}

function InterviewDialog({ interview: i, save }: { interview?: Interview; save: (body: object) => Promise<boolean> }) {
  return (
    <Dialog
      trigger={
        <Button variant="outline" size={i ? "sm" : "default"}>
          {i ? "Change" : "Add an interview or assessment"}
        </Button>
      }
      title={i ? "Change the appointment" : "Add an appointment"}
      description="Only you can see these details."
    >
      {(close) => <InterviewForm interview={i} save={save} close={close} />}
    </Dialog>
  );
}

function InterviewForm({ interview: i, save, close }: { interview?: Interview; save: (body: object) => Promise<boolean>; close: () => void }) {
  const start = i && new Date(i.starts_at);
  const [v, setV] = useState({
    kind: i?.kind ?? "video",
    day: start ? localDay(start) : "",
    time: start ? localTime(start) : "10:00",
    minutes: i?.minutes ? String(i.minutes) : "",
    place: i?.place ?? "",
    people: i?.people ?? "",
    notes: i?.notes ?? "",
  });
  const [busy, setBusy] = useState(false);
  const text = (key: "place" | "people", label: string) => (
    <Field label={label} className="sm:col-span-2">
      {(p) => <Input {...p} value={v[key]} maxLength={5000} onChange={(e) => setV({ ...v, [key]: e.target.value })} />}
    </Field>
  );
  return (
    <form
      className="grid gap-4 sm:grid-cols-2"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        const done = await save({
          kind: v.kind,
          starts_at: new Date(`${v.day}T${v.time}`).toISOString(),
          minutes: v.minutes ? Number(v.minutes) : null,
          place: v.place.trim() || null,
          people: v.people.trim() || null,
          notes: v.notes.trim() || null,
        });
        setBusy(false);
        if (done) close();
      }}
    >
      <Field label="Kind">
        {(p) => (
          <Select {...p} value={v.kind} onChange={(e) => setV({ ...v, kind: e.target.value as Interview["kind"] })}>
            {Object.entries(INTERVIEWS).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </Select>
        )}
      </Field>
      <Field label="Minutes">
        {(p) => <Input {...p} type="number" min={5} max={1440} value={v.minutes} onChange={(e) => setV({ ...v, minutes: e.target.value })} />}
      </Field>
      <Field label={v.kind === "assessment" ? "Due on" : "Date"}>
        {(p) => <Input {...p} type="date" required value={v.day} onChange={(e) => setV({ ...v, day: e.target.value })} />}
      </Field>
      <Field label="Time">{(p) => <Input {...p} type="time" required value={v.time} onChange={(e) => setV({ ...v, time: e.target.value })} />}</Field>
      {text("place", "Address, link or phone number")}
      {text("people", "Who you talk to")}
      <Field label="Your notes" className="sm:col-span-2">
        {(p) => <Textarea {...p} value={v.notes} maxLength={5000} onChange={(e) => setV({ ...v, notes: e.target.value })} />}
      </Field>
      <div className="flex flex-wrap justify-end gap-2 sm:col-span-2">
        <Button type="button" variant="outline" onClick={close}>
          Cancel
        </Button>
        <Button type="submit" disabled={busy}>
          Save appointment
        </Button>
      </div>
    </form>
  );
}

function FollowUp({ application: a, send }: { application: ApplicationDetail; send: Send }) {
  const [day, setDay] = useState(a.follow_up_on ?? "");
  const [note, setNote] = useState(a.follow_up_note ?? "");
  const url = `/applications/${a.id}`;
  const inDays = (n: number) => localDay(new Date(Date.now() + n * 86_400_000));
  return (
    <form
      className="grid max-w-xl gap-4 sm:grid-cols-2"
      onSubmit={async (e) => {
        e.preventDefault();
        if (await send("PATCH", url, { follow_up_on: day || null, follow_up_note: note.trim() || null })) toast.success("Follow-up saved");
      }}
    >
      <Field label="Remind me on">{(p) => <Input {...p} type="date" value={day} onChange={(e) => setDay(e.target.value)} />}</Field>
      <div className="flex items-end gap-2">
        <Button type="button" variant="outline" onClick={() => setDay(inDays(7))}>
          In a week
        </Button>
        <Button type="button" variant="outline" onClick={() => setDay(inDays(14))}>
          In two
        </Button>
      </div>
      <Field label="What to do" className="sm:col-span-2">
        {(p) => <Input {...p} value={note} maxLength={5000} placeholder="Ask how the application is going" onChange={(e) => setNote(e.target.value)} />}
      </Field>
      <div className="flex flex-wrap gap-2 sm:col-span-2">
        <Button type="submit" disabled={day === (a.follow_up_on ?? "") && note === (a.follow_up_note ?? "")}>
          Save follow-up
        </Button>
        {a.follow_up_on && (
          <Button type="button" variant="outline" onClick={() => send("POST", `${url}/followed-up`)}>
            Done, I followed up
          </Button>
        )}
      </div>
    </form>
  );
}

function Notes({ application: a, send }: { application: ApplicationDetail; send: Send }) {
  const [notes, setNotes] = useState(a.notes ?? "");
  const before = a.confirmation?.reference ?? "";
  const [reference, setReference] = useState(before);
  const own = a.stage && !(a.confirmed_by === "website" && before);
  return (
    <form
      className="grid max-w-xl gap-4"
      onSubmit={async (e) => {
        e.preventDefault();
        const body = { notes: notes.trim() || null, ...(own && reference !== before ? { reference: reference.trim() || null } : {}) };
        if (await send("PATCH", `/applications/${a.id}`, body)) toast.success("Notes saved");
      }}
    >
      {own && <Field label="Application reference">{(p) => <Input {...p} value={reference} maxLength={200} onChange={(e) => setReference(e.target.value)} />}</Field>}
      <Field label="Your notes">{(p) => <Textarea {...p} value={notes} maxLength={5000} onChange={(e) => setNotes(e.target.value)} />}</Field>
      <Button type="submit" variant="outline" className="justify-self-start" disabled={notes === (a.notes ?? "") && reference === before}>
        Save notes
      </Button>
    </form>
  );
}
