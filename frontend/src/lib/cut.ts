/**
 * The saved facet of an application: types and the pure draft logic behind the
 * editor. No React and no fetch, so cut.check.ts can run it under plain Node.
 * The calls live in components/tailor/edit/cutApi.ts.
 */

import type { TailorResponse } from "./api";

export interface CutRole {
  id: string;
  title: string;
  company: string;
}

export interface CutResponse extends TailorResponse {
  version: number;
  /** Changes when the Stone's roles do, because role ids are positional. */
  roles_key: string;
  resume_template: string | null;
  roles: CutRole[];
}

export interface CutEdits {
  tailored_summary?: string;
  cover_letter_body?: string;
  recruiter_summary?: string;
  tailored_skills_order?: string[];
  role_bullets?: Record<string, string[]>;
  resume_template?: string;
}

export type CutDocument = "resume" | "cover_letter";

export type TextSection = "summary" | "cover_letter" | "recruiter_summary";
export type Section = TextSection | "skills" | `role:${string}`;
export type SectionValue = string | string[];

/** A list row. The key is what React and focus handling follow across moves. */
export interface DraftItem {
  key: string;
  text: string;
}

export interface CutDraft {
  summary: string;
  coverLetter: string;
  recruiter: string;
  skills: DraftItem[];
  bullets: Record<string, DraftItem[]>;
  template: string | null;
}

export const LIMITS = {
  bulletsPerRole: 30,
  bulletChars: 1000,
  skills: 100,
  skillChars: 200,
  textChars: 20000,
  guidanceChars: 500,
} as const;

const TEXT_FIELDS = {
  summary: "summary",
  cover_letter: "coverLetter",
  recruiter_summary: "recruiter",
} as const;

const ROLE_PREFIX = "role:";

export interface RewriteResult {
  section: Section;
  value: SectionValue;
  claim_issues: NonNullable<TailorResponse["claim_issues"]>;
  version: number;
}

/* ------------------------------------------------------------------ drafts */

const KEY_PREFIX = Math.random().toString(36).slice(2, 8);
let keyCount = 0;

export function newItem(text: string): DraftItem {
  keyCount += 1;
  return { key: `${KEY_PREFIX}-${keyCount}`, text };
}

export function draftFromCut(cut: CutResponse): CutDraft {
  const fields = cut.tailored_fields;
  return {
    summary: fields.tailored_summary,
    coverLetter: fields.cover_letter_body,
    recruiter: fields.recruiter_summary,
    skills: fields.tailored_skills_order.map(newItem),
    bullets: Object.fromEntries(
      cut.roles.map((role) => [role.id, (fields.role_bullets[role.id] ?? []).map(newItem)])
    ),
    template: cut.resume_template,
  };
}

const texts = (items: readonly DraftItem[]) => items.map((item) => item.text);

const cleanBullets = (items: readonly DraftItem[]) =>
  texts(items)
    .map((text) => text.trim())
    .filter(Boolean);

/** Trimmed, no blanks, no repeats: what the server would store. */
const cleanSkills = (items: readonly DraftItem[]) => [...new Set(cleanBullets(items))];

function sameList(a: readonly string[], b: readonly string[]): boolean {
  return a.length === b.length && a.every((value, i) => value === b[i]);
}

function changedRoles(saved: CutDraft, draft: CutDraft): Record<string, string[]> {
  return Object.fromEntries(
    Object.entries(draft.bullets)
      .filter(([id, items]) => !sameList(cleanBullets(items), cleanBullets(saved.bullets[id] ?? [])))
      .map(([id, items]) => [id, cleanBullets(items)])
  );
}

/** Only what differs from the saved version, in the shape PATCH takes. */
export function changedEdits(saved: CutDraft, draft: CutDraft): CutEdits {
  const edits: CutEdits = {};
  if (draft.summary !== saved.summary) edits.tailored_summary = draft.summary;
  if (draft.coverLetter !== saved.coverLetter) edits.cover_letter_body = draft.coverLetter;
  if (draft.recruiter !== saved.recruiter) edits.recruiter_summary = draft.recruiter;
  const skills = cleanSkills(draft.skills);
  if (!sameList(skills, cleanSkills(saved.skills))) edits.tailored_skills_order = skills;
  const roles = changedRoles(saved, draft);
  if (Object.keys(roles).length > 0) edits.role_bullets = roles;
  if (draft.template !== null && draft.template !== saved.template) {
    edits.resume_template = draft.template;
  }
  return edits;
}

export function isDirty(saved: CutDraft, draft: CutDraft): boolean {
  return Object.keys(changedEdits(saved, draft)).length > 0;
}

/** Why the server would refuse this draft, in words, or null. A rewrite or an
 *  older cut can exceed a limit that the inputs alone cannot. */
