import { mutate } from "swr";
import type { Application, Interview, TrackerRow } from "./api";

type Status = Application["status"];

export const STATUS: Record<Status, { label: string; tone?: "good" | "bad" | "primary" }> = {
  queued: { label: "Waiting for its turn", tone: "primary" },
  running: { label: "Applying now", tone: "primary" },
  needs_info: { label: "Answer questions", tone: "bad" },
  needs_you: { label: "Solve a check", tone: "bad" },
  by_hand: { label: "Apply yourself", tone: "bad" },
  unclear: { label: "Did it arrive?", tone: "bad" },
  submitted: { label: "Sent", tone: "good" },
  failed: { label: "Not sent", tone: "bad" },
  cancelled: { label: "Cancelled" },
};

export const NEEDS_YOU: Status[] = ["needs_you", "needs_info", "by_hand", "unclear", "failed"];
export const WORKING: Status[] = ["queued", "running"];

/** How often to look again, in milliseconds. */
export const refreshFor = (statuses: (Status | undefined)[]) =>
  statuses.some((s) => s && (WORKING.includes(s) || s === "needs_you")) ? 2000 : 30_000;

type Tone = "good" | "bad" | "primary";
export type Stage = NonNullable<Application["stage"]>;

/** How far the company is with an application that was sent. */
export const STAGES: Record<Stage, { label: string; tone?: Tone }> = {
  applied: { label: "Applied", tone: "good" },
  assessment: { label: "Assessment", tone: "primary" },
  interview: { label: "Interview", tone: "primary" },
  offer: { label: "Offer", tone: "good" },
  rejected: { label: "Rejected" },
  withdrawn: { label: "Withdrawn" },
};

/** Everything that the list of applications tells apart, in the order that things happen. */
export const STATES: Record<TrackerRow["state"], { label: string; tone?: Tone }> = {
  needs_you: { label: "Needs you", tone: "bad" },
  shortlisted: { label: "Shortlisted" },
  resume_pending: { label: "Resume pending" },
  resume_approved: { label: "Resume ready" },
  in_progress: { label: "In progress", tone: "primary" },
  ...STAGES,
  cancelled: { label: "Cancelled" },
};

export const INTERVIEWS: Record<Interview["kind"], string> = {
  phone: "Phone interview",
  video: "Video interview",
  onsite: "Interview on site",
  assessment: "Assessment",
  other: "Other appointment",
};

/** The state of an application as the list of jobs tells it: a stage, or what the agent does. */
export const stateBadge = (state: string) => STAGES[state as Stage] ?? STATUS[state as Status];

/** What the badge of an application says. */
export const badgeOf = (a: Pick<Application, "status" | "stage">) => (a.stage ? STAGES[a.stage] : STATUS[a.status]);

/** The lists of applications are out of date after a change to one of them. */
export const forgetLists = () =>
  mutate((key) => typeof key === "string" && (key.startsWith("/applications?") || key === "/applications/upcoming"), undefined);
