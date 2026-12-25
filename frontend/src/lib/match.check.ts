/** Runnable self-check for the browser-side match pre-check:  npm run check
 *  Node 22.6+ strips the types itself — no test framework, no build step.
 *
 *  The point of this file is not that `matchAgainst` returns plausible
 *  numbers. It is that it returns the SAME numbers as
 *  `backend/services/matching.py`, which is the actual authority — the backend
 *  uses its own copy to decide whether to warn that a cut is a weak match, and
 *  a page that shows 48% next to a server that thinks it is 12% is worse than
 *  a page that shows nothing.
 *
 *  So where the Python interpreter is available, this runs the real one and
 *  compares. Where it is not, the fixtures below still pin the behaviour — the
 *  expected values were produced by that same Python function, so they are its
 *  answers either way.
 */

import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { WEAK_MATCH_THRESHOLD, matchAgainst } from "./match.ts";

/** Repo-relative paths from src/lib/, resolved through fileURLToPath so they
 *  are native paths on Windows too (URL.pathname gives "/C:/..." there). */
function fromHere(relative: string): string {
  return fileURLToPath(new URL(relative, import.meta.url));
}

/** The backend venv interpreter lives at different paths per platform. */
const PYTHON_CANDIDATES = [
  "../../../backend/.venv/bin/python",
  "../../../backend/.venv/Scripts/python.exe",
].map(fromHere);
const PYTHON = PYTHON_CANDIDATES.find((candidate) => existsSync(candidate));

let failed = 0;
function ok(condition: boolean, message: string) {
  if (!condition) {
    console.error(`  ✗ ${message}`);
    failed++;
  }
}

const KEYWORDS = ["Python", "FastAPI", "PostgreSQL", "Kubernetes", "C++", "node.js", "AWS"];

/** Cases chosen to exercise the parts most likely to drift: alias folding,
 *  punctuation inside technology names, case folding, phrase keywords, an
 *  empty term — and above all the substring false positives this matcher was
 *  rewritten to remove, since those are the ones a well-meaning "optimisation"
 *  on one side would silently bring back. */
const CASES: { text: string; keywords: string[] }[] = [
  { text: "We use Python and FastAPI with Postgres on AWS.", keywords: KEYWORDS },
  { text: "Deep C++ experience; some node.js. Kubernetes a plus.", keywords: KEYWORDS },
  { text: "A marketing role with no engineering content whatsoever.", keywords: KEYWORDS },
  { text: "PYTHON PYTHON PYTHON", keywords: KEYWORDS },
  { text: "postgresql, postgres, psql", keywords: ["PostgreSQL", "Postgres"] },
  { text: "anything", keywords: [] },
  { text: "", keywords: KEYWORDS },
  { text: "python", keywords: ["Python", "  ", "AWS"] },
  // The posting that scored 60% under substring matching while naming none of
  // these: Go from Django, R from career, C from Reach.
  {
    text: "We are a Django shop. Great colleagues, good salary, career growth. Reach out!",
    keywords: ["Go", "R", "C", "Java", "React"],
  },
  // Prefix collisions between real technologies.
  { text: "JavaScript and TypeScript throughout", keywords: ["Java", "Script", "TypeScript"] },
  // Sentence punctuation: `.` is inside the token pattern, so these arrive as
  // `python.` and `node.js.` and must still match.
  { text: "The stack is Python. Ships with Node.js.", keywords: ["Python", "Node.js"] },
  // `next` is an ordinary English word and must not satisfy Next.js.
  { text: "the next candidate we hire", keywords: ["Next.js"] },
  { text: "built on Next.js and Vue.js", keywords: ["Next.js", "Vue"] },
  // Aliases, in both directions.
  { text: "k8s, golang and C# on .NET", keywords: ["Kubernetes", "Go", "C#", ".NET"] },
  // Multi-word keywords match as a contiguous phrase, not as loose words.
  {
    text: "event-driven architecture at scale",
    keywords: ["Event-driven architecture", "distributed systems"],
  },
  {
    text: "an architecture that is event driven by design",
    keywords: ["Event-driven architecture"],
  },
];