export function draftProblem(draft: CutDraft): string | null {
  const roles = Object.values(draft.bullets).map(cleanBullets);
  if (roles.some((bullets) => bullets.length > LIMITS.bulletsPerRole)) {
    return `A role can have at most ${LIMITS.bulletsPerRole} bullets.`;
  }
  if (roles.some((bullets) => bullets.some((text) => text.length > LIMITS.bulletChars))) {
    return `A bullet can be at most ${LIMITS.bulletChars} characters.`;
  }
  const skills = cleanSkills(draft.skills);
  if (skills.length > LIMITS.skills) return `List at most ${LIMITS.skills} skills.`;
  if (skills.some((text) => text.length > LIMITS.skillChars)) {
    return `A skill can be at most ${LIMITS.skillChars} characters.`;
  }
  const long = (
    [
      ["executive summary", draft.summary],
      ["cover letter", draft.coverLetter],
      ["recruiter pitch", draft.recruiter],
    ] as const
  ).find(([, text]) => text.length > LIMITS.textChars);
  return long ? `The ${long[0]} can be at most ${LIMITS.textChars} characters.` : null;
}

/* ---------------------------------------------------------------- sections */

export const roleSection = (id: string): Section => `${ROLE_PREFIX}${id}`;

export function sectionValue(draft: CutDraft, section: Section): SectionValue {
  if (section === "skills") return texts(draft.skills);
  if (section.startsWith(ROLE_PREFIX)) {
    return texts(draft.bullets[section.slice(ROLE_PREFIX.length)] ?? []);
  }
  return draft[TEXT_FIELDS[section as TextSection]];
}

export function sameValue(a: SectionValue, b: SectionValue): boolean {
  if (typeof a === "string" || typeof b === "string") return a === b;
  return sameList(a, b);
}

/** A new draft with one section replaced. A value of the wrong shape for the
 *  section leaves the draft as it was. */
export function applyProposal(draft: CutDraft, section: Section, value: SectionValue): CutDraft {
  if (section === "skills") {
    return Array.isArray(value) ? { ...draft, skills: value.map(newItem) } : draft;
  }
  if (section.startsWith(ROLE_PREFIX)) {
    if (!Array.isArray(value)) return draft;
    const id = section.slice(ROLE_PREFIX.length);
    return { ...draft, bullets: { ...draft.bullets, [id]: value.map(newItem) } };
  }
  if (typeof value !== "string") return draft;
  return { ...draft, [TEXT_FIELDS[section as TextSection]]: value };
}

/* ------------------------------------------------------------------ rebase */

/** The server's rows under the keys already on screen, so a save does not
 *  remount (and blur) the field someone is in. */
function keepKeys(next: readonly DraftItem[], current: readonly DraftItem[]): DraftItem[] {
  const spare = [...current];
  return next.map((item) => {
    const at = spare.findIndex((old) => old.text.trim() === item.text.trim());
    if (at < 0) return item;
    const [match] = spare.splice(at, 1);
    return { key: match.key, text: item.text };
  });
}

function rebaseList(sent: DraftItem[], next: DraftItem[], current: DraftItem[]): DraftItem[] {
  return sameList(texts(sent), texts(current)) ? keepKeys(next, current) : current;
}

/** After a save: whatever is untouched since it was sent takes the server's
 *  version; whatever was typed during the request stays, and stays dirty. */
export function rebaseDraft(sent: CutDraft, next: CutDraft, current: CutDraft): CutDraft {
  const pick = <T>(key: "summary" | "coverLetter" | "recruiter" | "template", fresh: T) =>
    (current[key] === sent[key] ? fresh : current[key]) as T;
  return {
    summary: pick("summary", next.summary),
    coverLetter: pick("coverLetter", next.coverLetter),
    recruiter: pick("recruiter", next.recruiter),
    template: pick("template", next.template),
    skills: rebaseList(sent.skills, next.skills, current.skills),
    bullets: Object.fromEntries(
      Object.entries(next.bullets).map(([id, items]) => [
        id,
        rebaseList(sent.bullets[id] ?? [], items, current.bullets[id] ?? []),
      ])
    ),
  };
}

/* ------------------------------------------------------------------- lists */

export function moveItem(items: readonly DraftItem[], key: string, step: -1 | 1): DraftItem[] {
  const from = items.findIndex((item) => item.key === key);
  const to = from + step;
  const next = [...items];
  if (from < 0 || to < 0 || to >= next.length) return next;
  [next[from], next[to]] = [next[to], next[from]];
  return next;
}

export const removeItem = (items: readonly DraftItem[], key: string) =>
  items.filter((item) => item.key !== key);

export const updateItem = (items: readonly DraftItem[], key: string, text: string) =>
  items.map((item) => (item.key === key ? { key, text } : item));

/** Textarea height in rows, estimated from the text so long wording is visible
 *  without an inner scrollbar. */
export function rowsFor(text: string, minimum: number, perRow = 60): number {
  const rows = text
    .split("\n")
    .reduce((sum, line) => sum + Math.max(1, Math.ceil(line.length / perRow)), 0);
  return Math.max(minimum, rows);
}

/* ------------------------------------------------------------ tab storage */

