import type { components } from "./schema";

// Fields with defaults are optional in requests, but responses always contain every field.
type Full<T> = T extends (infer U)[]
  ? Full<U>[]
  : T extends object
    ? { [K in keyof T]-?: Full<T[K]> }
    : T;
type Schemas = { [K in keyof components["schemas"]]: Full<components["schemas"][K]> };
export type User = Schemas["UserOut"];
export type SessionInfo = Schemas["SessionOut"];
export type ProfileState = Schemas["ProfileOut"];
export type ProfileDocument = Schemas["ProfileDocument"];
export type Preferences = Schemas["Preferences-Output"];
export type ProfileVersion = Schemas["ProfileVersionOut"];
export type Resume = Schemas["ResumeOut"];
export type ResumeDetail = Schemas["ResumeDetail"];
export type ResumeVersion = Schemas["ResumeVersionDetail"];
export type ResumeContent = Schemas["ResumeContent"];
export type Experience = Schemas["Experience"];
export type Education = Schemas["Education"];
export type Project = Schemas["Project"];
export type Certification = Schemas["Certification"];
export type SkillGroup = Schemas["SkillGroup"];
export type ProfileComparison = Schemas["ProfileComparison"];
export type ProfileChange = Schemas["ProfileChange"];

export type Company = Schemas["CompanyOut"];
export type CompanyCreate = components["schemas"]["CompanyCreate"];
export type Job = Schemas["JobOut"];
export type JobPage = Schemas["JobPage"];
export type JobDetail = Schemas["JobDetail"];
export type JobSummary = Schemas["JobSummary"];
export type Match = Schemas["MatchOut"];
export type Review = Schemas["ReviewOut"];
export type Evidence = Schemas["EvidenceOut"];
export type VisaOverview = Schemas["VisaOverview"];
export type Sponsorship = NonNullable<Job["sponsorship"]>;
export type Eligibility = NonNullable<Job["eligibility"]>;
export type JobResume = Schemas["JobResumeOut"];
export type ResumeChange = Schemas["Change"];
export type ShortlistItem = Schemas["ShortlistOut"];
export type DiscoveryRun = Schemas["RunOut"];

export type Automation = Schemas["AutomationOut"];
export type Schedule = Schemas["ScheduleOut"];
export type ScheduleInput = Schemas["ScheduleIn"];
export type NotificationItem = Schemas["NotificationOut"];
export type NotificationPage = Schemas["NotificationPage"];
export type EmailOverview = Schemas["EmailOverview"];
export type EmailSettings = Schemas["EmailSettings"];
export type Delivery = Schemas["DeliveryOut"];

export type Application = Schemas["ApplicationSummary"];
export type ApplicationDetail = Schemas["ApplicationOut"];
export type TrackerPage = Schemas["TrackerPage"];
export type TrackerRow = Schemas["TrackerRow"];
export type UpcomingItem = Schemas["UpcomingItem"];
export type Interview = Schemas["InterviewOut"];
export type ApplicationQuestion = Schemas["QuestionOut"];
export type ApplySettings = Schemas["ApplySettingsOut"];
export type AutomaticState = Schemas["AutomaticOut"];
export type ApplySetup = Schemas["ApplySetupOut"];
export type AnswerBank = Schemas["AnswerBank"];
export type SavedAnswer = Schemas["SavedAnswerOut"];
export type LiveEvent = Partial<components["schemas"]["LiveEvent"]> & Pick<components["schemas"]["LiveEvent"], "kind">;

export type Analytics = Schemas["AnalyticsOut"];
export type GroupResults = Schemas["GroupResults"];
export type JobGroup = Schemas["JobGroup"];

export type FieldErrors = Record<string, string>;

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly fields: FieldErrors = {},
  ) {
    super(message);
  }
}

async function toError(response: Response): Promise<ApiError> {
  const body = await response.json().catch(() => null);
  const detail = body?.detail;
  if (detail && typeof detail === "object" && typeof detail.message === "string") {
    const fields = Object.fromEntries(
      (detail.fields ?? []).map((f: { path: string; message: string }) => [f.path, f.message]),
    );
    return new ApiError(response.status, detail.code, detail.message, fields);
  }
  return new ApiError(
    response.status,
    "unavailable",
    "The server did not respond as expected. Try again in a moment.",
  );
}

export async function api<T = void>(
  method: "GET" | "POST" | "PATCH" | "PUT" | "DELETE",
  path: string,
  body?: unknown,
): Promise<T> {
  const isForm = body instanceof FormData;
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: body === undefined || isForm ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : isForm ? body : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "offline", "Could not reach the server. Check your connection.");
  }
  if (response.status === 401 && path !== "/auth/login") {
    // The session ended while the page was open.
    window.location.assign("/login");
  }
  if (!response.ok) throw await toError(response);
  return (response.status === 204 ? undefined : await response.json()) as T;
}

export const fetcher = <T>(path: string) => api<T>("GET", path);

export const errorMessage = (error: unknown) =>
  error instanceof Error ? error.message : "Something went wrong. Try again.";
