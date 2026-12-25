/** The first-run checklist and the skill gaps, as the frontend reads them.
 *  Backend contract: backend/routers/progress.py. */

import { request } from "./api.ts";

export type OnboardingStepId = "stone" | "postings" | "cut" | "sent";

export interface OnboardingStep {
  id: OnboardingStepId;
  done: boolean;
}

export interface OnboardingState {
  steps: OnboardingStep[];
  complete: boolean;
  dismissed: boolean;
}

export interface SkillGapApplication {
  id: number;
  company: string;
  role_title: string;
}

export interface SkillGap {
  skill: string;
  count: number;
  applications: SkillGapApplication[];
}

export interface SkillGapsState {
  based_on: number;
  gaps: SkillGap[];
}

export interface StepCopy {
  title: string;
  body: string;
  href: string;
  linkLabel: string;
}

/** Order here is the order the checklist shows. */
export const STEP_COPY: Record<OnboardingStepId, StepCopy> = {
  stone: {
    title: "Add your resume",
    body: "Import a PDF or Word file, check it, then save. Everything Facet writes comes from it.",
    href: "/stone",
    linkLabel: "Open your Stone",
  },
  postings: {
    title: "Find a job",
    body: "Sync to fetch postings from every source, or paste any job description yourself.",
    href: "/rough",
    linkLabel: "Find jobs",
  },
  cut: {
    title: "Cut your first facet",
    body: "Choose a posting and Facet tailors your resume, a cover letter and a recruiter pitch.",
    href: "/tailor",
    linkLabel: "Cut a facet",
  },
  sent: {
    title: "Mark it as sent",
    body: "After you apply, mark it in the Cabinet so Facet can tell you when it goes quiet.",
    href: "/cabinet",
    linkLabel: "Open the Cabinet",
  },
};

/** The first step not yet done, or null when every step is done. */
export function nextStep(steps: OnboardingStep[]): OnboardingStep | null {
  return steps.find((step) => !step.done) ?? null;
}

/** The checklist is offered until it is finished or the person hides it. */
export function shouldShow(state: OnboardingState): boolean {
  return !state.complete && !state.dismissed;
}

export function gapSentence(gap: SkillGap): string {
  return `Asked for in ${gap.count} ${gap.count === 1 ? "application" : "applications"}`;
}

export function getOnboarding(): Promise<OnboardingState> {
  return request<OnboardingState>("/api/onboarding");
}

export function setOnboardingDismissed(dismissed: boolean): Promise<OnboardingState> {
  return request<OnboardingState>("/api/onboarding", {
    method: "PUT",
    body: JSON.stringify({ dismissed }),
  });
}

export function getSkillGaps(): Promise<SkillGapsState> {
  return request<SkillGapsState>("/api/skill-gaps");
}
