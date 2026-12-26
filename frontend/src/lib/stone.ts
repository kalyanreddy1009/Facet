/** The Stone's gaps: what a resume needs that the extracted profile lacks.
 *  Pure, so the panel and its check share one definition of "missing". */

export interface Role {
  id?: string;
  company?: string;
  title?: string;
  start?: string;
  end?: string;
  location?: string;
  bullets?: string[];
}

export interface Profile {
  name?: string;
  contact?: { email?: string; phone?: string; location?: string; linkedin?: string };
  summary_base?: string;
  skills?: string[];
  keywords?: string[];
  roles?: Role[];
  projects?: { name?: string; stack?: string; description?: string }[];
  education?: { degree?: string; institution?: string; school?: string; year?: string }[];
  certifications?: ({ name?: string; year?: string } | string)[];
}

export interface StoneGap {
  id: string;
  text: string;
}

/** Fewer skills than this and a recruiter's keyword search finds too little. */
const MIN_SKILLS = 5;

function isBlank(value: unknown): boolean {
  return typeof value !== "string" || value.trim() === "";
}

function listOf<T>(value: T[] | null | undefined): T[] {
  return Array.isArray(value) ? value : [];
}

/** "Title at Company", using whichever of the two the role has. */
function roleLabel(role: Role): string {
  const title = isBlank(role.title) ? "" : role.title!.trim();
  const company = isBlank(role.company) ? "" : role.company!.trim();
  if (title && company) return `${title} at ${company}`;
  if (title) return title;
  if (company) return company;
  return "One role";
}

function skillsGap(count: number): StoneGap {
  const copy =
    count === 0
      ? "No skills found."
      : count === 1
        ? "Only 1 skill found."
        : `Only ${count} skills found.`;
  return {
    id: "skills",
    text: `${copy} Employers search for skills by name, so list the ones you really use.`,
  };
}

/** Gaps in the order the panel shows them: identity first, then the
 *  sections a resume is built from. Empty when nothing is missing. */
export function stoneGaps(profile: Profile): StoneGap[] {
  const gaps: StoneGap[] = [];
  const contact = profile.contact ?? {};
  const roles = listOf(profile.roles);
  const skillCount = listOf(profile.skills).filter((skill) => !isBlank(skill)).length;

  if (isBlank(profile.name)) {
    gaps.push({ id: "name", text: "Your name is missing." });
  }
  if (isBlank(contact.email) && isBlank(contact.phone)) {
    gaps.push({
      id: "contact",
      text: "Add an email or a phone number so a recruiter can reach you.",
    });
  }
  if (isBlank(profile.summary_base)) {
    gaps.push({ id: "summary", text: "Add a short summary of who you are professionally." });
  }
  if (skillCount < MIN_SKILLS) {
    gaps.push(skillsGap(skillCount));
  }
  if (roles.length === 0) {
    gaps.push({ id: "roles", text: "No jobs found. Add at least one role, with what you did there." });
  }
  roles.forEach((role, index) => {
    const hasBullet = listOf(role.bullets).some((bullet) => !isBlank(bullet));
    if (!hasBullet) {
      gaps.push({
        id: `bullets-${index}`,
        text: `${roleLabel(role)} has no bullet points, so there is nothing to tailor.`,
      });
    }
  });
  roles.forEach((role, index) => {
    if (isBlank(role.start)) {
      gaps.push({ id: `dates-${index}`, text: `${roleLabel(role)} has no start date.` });
    }
  });
  if (listOf(profile.education).length === 0) {
    gaps.push({ id: "education", text: "No education found. Add it if you have some." });
  }
  return gaps;
}
