import { isReleaseCommit, parseCommit } from './conventional.mjs'

// Must match BACKEND_IMAGE and FRONTEND_IMAGE in .github/workflows/release.yml.
export const IMAGES = {
  backend: 'docker.io/kalyanreddy1009/facet-backend',
  frontend: 'docker.io/kalyanreddy1009/facet-frontend',
}
export const GITHUB_URL = 'https://github.com/kalyanreddy1009/Facet'
export const PLATFORMS = 'linux/amd64, linux/arm64'
export const MARKER_NAMES = ['RELEASE-BANNER', 'WHATS-NEW', 'DOCKER-IMAGE', 'RELEASE-HISTORY']
export const HISTORY_ROWS = 9
const PENDING = 'Release pending: v1.0.0 will be the first release.'
const DIGEST = /^sha256:[0-9a-f]{64}$/
const GROUPS = [
  ['breaking', 'Breaking changes'],
  ['features', 'Features'],
  ['fixes', 'Fixes'],
  ['performance', 'Performance'],
]

export function emptyReleases() {
  return { schemaVersion: 1, images: IMAGES, releases: [] }
}

// Commit subjects are contributor-controlled: drop HTML and markdown-link syntax so they can
// neither inject README markers nor render markup on GitHub.
export function sanitizeHighlight(text) {
  return text.replace(/[<>[\]`]/g, '').replace(/\s+/g, ' ').trim()
}

export function buildHighlights(commits) {
  const highlights = { breaking: [], features: [], fixes: [], performance: [] }
  for (const commit of commits) {
    if (isReleaseCommit(commit.subject)) continue
    const parsed = parseCommit(commit.subject, commit.body)
    const text = sanitizeHighlight(parsed.scope ? `${parsed.scope}: ${parsed.description}` : parsed.description)
    if (parsed.breaking) highlights.breaking.push(text)
    if (parsed.type === 'feat') highlights.features.push(text)
    else if (parsed.type === 'fix') highlights.fixes.push(text)
    else if (parsed.type === 'perf') highlights.performance.push(text)
  }
  return highlights
}

// `digests` is null for a release made without Docker Hub secrets. Half a pair
// is refused: the two images are only useful together.
function readDigests({ backend, frontend }) {
  if (backend === 'none' && frontend === 'none') return null
  for (const [name, digest] of Object.entries({ backend, frontend })) {
    if (!DIGEST.test(digest)) throw new Error(`Invalid ${name} digest: ${digest}`)
  }
  return { backend, frontend }
}

export function addRelease(data, { version, date, digests, commits }) {
  if (!/^\d+\.\d+\.\d+$/.test(version)) throw new Error(`Invalid version: ${version}`)
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) throw new Error(`Invalid date: ${date}`)
  if (data.releases.some((release) => release.version === version)) throw new Error(`Release ${version} already exists`)
  const entry = {
    version,
    date,
    digests: readDigests(digests),
    highlights: buildHighlights(commits),
    commitCount: commits.filter((commit) => !isReleaseCommit(commit.subject)).length,
  }
  return { ...data, releases: [entry, ...data.releases] }
}

// "43 features · 61 fixes · 5 performance": readable in a table cell, empty groups omitted.
export const summarizeHighlights = (release) =>
  GROUPS.filter(([key]) => release.highlights[key].length > 0)
    .map(([key, title]) => `${release.highlights[key].length} ${title.toLowerCase()}`)
    .join(' · ') || 'Maintenance'
function highlightLines(release, heading) {
  const lines = []
  for (const [key, label] of GROUPS) {
    const items = release.highlights[key]
    if (items.length === 0) continue
    lines.push(`${heading} ${label}`, '', ...items.map((item) => `- ${item}`), '')
  }
  if (lines.length === 0) lines.push('No user-facing changes were recorded for this release.', '')
  return lines
}

function banner(data) {
  const latest = data.releases[0]
  const badge = `[![Release workflow](${GITHUB_URL}/actions/workflows/release.yml/badge.svg)](${GITHUB_URL}/actions/workflows/release.yml)`
  const headline = latest
    ? `**Latest release: [v${latest.version}](${GITHUB_URL}/releases/tag/v${latest.version})** (${latest.date})`
    : `**${PENDING}**`
  return [headline, '', badge]
}

function whatsNew(data) {
  const latest = data.releases[0]
  if (!latest) return [PENDING]
  return [`### v${latest.version}`, '', ...highlightLines(latest, '####')].slice(0, -1)
}

function history(data) {
  if (data.releases.length === 0) return [PENDING]
  const rows = data.releases.slice(0, HISTORY_ROWS).map((release, index) => {
    const label = `[v${release.version}](${GITHUB_URL}/releases/tag/v${release.version})`
    return `| ${index === 0 ? `${label} (latest)` : label} | ${release.date} | ${release.digests ? 'Yes' : 'No'} | ${summarizeHighlights(release)} |`
  })
  return ['| Version | Date | Images | Highlights |', '| --- | --- | --- | --- |', ...rows]
}

function dockerImage(data) {
  // The newest release that has images, which may not be the newest release.
  const release = data.releases.find((candidate) => candidate.digests)
  if (!release) return ['No images are published yet. Build both from this repository with `docker compose up --build`.']
  return [
    '```sh',
    ...Object.values(IMAGES).map((image) => `docker pull ${image}:${release.version}`),
    '```',
    '',
    ...Object.entries(release.digests).map(([name, digest]) => `- ${name === 'backend' ? 'Backend' : 'Frontend'} digest: \`${digest}\``),
    `- Platforms: ${PLATFORMS}`,
    '',
    'The frontend image expects the backend at `http://backend:8000`, the service name in `docker-compose.yml`.',
  ]
}

const RENDERERS = {
  'RELEASE-BANNER': banner,
  'WHATS-NEW': whatsNew,
  'DOCKER-IMAGE': dockerImage,
  'RELEASE-HISTORY': history,
}

export function renderBlock(name, data) {
  return RENDERERS[name](data).join('\n')
}

export function replaceBlock(text, name, content) {
  const start = `<!-- ${name}:START -->`
  const end = `<!-- ${name}:END -->`
  const startIndex = text.indexOf(start)
  const endIndex = text.indexOf(end)
  if (startIndex === -1 || endIndex === -1 || endIndex < startIndex) {
    throw new Error(`Missing marker pair ${start} ... ${end}; add it to the file before rendering`)
  }
  return `${text.slice(0, startIndex + start.length)}\n${content}\n${text.slice(endIndex)}`
}

export function renderReadme(text, data) {
  return MARKER_NAMES.reduce((current, name) => replaceBlock(current, name, renderBlock(name, data)), text)
}
