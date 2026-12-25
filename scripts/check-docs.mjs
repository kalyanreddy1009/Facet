// Every relative link in the main documents must point at a file that exists.
import { existsSync, readFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const DOCS = [
  'README.md', 'OVERVIEW.md', 'CONTEXT.md', 'CLAUDE.md', 'CONTRIBUTING.md', 'deploy/README.md', 'extension/README.md',
  'docs/setup.md', 'docs/runbook.md', 'docs/RELEASING.md', '.github/pull_request_template.md',
]
const LINK = /\]\(([^)\s#]+)(?:#[^)]*)?\)|(?:src|srcset|href)="([^"#]+)"/g

const broken = DOCS.flatMap((doc) => {
  const path = join(ROOT, doc)
  if (!existsSync(path)) return [`missing document: ${doc}`]
  return [...readFileSync(path, 'utf8').matchAll(LINK)]
    .map((match) => match[1] ?? match[2])
    .filter((target) => !/^[a-z][a-z0-9+.-]*:/i.test(target))
    .filter((target) => !existsSync(join(dirname(path), decodeURIComponent(target))))
    .map((target) => `${doc} -> ${target}`)
})

if (broken.length > 0) {
  console.error(`Broken documentation links (${broken.length}):\n- ${broken.join('\n- ')}`)
  process.exit(1)
}
console.log(`docs: every relative link resolves in ${DOCS.length} documents`)