type DraftStorage = Pick<Storage, "getItem" | "setItem" | "removeItem" | "key" | "length">;
type StorageSource = () => DraftStorage;

/** A draft this tab holds that no longer fits the saved facet. `text` is the
 *  wording it had changed, so the person can take it with them. */
export interface OldDraft {
  key: string;
  text: string;
}

const storagePrefix = (id: number) => `facet:cut-draft:${id}:`;

/** One slot per saved version and set of roles, so writing today's edits can
 *  never overwrite a draft that belongs to another. */
export const draftKey = (cut: CutResponse) =>
  `${storagePrefix(cut.application.id)}${cut.version}:${cut.roles_key}`;

const SECTION_TITLES = [
  ["tailored_summary", "Executive summary"],
  ["tailored_skills_order", "Skills"],
  ["role_bullets", "Bullets"],
  ["cover_letter_body", "Cover letter"],
  ["recruiter_summary", "Recruiter pitch"],
] as const;

const asList = (lines: readonly string[]) =>
  lines.length > 0 ? lines.map((line) => `- ${line}`).join("\n") : "(all removed)";

/** The changed sections as plain text. Roles are named now, because a later
 *  Stone may give the same id to a different job. */
export function changedText(base: CutDraft, draft: CutDraft, roles: readonly CutRole[]): string {
  const edits = changedEdits(base, draft);
  const blocks = SECTION_TITLES.flatMap(([field, title]) => {
    if (field === "role_bullets") {
      return Object.entries(edits.role_bullets ?? {}).map(([id, bullets]) => {
        const role = roles.find((r) => r.id === id);
        const name = role ? `${role.title} at ${role.company}` : id;
        return `${title}: ${name}\n${asList(bullets)}`;
      });
    }
    const value = edits[field];
    if (value === undefined) return [];
    return [`${title}\n${typeof value === "string" ? value : asList(value)}`];
  });
  return blocks.join("\n\n");
}

function storedKeys(storage: DraftStorage, id: number): string[] {
  const all = Array.from({ length: storage.length }, (_, i) => storage.key(i));
  return all.filter((key): key is string => key?.startsWith(storagePrefix(id)) ?? false);
}

const isItems = (value: unknown): value is DraftItem[] =>
  Array.isArray(value) &&
  value.every((item) => typeof item?.key === "string" && typeof item?.text === "string");

function isDraft(value: unknown): value is CutDraft {
  const draft = value as CutDraft | null | undefined;
  return (
    typeof draft?.summary === "string" &&
    typeof draft.coverLetter === "string" &&
    typeof draft.recruiter === "string" &&
    (draft.template === null || typeof draft.template === "string") &&
    isItems(draft.skills) &&
    typeof draft.bullets === "object" &&
    draft.bullets !== null &&
    Object.values(draft.bullets).every(isItems)
  );
}

/** Junk under one of our keys reads as nothing. */
function parseStored(raw: string | null): { draft: CutDraft; text: string } | null {
  try {
    const stored = JSON.parse(raw ?? "null");
    return isDraft(stored?.draft) && typeof stored.text === "string" ? stored : null;
  } catch {
    return null;
  }
}

/** Storage can be blocked or full. Both mean the draft lives only in the page. */
export function removeStoredDrafts(storage: StorageSource, keys: readonly string[]): void {
  try {
    const store = storage();
    keys.forEach((key) => store.removeItem(key));
  } catch {
    // Losing a tab-local draft is survivable; crashing the editor is not.
  }
}

export function writeStoredDraft(
  storage: StorageSource,
  cut: CutResponse,
  base: CutDraft,
  draft: CutDraft
): void {
  const stored = { draft, text: changedText(base, draft, cut.roles) };
  try {
    storage().setItem(draftKey(cut), JSON.stringify(stored));
  } catch {
    // Same as above.
  }
}

/** Only roles the facet still has; the server refuses any other id. */
function mergeDraft(base: CutDraft, stored: CutDraft): CutDraft {
  const bullets = Object.fromEntries(
    Object.entries(base.bullets).map(([id, items]) => [id, stored.bullets[id] ?? items])
  );
  return { ...stored, bullets };
}

/** Opens a saved facet. A stored draft is laid over it only when it was made
 *  against the same version and the same roles. Any other is listed as old and
 *  left where it is until the person decides. */
export function openDraft(storage: StorageSource, cut: CutResponse) {
  const base = draftFromCut(cut);
  const own = draftKey(cut);
  let draft = base;
  let old: OldDraft[] = [];
  try {
    const store = storage();
    const stored = parseStored(store.getItem(own));
    if (stored) draft = mergeDraft(base, stored.draft);
    old = storedKeys(store, cut.application.id)
      .filter((key) => key !== own)
      .flatMap((key) => {
        const other = parseStored(store.getItem(key));
        return other ? [{ key, text: other.text }] : [];
      });
  } catch {
    // Blocked storage: open the saved version.
  }
  return { base, draft, restored: isDirty(base, draft), old };
}
