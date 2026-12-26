/** Runnable self-check for the Stone gap rules:  npm run check
 *  Node 22.6+ strips the types itself. Throws on the first failure, so a
 *  broken rule fails the run rather than printing a warning. */
import { stoneGaps, type Profile } from "./stone.ts";

function assert(condition: boolean, message: string): void {
  if (!condition) throw new Error(`stone check failed: ${message}`);
}

/** A profile with nothing missing: every gap rule must stay quiet. */
const COMPLETE: Profile = {
  name: "Ada Lovelace",
  contact: { email: "ada@example.com" },
  summary_base: "Analytical engineer.",
  skills: ["Python", "SQL", "Rust", "Go", "Excel"],
  roles: [
    {
      title: "Engineer",
      company: "Analytical Co",
      start: "2020-01",
      bullets: ["Built the engine."],
    },
  ],
  education: [{ degree: "BSc", institution: "Somewhere", year: "2015" }],
};

function ids(profile: Profile): string[] {
  return stoneGaps(profile).map((gap) => gap.id);
}

function skillsText(count: number): string {
  return stoneGaps({ ...COMPLETE, skills: Array.from({ length: count }, (_, i) => `s${i}`) })
    .find((gap) => gap.id === "skills")?.text ?? "";
}

function demo(): void {
  // A complete profile has no gaps.
  assert(stoneGaps(COMPLETE).length === 0, "complete profile has no gaps");

  // An empty object is every gap, and must not throw.
  assert(
    ids({}).join(",") === "name,contact,summary,skills,roles,education",
    "empty profile reports every section in order"
  );

  // Null fields are tolerated, not crashed on.
  const nulls = { name: null, contact: null, roles: null, skills: null, education: null } as unknown as Profile;
  assert(stoneGaps(nulls).length > 0, "null fields are treated as missing");

  // Whitespace-only text counts as missing.
  assert(ids({ ...COMPLETE, name: "   " })[0] === "name", "whitespace name is missing");

  // Contact is a gap only when both email and phone are missing.
  assert(!ids({ ...COMPLETE, contact: { phone: "555" } }).includes("contact"), "phone alone satisfies contact");
  assert(!ids({ ...COMPLETE, contact: { email: "ada@example.com" } }).includes("contact"), "email alone satisfies contact");
  assert(ids({ ...COMPLETE, contact: { email: " ", phone: "" } }).includes("contact"), "blank email and phone is a gap");

  // Skills: boundaries at 4 and 5, singular, plural and zero wording.
  assert(skillsText(4) === "Only 4 skills found. Employers search for skills by name, so list the ones you really use.", "4 skills is a plural gap");
  assert(skillsText(5) === "", "5 skills is no gap");
  assert(skillsText(1) === "Only 1 skill found. Employers search for skills by name, so list the ones you really use.", "1 skill is singular");
  assert(skillsText(0) === "No skills found. Employers search for skills by name, so list the ones you really use.", "0 skills has its own wording");
  assert(
    stoneGaps({ ...COMPLETE, skills: ["Python", "  ", "SQL", "Go", ""] }).some((gap) => gap.id === "skills" && gap.text.startsWith("Only 3 skills")),
    "blank skill entries do not count"
  );

  // Roles: none at all, and a role with no bullets or no start date.
  assert(
    stoneGaps({ ...COMPLETE, roles: [] }).find((gap) => gap.id === "roles")?.text ===
      "No jobs found. Add at least one role, with what you did there.",
    "no roles has its copy"
  );
  assert(
    stoneGaps({ ...COMPLETE, roles: [{ title: "Engineer", company: "Co", start: "2020", bullets: [" "] }] })[0]
      .text === "Engineer at Co has no bullet points, so there is nothing to tailor.",
    "blank bullets are missing, labelled with title and company"
  );
  assert(
    stoneGaps({ ...COMPLETE, roles: [{ title: "Engineer", company: "Co", bullets: ["x"] }] })[0]
      .text === "Engineer at Co has no start date.",
    "role without start is a date gap"
  );
  assert(
    stoneGaps({ ...COMPLETE, roles: [{ bullets: [] }] }).some((gap) => gap.text === "One role has no bullet points, so there is nothing to tailor."),
    "a role with neither title nor company is named One role"
  );
  assert(
    stoneGaps({ ...COMPLETE, roles: [{ title: "Engineer", bullets: [], start: "2020" }] })
      .some((gap) => gap.text === "Engineer has no bullet points, so there is nothing to tailor."),
    "a role with a title but no company still gets a label"
  );

  // Education: empty is a gap.
  assert(
    ids({ ...COMPLETE, education: [] }).includes("education"),
    "no education is a gap"
  );

  // Order: identity, then skills, roles, bullets, dates, education.
  const worst = ids({ roles: [{ bullets: [] }, { bullets: [] }] });
  assert(
    worst.join(",") === "name,contact,summary,skills,bullets-0,bullets-1,dates-0,dates-1,education",
    `gaps arrive in the contract order, got ${worst.join(",")}`
  );

  console.log("stone: all checks passed");
}

demo();
