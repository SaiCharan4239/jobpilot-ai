import type { Eligibility, Evidence, Job, Match, Sponsorship } from "./api";

type Tone = "neutral" | "good" | "bad" | "primary";

export const SPONSORSHIP: Record<Sponsorship, { label: string; tone: Tone }> = {
  confirmed: { label: "Sponsorship confirmed", tone: "good" },
  likely: { label: "Sponsorship likely", tone: "primary" },
  unverified: { label: "Sponsorship not stated", tone: "neutral" },
  unavailable: { label: "No sponsorship", tone: "bad" },
};

export const ELIGIBILITY: Record<Eligibility, { label: string; tone: Tone }> = {
  eligible: { label: "Allowed to work there", tone: "good" },
  needs_sponsorship: { label: "Open with a visa", tone: "good" },
  needs_verification: { label: "Check if you may apply", tone: "neutral" },
  not_eligible: { label: "Not open to you", tone: "bad" },
};

export const RESUME_STATUS: Record<NonNullable<Job["resume_status"]>, { label: string; tone: Tone }> = {
  choose: { label: "Shortlisted", tone: "primary" },
  pending: { label: "Resume in progress", tone: "primary" },
  failed: { label: "Resume needs a new try", tone: "bad" },
  review: { label: "Resume needs approval", tone: "primary" },
  approved: { label: "Resume approved", tone: "good" },
};

export const CRITERIA: Record<Match["parts"][number]["criterion"], string> = {
  skills: "Skills",
  experience: "Experience",
  education: "Education",
  role: "Role",
  location: "Location and right to work",
  seniority: "Level and terms",
};

export const STANDARD_WEIGHTS = { skills: 30, experience: 25, education: 10, role: 15, location: 10, seniority: 10 };

export const SIGNALS: Record<Evidence["signal"], string> = {
  offers: "Offers sponsorship",
  may_offer: "Sponsors in some cases",
  refuses: "Does not sponsor",
  requires_authorization: "Asks for an existing right to work",
  requires_citizenship: "Asks for citizenship",
  requires_clearance: "Asks for a security clearance",
  relocation: "Helps with moving",
  registered_sponsor: "An employer with this name may sponsor workers",
  similar_name: "Similar names on the register. Check if one is this employer",
};

export const scoreWord = (score: number) =>
  score >= 85 ? "Excellent" : score >= 70 ? "Strong" : score >= 50 ? "Moderate" : "Low";
