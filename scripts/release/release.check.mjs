// Runnable check for the release scripts: node scripts/release/release.check.mjs
import assert from 'node:assert/strict'
import { bumpFor, bumpVersion, parseCommit } from './conventional.mjs'
import { planRelease } from './next-version.mjs'
import { MARKER_NAMES, addRelease, emptyReleases, renderBlock, renderReadme, replaceBlock } from './release-docs.mjs'
import { parseArgs } from './render-release-docs.mjs'

const commit = (subject, body = '') => ({ subject, body })
const DIGESTS = { backend: `sha256:${'a'.repeat(64)}`, frontend: `sha256:${'b'.repeat(64)}` }
const NONE = { backend: 'none', frontend: 'none' }
const release = (version, digests, commits = [commit('fix: a')]) => ({ version, date: '2026-01-02', digests, commits })

// Commit types decide the version; the highest bump wins.
assert.equal(bumpFor([commit('docs: x'), commit('ci: y'), commit('Plain sentence')]), null)
assert.equal(bumpFor([commit('fix: x'), commit('feat(cabinet): y')]), 'minor')
assert.equal(bumpFor([commit('perf: x')]), 'patch')
assert.equal(bumpFor([commit('feat!: x')]), 'major')
assert.equal(bumpFor([commit('fix: x', 'BREAKING CHANGE: y')]), 'major')
assert.equal(bumpFor([commit('chore(release): v9.0.0')]), null)
assert.equal(bumpVersion('1.9.3', 'minor'), '1.10.0')
assert.equal(bumpVersion('1.9.3', null), null)
assert.deepEqual(parseCommit('feat(rough): add search'), { type: 'feat', scope: 'rough', breaking: false, description: 'add search' })

// No tag yet: the first release is 1.0.0. After that, only releasing types count.
assert.equal(planRelease(null, [commit('Plain sentence')]).next, '1.0.0')
assert.equal(planRelease('v1.2.3', [commit('docs: x')]).next, null)
assert.equal(planRelease('v1.2.3', [commit('fix: x')]).next, '1.2.4')

// Bad input is refused rather than published.
const empty = emptyReleases()
assert.throws(() => addRelease(empty, release('1.0', NONE)), /Invalid version/)
assert.throws(() => addRelease(empty, release('1.0.0', { ...DIGESTS, frontend: 'none' })), /Invalid frontend digest/)
const first = addRelease(empty, release('1.0.0', DIGESTS))
assert.throws(() => addRelease(first, release('1.0.0', DIGESTS)), /already exists/)
assert.equal(empty.releases.length, 0, 'addRelease must not change its input')

// A release without images never advertises one that does not exist.
const imageless = addRelease(empty, release('1.0.0', NONE))
assert.match(renderBlock('DOCKER-IMAGE', imageless), /No images are published yet/)
assert.doesNotMatch(renderBlock('DOCKER-IMAGE', imageless), /docker pull/)
const mixed = addRelease(first, release('1.0.1', NONE))
assert.match(renderBlock('DOCKER-IMAGE', mixed), /facet-backend:1\.0\.0/)
assert.match(renderBlock('RELEASE-HISTORY', mixed), /v1\.0\.1.*\(latest\).*\| No \|/)

// A commit subject cannot close a README marker or add a link.
const hostile = addRelease(empty, release('1.0.0', NONE, [commit('feat: x <!-- WHATS-NEW:END --> [y](http://z)')]))
assert.doesNotMatch(renderBlock('WHATS-NEW', hostile), /<!--|\]\(/)

const page = MARKER_NAMES.map((name) => `<!-- ${name}:START -->\nold\n<!-- ${name}:END -->`).join('\nkept\n')
const rendered = renderReadme(page, mixed)
assert.equal(rendered.match(/^kept$/gm).length, MARKER_NAMES.length - 1)
assert.doesNotMatch(rendered, /^old$/m)
assert.equal(renderReadme(rendered, mixed), rendered, 'rendering twice changes nothing')
assert.throws(() => replaceBlock('no markers', 'WHATS-NEW', 'x'), /Missing marker pair/)

assert.throws(() => parseArgs(['--write', '--check']), /not both/)
assert.throws(() => parseArgs(['--add-release', '1.0.0']), /needs --date/)
console.log('release scripts: all checks passed')
