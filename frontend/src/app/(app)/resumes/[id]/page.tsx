"use client";

import { ArrowLeft, Download, Star, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { use, useEffect, useState } from "react";
import { toast } from "sonner";
import useSWR, { useSWRConfig } from "swr";
import { ApplyDialog } from "@/components/apply-dialog";
import {
  CertificationsEditor,
  EducationEditor,
  ExperienceEditor,
  LinesField,
  ProjectsEditor,
  SkillGroupsEditor,
} from "@/components/entry-editors";
import { SaveBar } from "@/components/save-bar";
import { TagInput } from "@/components/tag-input";
import { Button } from "@/components/ui/button";
import { Confirm } from "@/components/ui/dialog";
import { Field, FieldErrorContext, Input, Textarea } from "@/components/ui/fields";
import { Badge, LoadError, Loading, PageHeader, Section } from "@/components/ui/page";
import { UploadButton } from "@/components/upload";
import {
  api,
  ApiError,
  errorMessage,
  fetcher,
  type FieldErrors,
  type ResumeContent,
  type ResumeDetail,
  type ResumeVersion,
} from "@/lib/api";
import { formatDate, formatSize } from "@/lib/utils";

const CONTACT = [
  ["full_name", "Full name"],
  ["headline", "Headline"],
  ["email", "Email"],
  ["phone", "Phone"],
  ["location", "Location"],
] as const;

function Downloads({ base, version }: { base: string; version: ResumeVersion }) {
  const link = (format: string, label: string) => (
    <Button key={format} asChild variant="outline" size="sm">
      <a href={`/api${base}/versions/${version.version_no}/download?format=${format}`} download>
        <Download /> {label}
      </a>
    </Button>
  );
  return (
    <div className="flex flex-wrap gap-2">
      {version.source === "upload" && link("original", "Original file")}
      {version.content && link("pdf", "PDF with your changes")}
      {version.content && link("docx", "Word with your changes")}
    </div>
  );
}

function ContentEditor({
  resume,
  version,
  onSaved,
  onDirty,
}: {
  resume: ResumeDetail;
  version: ResumeVersion & { content: ResumeContent };
  onSaved: (resume: ResumeDetail) => void;
  onDirty: (dirty: boolean) => void;
}) {
  const [draft, setDraft] = useState<ResumeContent | null>(null);
  const [saving, setSaving] = useState(false);
  const [errors, setErrors] = useState<FieldErrors>({});
  const value = draft ?? version.content;
  const set = (change: Partial<ResumeContent>) => setDraft((d) => ({ ...(d ?? version.content), ...change }));
  const dirty = draft !== null;
  useEffect(() => {
    onDirty(dirty);
    return () => onDirty(false);
  }, [dirty, onDirty]);

  async function save() {
    setSaving(true);
    try {
      const next = await api<ResumeDetail>("PUT", `/resumes/${resume.id}/content`, {
        base_version: resume.latest.version_no,
        content: { ...value, links: value.links.filter((l) => l.trim()) },
      });
      toast.success(`Saved as version ${next.latest.version_no}`);
      setDraft(null);
      setErrors({});
      onSaved(next);
    } catch (e) {
      // Paths come back as `content.experience.0.company`.
      const fields = Object.fromEntries(
        Object.entries(e instanceof ApiError ? e.fields : {}).map(([k, v]) => [k.replace(/^content\./, ""), v]),
      );
      setErrors(fields);
      toast.error(errorMessage(e), { description: Object.values(fields)[0] });
    } finally {
      setSaving(false);
    }
  }

  return (
    <FieldErrorContext value={errors}>
      <Section title="Contact and summary">
        <div className="grid gap-4 sm:grid-cols-2">
          {CONTACT.map(([key, label]) => (
            <Field key={key} label={label} path={key}>
              {(p) => <Input {...p} maxLength={200} value={value[key] ?? ""} onChange={(e) => set({ [key]: e.target.value })} />}
            </Field>
          ))}
          <LinesField label="Links" path="links" items={value.links} onChange={(links) => set({ links })} />
          <Field label="Summary" path="summary" className="sm:col-span-2">
            {(p) => <Textarea {...p} maxLength={5000} value={value.summary ?? ""} onChange={(e) => set({ summary: e.target.value })} />}
          </Field>
        </div>
      </Section>
      <Section title="Experience">
        <ExperienceEditor items={value.experience} onChange={(experience) => set({ experience })} />
      </Section>
      <Section title="Skills and languages">
        <div className="grid gap-5">
          {value.skill_groups.length > 0 ? (
            <SkillGroupsEditor
              items={value.skill_groups}
              // The server lists the skills of all groups. Without groups there are none.
              onChange={(skill_groups) => set({ skill_groups, skills: [] })}
            />
          ) : (
            <Field label="Skills" path="skills" hint="Press Enter after each one">
              {(p) => <TagInput {...p} values={value.skills} onChange={(skills) => set({ skills })} />}
            </Field>
          )}
          <Field label="Languages you speak" path="languages" hint="Press Enter after each one">
            {(p) => <TagInput {...p} values={value.languages} onChange={(languages) => set({ languages })} />}
          </Field>
        </div>
      </Section>
      <Section title="Education">
        <EducationEditor items={value.education} onChange={(education) => set({ education })} />
      </Section>
      <Section title="Projects">
        <ProjectsEditor items={value.projects} onChange={(projects) => set({ projects })} />
      </Section>
      <Section title="Certifications">
        <CertificationsEditor items={value.certifications} onChange={(certifications) => set({ certifications })} />
      </Section>
      <Section title="Achievements">
        <LinesField label="Achievements" path="achievements" items={value.achievements} onChange={(achievements) => set({ achievements })} />
      </Section>
      {value.extra_sections.map((extra, i) => (
        <Section key={i} title={extra.title}>
          <LinesField
            label="Text"
            path={`extra_sections.${i}.items`}
            items={extra.items}
            onChange={(items) => set({ extra_sections: value.extra_sections.map((x, n) => (n === i ? { ...x, items } : x)) })}
          />
        </Section>
      ))}
      <SaveBar
        dirty={dirty}
        saving={saving}
        onSave={save}
        label="Save as new version"
        onDiscard={() => {
          setDraft(null);
          setErrors({});
        }}
      />
    </FieldErrorContext>
  );
}

export default function ResumePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const base = `/resumes/${id}`;
  const router = useRouter();
  const cache = useSWRConfig();
  const [picked, setPicked] = useState<number | null>(null);
  const [dirty, setDirty] = useState(false);
  const resume = useSWR<ResumeDetail>(base, fetcher);
  const number = picked ?? resume.data?.latest.version_no;
  const version = useSWR<ResumeVersion>(number ? `${base}/versions/${number}` : null, fetcher, {
    refreshInterval: (v) => (v?.parse_status === "pending" ? 1500 : 0),
  });

  // Reading a file can add a version with the edits made here, so look for it afterwards.
  const status = version.data?.parse_status;
  const listed = resume.data?.versions.find((x) => x.version_no === version.data?.version_no)?.parse_status;
  const refresh = resume.mutate;
  useEffect(() => {
    if (listed === "pending" && status && status !== "pending") void refresh();
  }, [listed, status, refresh]);

  const error = resume.error ?? version.error;
  if (error && !resume.data) {
    return error instanceof ApiError && [404, 422].includes(error.status) ? (
      <PageHeader title="Resume not found" description="It may have been deleted.">
        <Button asChild variant="outline">
          <Link href="/resumes">All resumes</Link>
        </Button>
      </PageHeader>
    ) : (
      <LoadError message={errorMessage(error)} retry={() => void resume.mutate()} />
    );
  }
  if (!resume.data) return <Loading />;
  const r = resume.data;
  const v = version.data;
  const isLatest = number === r.latest.version_no;

  function show(next: ResumeDetail) {
    setPicked(null);
    void resume.mutate(next, { revalidate: false });
    void cache.mutate("/resumes");
  }
  async function change(body: object, done: string) {
    try {
      show(await api<ResumeDetail>("PATCH", base, body));
      toast.success(done);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  }

  async function readAgain() {
    try {
      show(await api<ResumeDetail>("POST", `${base}/read-again`));
      toast.success("Reading the file again");
    } catch (e) {
      toast.error(errorMessage(e));
    }
  }

  return (
    <>
      <Link href="/resumes" className="mb-3 inline-flex min-h-11 items-center gap-1.5 text-sm font-semibold hover:underline sm:min-h-0">
        <ArrowLeft className="size-4" /> All resumes
      </Link>
      <PageHeader title={r.title}>
        {r.job_id && (
          <Button asChild variant="outline">
            <Link href={`/jobs/${r.job_id}`}>Open the job</Link>
          </Button>
        )}
        {!r.is_primary && !r.is_tailored && (
          <Button variant="outline" onClick={() => void change({ is_primary: true }, "This is now your main resume")}>
            <Star /> Make main resume
          </Button>
        )}
        {!r.is_tailored && (
          <UploadButton
            path={`${base}/file`}
            label="Upload new file"
            variant="outline"
            onDone={(next) => {
              show(next);
              toast.success("New file added. The earlier one is kept.");
            }}
          />
        )}
        <Confirm
          trigger={
            <Button variant="outline">
              <Trash2 /> Delete
            </Button>
          }
          title={`Delete “${r.title}”?`}
          description={`This deletes every version${r.is_tailored ? "" : ", including the original files"}. Jobs that use it need a new choice. It cannot be undone.`}
          action="Delete resume"
          onConfirm={async () => {
            await api("DELETE", base);
            void cache.mutate("/resumes");
            void cache.mutate("/profile");
            router.push("/resumes");
          }}
        />
      </PageHeader>

      {r.outdated && (
        <div role="note" className="mb-4 grid justify-items-start gap-3 rounded-lg border border-primary p-4 sm:p-5">
          <div>
            <h2 className="font-bold">Read this file again</h2>
            <p className="mt-1 max-w-prose text-sm">
              JobPilot reads resumes more exactly now, and makes documents that look like your file. What you typed here is kept.
            </p>
          </div>
          <Button disabled={dirty} onClick={() => void readAgain()}>
            Read again
          </Button>
        </div>
      )}
      <div className="grid gap-4 rounded-lg bg-muted p-4 sm:p-5">
        <div className="flex flex-wrap items-center gap-3">
          <label htmlFor="version" className="text-sm font-semibold">
            Version
          </label>
          <select
            id="version"
            className="h-11 max-w-full min-w-0 rounded-md border border-input bg-background px-2 text-sm sm:h-9"
            value={number}
            disabled={dirty}
            onChange={(e) => setPicked(Number(e.target.value))}
          >
            {r.versions.map((x) => (
              <option key={x.version_no} value={x.version_no}>
                {x.version_no}, {x.source === "upload" ? x.filename : x.source === "tailored" ? "tailored to the job" : "edited here"}, {formatDate(x.created_at, true)}
              </option>
            ))}
          </select>
          {r.is_primary && <Badge tone="primary">Main resume</Badge>}
          {v?.size_bytes && <span className="text-sm text-muted-foreground">{formatSize(v.size_bytes)}</span>}
        </div>
        {v && <Downloads base={base} version={v} />}
        {r.is_tailored && (
          <p className="text-sm">
            {r.based_on && (
              <>
                Made from{" "}
                <Link href={`/resumes/${r.based_on.resume_id}`} className="font-semibold underline underline-offset-4">
                  {r.based_on.title}
                </Link>
                , version {r.based_on.version_no}.{" "}
              </>
            )}
            If you edit it here, approve the new version on the page of the job.
          </p>
        )}
      </div>

      {version.error && !v ? (
        <div className="mt-6">
          <LoadError message={errorMessage(version.error)} retry={() => void version.mutate()} />
        </div>
      ) : !v ? (
        <div className="mt-6">
          <Loading />
        </div>
      ) : v.parse_status === "pending" ? (
        <div className="mt-6">
          <p role="status" className="mb-4 font-semibold">
            Reading your resume. This can take up to a minute.
          </p>
          <Loading />
        </div>
      ) : v.parse_status === "failed" ? (
        <div role="alert" className="mt-6 grid justify-items-start gap-3 rounded-lg border p-5">
          <h2 className="font-bold">This file could not be read</h2>
          <p>{v.parse_error}</p>
          <Button
            variant="outline"
            onClick={async () => {
              try {
                await api("POST", `${base}/versions/${v.version_no}/parse`);
                await version.mutate();
              } catch (e) {
                toast.error(errorMessage(e));
              }
            }}
          >
            Try again
          </Button>
        </div>
      ) : (
        v.content && (
          <>
            {v.warnings.length > 0 && (
              <details className="mt-6 rounded-lg border p-4" open={v.warnings.length <= 3}>
                <summary className="cursor-pointer font-semibold">
                  Check these points ({v.warnings.length})
                </summary>
                <ul className="mt-2 list-disc space-y-1 pl-5 text-sm">
                  {v.warnings.map((w, i) => (
                    <li key={i}>{w}</li>
                  ))}
                </ul>
              </details>
            )}
            <div className="mt-6 mb-2 flex flex-wrap items-center justify-between gap-3">
              <p className="max-w-prose text-muted-foreground">
                {r.is_tailored
                  ? "This is the resume you approved for one job. You can still edit it."
                  : isLatest
                  ? "This is what we read from your resume. Correct anything that is wrong, then copy it to your profile."
                  : "You are looking at an earlier version. Saving a change to it makes a new latest version."}
              </p>
              {!r.is_tailored && (
                <ApplyDialog path={`${base}/versions/${v.version_no}`} disabled={dirty} />
              )}
            </div>
            <ContentEditor
              key={`${id}-${v.version_no}`}
              resume={r}
              version={{ ...v, content: v.content }}
              onSaved={show}
              onDirty={setDirty}
            />
          </>
        )
      )}
    </>
  );
}
