import type { CompanyCreate, Job } from "./api";
import { EMPLOYMENT_TYPES, EXPERIENCE_LEVELS, WORK_MODES } from "./reference";

const nameIn = (options: Record<string, string>, key: string | null) => (key ? options[key] : undefined);

export function salaryText(job: Job): string | undefined {
  const { salary_min: min, salary_max: max, salary_currency: currency } = job;
  if (!currency || (!min && !max)) return undefined;
  const money = new Intl.NumberFormat(undefined, { style: "currency", currency, maximumFractionDigits: 0 });
  const range =
    min && max
      ? min === max
        ? money.format(Number(min))
        : `${money.format(Number(min))} to ${money.format(Number(max))}`
      : min
        ? `From ${money.format(Number(min))}`
        : `Up to ${money.format(Number(max))}`;
  return `${range} per ${job.salary_period}`;
}

/** Facts the posting states. What it leaves out is left out here too. */
export const jobFacts = (job: Job): string[] =>
  [
    nameIn(WORK_MODES, job.workplace),
    nameIn(EMPLOYMENT_TYPES, job.employment),
    nameIn(EXPERIENCE_LEVELS, job.level),
    salaryText(job),
  ].filter((fact) => fact !== undefined);

export function placeText(job: Job, limit = 3): string {
  if (!job.locations.length) return "Location not stated";
  const more = job.locations.length - limit;
  return job.locations.slice(0, limit).join("; ") + (more > 0 ? ` and ${more} more` : "");
}

const SHARED_HOSTS = /(greenhouse\.io|lever\.co|ashbyhq\.com|smartrecruiters\.com)$/;

function nameFromAddress(address: string): string {
  try {
    const url = new URL(address);
    if (SHARED_HOSTS.test(url.hostname)) {
      const token = url.searchParams.get("for") ?? decodeURIComponent(url.pathname.split("/")[1] ?? "");
      if (token) return token;
    }
    const parts = url.hostname.split(".").filter((p) => !["www", "careers", "jobs", "career"].includes(p));
    return parts[0] ?? url.hostname;
  } catch {
    return address;
  }
}

/** One company per line: a name, a careers page, or both. Also reads simple CSV files. */
export function parseCompanies(text: string): CompanyCreate[] {
  const out = new Map<string, CompanyCreate>();
  for (const line of text.split(/\r?\n/)) {
    const cells = (line.match(/"(?:[^"]|"")*"|[^,;\t]+/g) ?? [])
      .map((cell) => cell.trim().replace(/^"|"$/g, "").replaceAll('""', '"').trim())
      .filter(Boolean);
    const isAddress = (cell: string) => /^(https?:\/\/|www\.)\S+$/i.test(cell);
    const raw = cells.find(isAddress);
    const address = raw && (/^www\./i.test(raw) ? `https://${raw}` : raw);
    // A comma can be part of a name, such as "Acme, Inc."
    const name = cells.filter((cell) => !isAddress(cell)).join(", ") || (address && nameFromAddress(address));
    if (!name || /^(company|name|company name)(, .*(url|website|page))?$/i.test(name)) continue;
    if (!out.has(name.toLowerCase())) out.set(name.toLowerCase(), { name, careers_url: address ?? null });
  }
  return [...out.values()];
}
