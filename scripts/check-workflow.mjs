// Static contract for the two workflows. Text checks only, so it needs no packages.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { IMAGES } from './release/release-docs.mjs'

const read = (name) => readFileSync(new URL(`../.github/workflows/${name}`, import.meta.url), 'utf8').replaceAll('\r\n', '\n')
const quality = read('quality.yml')
const release = read('release.yml')
const count = (text, pattern) => (text.match(pattern) ?? []).length

// Resolved through the GitHub API on 2026-12-25. A tag can be moved; a commit cannot.
const PINS = {
  'actions/checkout': '3d3c42e5aac5ba805825da76410c181273ba90b1', // v7.0.1
  'actions/setup-node': '8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce', // v7.2.0
  'actions/setup-python': '6d4fd22b20465ccc0f7354476588e8df7c9ca0e0', // v7.1.0
  'docker/setup-qemu-action': '99012661954931238ded8c8b007157a8430204e1', // v4.4.0
  'docker/setup-buildx-action': 'f87e5991a6d7451dcb8d9637bfbc97413f497069', // v4.4.1
  'docker/login-action': '8aa5831fb8d48d8f76594c7ddde61ae58019f550', // v4.8.0
  'docker/build-push-action': 'c3c9e263c25d99ce0380d002d59b67737d91b0dc', // v7.4.0
}
for (const [, action] of `${quality}\n${release}`.matchAll(/^\s*(?:- )?uses:\s*(\S+)/gm)) {
  if (action === './.github/workflows/quality.yml') continue
  const [name, sha] = action.split('@')
  assert.equal(PINS[name], sha, `unapproved action or pin: ${action}`)
}

// The quality gate runs code from pull requests, so it gets nothing worth stealing.
assert.doesNotMatch(quality, /secrets\.|pull_request_target|contents: write/, 'quality.yml must stay read-only and secret-free')
assert.match(quality, /^permissions:\n {2}contents: read$/m)
assert.equal(count(quality, /persist-credentials: false/g), count(quality, /actions\/checkout@/g), 'checkouts must not keep credentials')
for (const command of ['check_all.py --no-skips', 'npm run check', 'npx tsc --noEmit', 'npx eslint src scripts', 'npm run build', 'npm audit --omit=dev', 'node extension/check.mjs', 'docker compose up --build']) {
  assert(quality.includes(command), `quality.yml no longer runs: ${command}`)
}

// Only the publish job may write, only from main, and only after the gate.
assert.match(release, /^permissions:\n {2}contents: read$/m)
assert.equal(count(release, /contents: write/g), 1, 'one job may write')
assert.match(release, /needs: quality/)
assert.match(release, /if: github\.ref == 'refs\/heads\/main' && needs\.plan\.outputs\.next != ''/)
assert.match(release, /cancel-in-progress: false/)
const order = ['Tag the release', 'Create GitHub Release', 'Update release docs', 'Commit release docs'].map((name) => release.indexOf(`- name: ${name}\n`))
assert(order.every((at, index) => at > (order[index - 1] ?? 0)), 'the release must exist before the docs commit, which can fail')
assert.match(release, /git checkout -B main origin\/main/, 'docs must be rendered on the current main')
assert(release.includes(`BACKEND_IMAGE: ${IMAGES.backend}\n`) && release.includes(`FRONTEND_IMAGE: ${IMAGES.frontend}\n`), 'image names differ from release-docs.mjs')
assert.doesNotMatch(`${quality}\n${release}`, /\becho\b[^\n]*\$\{\{\s*secrets\./, 'never print a secret')

console.log('workflows: pins, permissions, gates and image names hold')
