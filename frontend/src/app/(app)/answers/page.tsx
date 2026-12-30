"use client";

import { Plus } from "lucide-react";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { toast } from "sonner";
import useSWR from "swr";
import { PickList } from "@/components/tag-input";
import { Button } from "@/components/ui/button";
import { Confirm, Dialog } from "@/components/ui/dialog";
import { Field, Input, Textarea } from "@/components/ui/fields";
import { LoadError, Loading, PageHeader, Section } from "@/components/ui/page";
import { api, errorMessage, fetcher, type AnswerBank, type SavedAnswer } from "@/lib/api";
import { COUNTRIES, countryName } from "@/lib/reference";
import { formatDate } from "@/lib/utils";

export default function AnswersPage() {
  const { data, error, mutate } = useSWR<AnswerBank>("/answers", fetcher);
  if (error && !data) return <LoadError message={errorMessage(error)} retry={() => void mutate()} />;
  if (!data) return <Loading />;
  const refresh = () => void mutate();

  return (
    <>
      <PageHeader title="Answers" description="What JobPilot answers on application forms without asking you again.">
        <AnswerForm
          refresh={refresh}
          trigger={
            <Button>
              <Plus /> Add an answer
            </Button>
          }
        />
      </PageHeader>

      {data.suggested.length > 0 && (
        <Section title="Often asked" description="Answer these now, and fewer applications have to wait for you.">
          <ul className="divide-y border-y">
            {data.suggested.map((question) => (
              <li key={question} className="flex items-center justify-between gap-4 py-2.5">
                <span>{question}</span>
                <AnswerForm
                  question={question}
                  refresh={refresh}
                  trigger={
                    <Button variant="outline" size="sm" aria-label={`Answer: ${question}`}>
                      Answer
                    </Button>
                  }
                />
              </li>
            ))}
          </ul>
        </Section>
      )}

      <Section title="Your answers" description="Answers that you keep on an application are added here.">
        {data.saved.length ? (
          <ul className="divide-y border-y">
            {data.saved.map((row) => (
              <li key={row.id} className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 py-3">
                <div className="min-w-0 flex-1 basis-60">
                  <p className="font-semibold break-words">{row.question}</p>
                  <p className="break-words whitespace-pre-wrap">{Array.isArray(row.value) ? row.value.join(", ") : row.value}</p>
                  <p className="text-sm text-muted-foreground">
                    {row.countries.length > 0 && `For ${row.countries.map(countryName).join(", ")}. `}
                    {row.last_used_at ? `Last sent ${formatDate(row.last_used_at)}` : "Not used yet"}
                  </p>
                </div>
                <div className="flex gap-1">
                  <AnswerForm
                    answer={row}
                    refresh={refresh}
                    trigger={
                      <Button variant="ghost" size="sm" aria-label={`Edit: ${row.question}`}>
                        Edit
                      </Button>
                    }
                  />
                  <Confirm
                    trigger={
                      <Button variant="ghost" size="sm" aria-label={`Delete: ${row.question}`}>
                        Delete
                      </Button>
                    }
                    title="Delete this answer?"
                    description="JobPilot asks you again when a form has this question. Applications that were sent stay as they are."
                    action="Delete"
                    onConfirm={async () => {
                      await api("DELETE", `/answers/${row.id}`);
                      refresh();
                    }}
                  />
                </div>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-muted-foreground">None yet.</p>
        )}
      </Section>

      <Section title="From your profile" description="Always as they are at the time of the application.">
        <dl className="divide-y border-y text-sm">
          {data.known.map((k) => (
            <div key={k.label} className="flex justify-between gap-4 py-2.5">
              <dt className="text-muted-foreground">{k.label}</dt>
              <dd className="min-w-0 text-right break-words">
                {k.value ?? (
                  <Link href={`/${k.page}`} className="font-semibold underline underline-offset-4" aria-label={`Add ${k.label}`}>
                    Add
                  </Link>
                )}
              </dd>
            </div>
          ))}
        </dl>
      </Section>
    </>
  );
}

function AnswerForm({ trigger, question = "", answer, refresh }: { trigger: ReactNode; question?: string; answer?: SavedAnswer; refresh: () => void }) {
  return (
    <Dialog trigger={trigger} title={answer ? "Edit answer" : "Add an answer"} description="It is sent as you write it.">
      {(close) => <AnswerFields question={question} answer={answer} refresh={refresh} close={close} />}
    </Dialog>
  );
}

function AnswerFields({ question, answer, refresh, close }: { question: string; answer?: SavedAnswer; refresh: () => void; close: () => void }) {
  const [q, setQ] = useState(answer?.question ?? question);
  const [value, setValue] = useState(answer ? (Array.isArray(answer.value) ? answer.value.join(", ") : answer.value) : "");
  const [countries, setCountries] = useState<string[]>(answer?.countries ?? []);
  const [busy, setBusy] = useState(false);
  async function save() {
    setBusy(true);
    try {
      const body = { question: q, value, countries };
      await (answer ? api("PUT", `/answers/${answer.id}`, body) : api("POST", "/answers", body));
      refresh();
      close();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }
  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      <Field label="Question">{(p) => <Input {...p} required minLength={3} maxLength={500} value={q} onChange={(e) => setQ(e.target.value)} />}</Field>
      <Field label="Answer">{(p) => <Textarea {...p} required maxLength={5000} value={value} onChange={(e) => setValue(e.target.value)} />}</Field>
      <Field label="Only for jobs in" hint="Needed for salary, visa and relocation, because the answer differs by country.">
        {(p) => <PickList {...p} values={countries} onChange={setCountries} options={COUNTRIES} placeholder="Any country" />}
      </Field>
      <Button type="submit" className="justify-self-end" disabled={busy}>
        {busy ? "Saving" : "Save"}
      </Button>
    </form>
  );
}
