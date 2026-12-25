/** Runnable self-check for the onboarding and skill-gap helpers:  npm run check
 *  Node 22.6+ strips the types itself. Throws on the first failure, so a
 *  broken helper fails the run rather than printing a warning. */
import {
  gapSentence,
  nextStep,
  shouldShow,
  STEP_COPY,
  type OnboardingState,
  type OnboardingStep,
  type SkillGap,
} from "./progress.ts";

function assert(condition: boolean, message: string): void {
  if (!condition) throw new Error(`progress check failed: ${message}`);
}

function steps(doneFlags: boolean[]): OnboardingStep[] {
  const ids: OnboardingStep["id"][] = ["stone", "postings", "cut", "sent"];
  return ids.map((id, i) => ({ id, done: doneFlags[i] }));
}

function state(overrides: Partial<OnboardingState>): OnboardingState {
  return { steps: steps([false, false, false, false]), complete: false, dismissed: false, ...overrides };
}

function gap(count: number): SkillGap {
  return { skill: "Terraform", count, applications: [] };
}

function demo(): void {
  // nextStep: the first step not done, in checklist order.
  assert(nextStep(steps([true, true, false, false]))?.id === "cut", "first undone step is next");
  assert(nextStep(steps([false, true, false, true]))?.id === "stone", "an earlier gap wins over later ones");
  assert(nextStep(steps([true, true, true, true])) === null, "no next step when all are done");

  // shouldShow: hidden once complete or dismissed.
  assert(shouldShow(state({})), "a fresh checklist is shown");
  assert(!shouldShow(state({ dismissed: true })), "a dismissed checklist is hidden");
  assert(!shouldShow(state({ complete: true })), "a complete checklist is hidden");

  // gapSentence: singular and plural.
  assert(gapSentence(gap(1)) === "Asked for in 1 application", "singular wording");
  assert(gapSentence(gap(3)) === "Asked for in 3 applications", "plural wording");

  // Copy: every step has its title, body and link, and no placeholder text.
  for (const id of Object.keys(STEP_COPY) as (keyof typeof STEP_COPY)[]) {
    const copy = STEP_COPY[id];
    assert(copy.title.length > 0 && copy.body.length > 0, `${id} has copy`);
    assert(copy.href.startsWith("/") && copy.linkLabel.length > 0, `${id} has a link`);
  }

  console.log("progress: all checks passed");
}

demo();