function demo() {
  // 1. The threshold has to be the same number on both sides, or the page
  //    calls a cut weak that the server is happy with, or the reverse.
  // From src/lib/: three levels up is the repo root.
  const haveBackend = PYTHON !== undefined;

  if (haveBackend) {
    // Read the number out of the backend rather than trusting a comment: this
    // is the one constant that has to be identical in two languages, and the
    // failure mode if it drifts is a page confidently contradicting the
    // server about whether a posting is worth cutting.
    const tailor = readFileSync(fromHere("../../../backend/routers/tailor.py"), "utf8");
    const declared = tailor.match(/^WEAK_MATCH_THRESHOLD\s*=\s*([\d.]+)/m);
    ok(declared !== null, "could not find WEAK_MATCH_THRESHOLD in routers/tailor.py");
    if (declared) {
      ok(
        Number(declared[1]) === WEAK_MATCH_THRESHOLD,
        `threshold drift: backend ${declared[1]}, frontend ${WEAK_MATCH_THRESHOLD}`
      );
    }
  }

  // 2. Every fixture must agree with the Python implementation.
  if (PYTHON !== undefined) {
    const program = `
import json, sys
sys.path.insert(0, "backend")
from services.matching import keyword_overlap_score
cases = json.loads(sys.argv[1])
print(json.dumps([keyword_overlap_score(c["text"], c["keywords"]) for c in cases]))
`;
    const out = execFileSync(
      PYTHON,
      ["-c", program, JSON.stringify(CASES)],
      { cwd: fromHere("../../.."), encoding: "utf8", env: { ...process.env, PYTHONPATH: "" } }
    );
    const expected = JSON.parse(out) as number[];
    CASES.forEach((testCase, i) => {
      const mine = matchAgainst(testCase.text, testCase.keywords).score;
      ok(
        Math.abs(mine - expected[i]) < 1e-9,
        `case ${i} disagrees with the backend: browser ${mine}, python ${expected[i]} - ` +
          `text ${JSON.stringify(testCase.text.slice(0, 40))}`
      );
    });
  }

  // 3. Behaviour the UI depends on, checked regardless of the backend.
  const rich = matchAgainst(CASES[0].text, KEYWORDS);
  ok(rich.hits.includes("Python"), "an exact term should hit");
  // 'Postgres' DOES satisfy 'PostgreSQL', and that is the point of ALIASES.
  // This assertion used to say the opposite, back when matching was substring
  // based and the pair happened not to match in that direction. The alias map
  // makes the equivalence deliberate and readable instead of accidental.
  ok(rich.hits.includes("PostgreSQL"), "'Postgres' must satisfy 'PostgreSQL' via the alias map");
  ok(rich.misses.includes("Kubernetes"), "an absent term should be reported as not mentioned");
  ok(rich.hits.length + rich.misses.length === KEYWORDS.length, "every term is accounted for");

  const punctuated = matchAgainst(CASES[1].text, KEYWORDS);
  ok(punctuated.hits.includes("C++"), "'c++' must survive tokenisation");
  ok(punctuated.hits.includes("node.js"), "'node.js' must survive tokenisation");

  // --- The false positives this matcher exists to prevent -----------------
  const noise = matchAgainst(CASES[8].text, CASES[8].keywords);
  ok(
    noise.hits.length === 0,
    `a posting naming none of these must match none; got ${JSON.stringify(noise.hits)}`
  );
  ok(matchAgainst("JavaScript everywhere", ["Java"]).hits.length === 0, "'Java' must not match 'JavaScript'");
  ok(matchAgainst("a career in commerce", ["C", "R"]).hits.length === 0, "single letters must not match inside words");
  ok(matchAgainst("strong R and SQL", ["R"]).hits.includes("R"), "a one-letter language still matches itself");
  ok(matchAgainst("the next candidate", ["Next.js"]).hits.length === 0, "'next' must not satisfy 'Next.js'");

  // Phrases are contiguous runs, not bags of words.
  ok(
    matchAgainst("event-driven architecture", ["Event-driven architecture"]).hits.length === 1,
    "a multi-word keyword should match as a phrase"
  );
  ok(
    matchAgainst("architecture that is event driven", ["event architecture"]).hits.length === 0,
    "words present but not adjacent must not match a phrase"
  );

  ok(matchAgainst("anything", []).score === 0, "no keywords means no score, not a divide by zero");
  ok(matchAgainst("", KEYWORDS).score === 0, "empty text scores zero");

  // A blank profile entry DOES count against the score, because that is what
  // services/matching.py does: it skips the empty term when counting hits and
  // still divides by the full list. This assertion pins the quirk deliberately
  // — the cross-check above caught the browser being "more correct" than the
  // server, which would have put a number on screen the backend disagreed
  // with. One in three, not one in two.
  const blank = matchAgainst("python", ["Python", "  ", "AWS"]);
  ok(
    Math.abs(blank.score - 1 / 3) < 1e-9,
    `a blank keyword must still count in the denominator, matching the backend; got ${blank.score}`
  );

  ok(WEAK_MATCH_THRESHOLD === 0.15, "the weak-match threshold moved without the backend");

  if (failed) {
    console.error(`match: ${failed} assertion(s) failed`);
    process.exitCode = 1;
  } else {
    console.log(
      haveBackend
        ? `match: browser scoring agrees with services/matching.py across ${CASES.length} fixtures`
        : `match: scoring behaviour pinned (backend absent, cross-check skipped)`
    );
  }
}

demo();
