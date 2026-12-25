/** Runnable self-check for the facet editor's draft logic:  npm run check
 *  Node 22.6+ strips the types itself. Throws on the first failure. */
import {
  applyProposal,
  changedEdits,
  draftFromCut,
  draftKey,
  draftProblem,
  isDirty,
  moveItem,
  newItem,
  openDraft,
  rebaseDraft,
  removeItem,
  removeStoredDrafts,
  roleSection,
  rowsFor,
  sameValue,
  sectionValue,
  updateItem,
  writeStoredDraft,
  type CutDraft,
  type CutResponse,
} from "./cut.ts";

function assert(condition: boolean, message: string): void {
  if (!condition) throw new Error(`cut check failed: ${message}`);
}

const json = (value: unknown) => JSON.stringify(value);

function cut(): CutResponse {
  return {
    version: 3,
    roles_key: "k1",
    resume_template: null,
    roles: [
      { id: "r1", title: "Engineer", company: "Acme" },
      { id: "r2", title: "Analyst", company: "Beta" },
    ],
    weak_match: false,
    truthfulness_mode: "strict",
    application: { id: 7 } as CutResponse["application"],
    tailored_fields: {
      match_score: 70,
      matching_skills: [],
      inferred_skills: [],
      missing_but_true: [],
      missing_and_absent: [],
      tailored_summary: "Summary",
      tailored_skills_order: ["Python", "SQL"],
      role_bullets: { r1: ["One", "Two"] },
      cover_letter_body: "Letter",
      recruiter_summary: "Pitch",
    },
  };
}

/** Just enough of Storage for the draft helpers. */
function memoryStorage() {
  const map = new Map<string, string>();
  return {
    getItem: (key: string) => map.get(key) ?? null,
    setItem: (key: string, value: string) => void map.set(key, value),
    removeItem: (key: string) => void map.delete(key),
    key: (i: number) => [...map.keys()][i] ?? null,
    get length() {
      return map.size;
    },
  };
}

function checkEdits(): void {
  const saved = draftFromCut(cut());
  assert(!isDirty(saved, saved), "a fresh draft is clean");
  assert(saved.bullets.r2.length === 0, "a role with no bullets still gets a list");
  const keys = [...saved.skills, ...saved.bullets.r1].map((item) => item.key);
  assert(new Set(keys).size === keys.length, "keys are unique");

  const padded = {
    ...saved,
    skills: [...saved.skills, newItem("  "), newItem(" SQL ")],
    bullets: { ...saved.bullets, r1: [...saved.bullets.r1, newItem("")] },
  };
  assert(!isDirty(saved, padded), "blank and duplicate rows are not changes");

  const edited = {
    ...saved,
    summary: "New",
    bullets: { ...saved.bullets, r2: [newItem("Added"), newItem(" ")] },
  };
  const edits = changedEdits(saved, edited);
  assert(
    json(edits) === json({ tailored_summary: "New", role_bullets: { r2: ["Added"] } }),
    `only changed fields and roles are sent, got ${json(edits)}`
  );
  assert(saved.summary === "Summary", "the saved draft is not mutated");

  const emptied = changedEdits(saved, { ...saved, bullets: { ...saved.bullets, r1: [] } });
  assert(json(emptied.role_bullets) === json({ r1: [] }), "removing every bullet is sent");

  const templated = changedEdits(saved, { ...saved, template: "zurich" });
  assert(templated.resume_template === "zurich", "a chosen template is sent");
}

function checkSections(): void {
  const saved = draftFromCut(cut());
  const text = applyProposal(saved, "cover_letter", "Better");
  assert(text.coverLetter === "Better" && saved.coverLetter === "Letter", "text proposal");
  const skills = applyProposal(saved, "skills", ["Go"]);
  assert(sameValue(sectionValue(skills, "skills"), ["Go"]), "skills proposal");
  const role = applyProposal(saved, roleSection("r1"), ["Three"]);
  assert(sameValue(sectionValue(role, "role:r1"), ["Three"]), "role proposal");
  assert(applyProposal(saved, "summary", ["x"]) === saved, "wrong shape is ignored");
  assert(!sameValue("a", ["a"]), "a string is not a list");

  assert(draftProblem(saved) === null, "a normal draft has no problem");
  const long = applyProposal(saved, "role:r1", ["x".repeat(1001)]);
  assert(draftProblem(long)?.includes("1000") === true, "a long bullet is reported");
  const letter = applyProposal(saved, "cover_letter", "x".repeat(20001));
  assert(draftProblem(letter)?.includes("cover letter") === true, "a long letter is reported");
  const many = applyProposal(saved, "role:r1", Array.from({ length: 31 }, (_, i) => `${i}`));
  assert(draftProblem(many)?.includes("30") === true, "too many bullets are reported");
}

