"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import useSWR from "swr";
import { Badge, LoadError, Loading, PageHeader } from "@/components/ui/page";
import { UploadButton } from "@/components/upload";
import { errorMessage, fetcher, type Resume, type ResumeDetail } from "@/lib/api";
import { formatDate } from "@/lib/utils";

export default function ResumesPage() {
  const router = useRouter();
  const { data, error, mutate } = useSWR<Resume[]>("/resumes", fetcher, {
    refreshInterval: (list) => (list?.some((r) => r.latest.parse_status === "pending") ? 2000 : 0),
  });
  if (error && !data) return <LoadError message={errorMessage(error)} retry={() => void mutate()} />;
  if (!data) return <Loading />;
  const openNew = (resume: ResumeDetail) => {
    void mutate();
    router.push(`/resumes/${resume.id}`);
  };

  return (
    <>
      <PageHeader title="Resumes" description="Your original files are kept exactly as you uploaded them.">
        {data.length > 0 && <UploadButton path="/resumes" label="Upload resume" onDone={openNew} />}
      </PageHeader>
      {data.length === 0 ? (
        <div className="grid justify-items-start gap-4 rounded-lg bg-muted p-6 sm:p-8">
          <div>
            <h2 className="text-lg font-bold">Upload your first resume</h2>
            <p className="mt-1 max-w-prose text-muted-foreground">
              We read your experience, education and skills from it. You check the result before
              anything goes into your profile.
            </p>
          </div>
          <UploadButton path="/resumes" label="Upload resume" onDone={openNew} />
          <p className="text-sm text-muted-foreground">PDF or Word (.docx), up to 5 MB</p>
        </div>
      ) : (
        <ul className="divide-y border-y">
          {data.map((r) => (
            <li key={r.id}>
              <Link href={`/resumes/${r.id}`} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 py-4 hover:bg-muted sm:px-3">
                <div className="min-w-0">
                  <p className="truncate font-bold">{r.title}</p>
                  <p className="text-sm text-muted-foreground">
                    Version {r.latest.version_no}, {formatDate(r.latest.created_at)}
                  </p>
                </div>
                <div className="flex gap-2">
                  {r.latest.parse_status === "pending" && <Badge>Reading</Badge>}
                  {r.latest.parse_status === "failed" && <Badge tone="bad">Could not be read</Badge>}
                  {r.is_primary && <Badge tone="primary">Main resume</Badge>}
                </div>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