function checkRebase(): void {
  const saved = draftFromCut(cut());
  const sent = { ...saved, summary: "Sent", skills: [...saved.skills, newItem(" Go ")] };
  const server = cut();
  server.tailored_fields.tailored_summary = "Sent";
  server.tailored_fields.tailored_skills_order = ["Python", "SQL", "Go"];
  const next = draftFromCut(server);

  const untouched = rebaseDraft(sent, next, sent);
  assert(!isDirty(next, untouched), "an untouched draft is clean after a save");
  assert(
    json(untouched.skills.map((s) => s.key)) === json(sent.skills.map((s) => s.key)),
    "keys survive a save"
  );

  const typing = {
    ...sent,
    summary: "Sent and more",
    bullets: { ...sent.bullets, r1: updateItem(sent.bullets.r1, sent.bullets.r1[0].key, "Typed") },
  };
  const rebased = rebaseDraft(sent, next, typing);
  assert(rebased.summary === "Sent and more", "text typed during the save is kept");
  assert(rebased.bullets.r1[0].text === "Typed", "a bullet typed during the save is kept");
  assert(isDirty(next, rebased), "and it stays dirty");
}

function checkLists(): void {
  const items = [newItem("a"), newItem("b")];
  const moved = moveItem(items, items[1].key, -1);
  assert(moved[0].text === "b" && items[0].text === "a", "move returns a new list");
  assert(moveItem(items, items[0].key, -1)[0].text === "a", "cannot move past the top");
  assert(removeItem(items, items[0].key).length === 1, "remove by key");
  assert(rowsFor("", 2) === 2, "rows have a floor");
  assert(rowsFor("x".repeat(130), 2) === 3, "long lines wrap");
  assert(rowsFor("a\nb\nc\nd", 2) === 4, "newlines count");
}

function edited(saved: CutDraft): CutDraft {
  return {
    ...saved,
    summary: "Mine",
    bullets: { ...saved.bullets, r1: [newItem("My bullet")] },
  };
}

function checkStorage(): void {
  const store = memoryStorage();
  const get = () => store;
  const first = cut();
  const base = draftFromCut(first);
  writeStoredDraft(get, first, base, edited(base));

  const same = openDraft(get, first);
  assert(same.restored && same.draft.summary === "Mine", "a matching draft is restored");
  assert(same.draft.bullets.r1[0].text === "My bullet", "with its bullets");
  assert(same.old.length === 0, "and is not old");

  // Roles moved: same version, same ids, different jobs.
  const moved = { ...cut(), roles_key: "k2" };
  const afterMove = openDraft(get, moved);
  assert(!afterMove.restored && afterMove.draft.bullets.r1[0].text === "One", "not merged");
  assert(afterMove.old.length === 1, "the old draft is offered");
  const text = afterMove.old[0].text;
  assert(text.includes("Executive summary\nMine"), `old text has the summary: ${text}`);
  assert(text.includes("Bullets: Engineer at Acme\n- My bullet"), `and the bullets: ${text}`);
  assert(!text.includes("Cover letter"), "but not what was untouched");

  // New edits, then a clean draft, must leave the old one alone.
  writeStoredDraft(get, moved, afterMove.base, edited(afterMove.base));
  assert(store.length === 2, "new edits take their own slot");
  removeStoredDrafts(get, [draftKey(moved)]);
  assert(openDraft(get, moved).old.length === 1, "the old draft survives");

  // Role removed, version moved on.
  const removed = { ...cut(), version: 4, roles_key: "k3", roles: [cut().roles[1]] };
  const afterRemove = openDraft(get, removed);
  assert(!("r1" in afterRemove.draft.bullets), "a removed role is not merged back");
  assert(afterRemove.old[0].text.includes("My bullet"), "its wording is still offered");
  assert(openDraft(get, { ...cut(), version: 4 }).old.length === 1, "a new version is old too");

  removeStoredDrafts(get, afterRemove.old.map((item) => item.key));
  assert(store.length === 0, "discarding removes it");

  store.setItem(draftKey(first), "{not json");
  assert(!openDraft(get, first).restored, "junk is ignored");
  store.setItem(draftKey(first), '{"draft":{"summary":1},"text":""}');
  assert(!openDraft(get, first).restored, "a wrong shape is ignored");

  const blocked = () => {
    throw new Error("blocked");
  };
  writeStoredDraft(blocked, first, base, base);
  removeStoredDrafts(blocked, [draftKey(first)]);
  assert(!openDraft(blocked, first).restored, "blocked storage does not throw");
}

checkEdits();
checkSections();
checkRebase();
checkLists();
checkStorage();
console.log("✓ cut draft logic");
