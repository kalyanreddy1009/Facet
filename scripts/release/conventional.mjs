const SUBJECT = /^(?<type>[a-zA-Z]+)(?:\((?<scope>[^)]*)\))?(?<bang>!)?:\s*(?<description>.+)$/
const BREAKING_FOOTER = /^BREAKING[ -]CHANGE:/m

export function isReleaseCommit(subject) {
  return /^chore\(release\):/.test(subject ?? '')
}

export function parseCommit(subject, body = '') {
  const match = SUBJECT.exec((subject ?? '').trim())
  const breakingFooter = BREAKING_FOOTER.test(body ?? '')
  if (!match) return { type: null, scope: null, breaking: breakingFooter, description: (subject ?? '').trim() }
  const { type, scope, bang, description } = match.groups
  return {
    type: type.toLowerCase(),
    scope: scope || null,
    breaking: Boolean(bang) || breakingFooter,
    description: description.trim(),
  }
}

export function bumpFor(commits) {
  let bump = null
  for (const commit of commits) {
    if (isReleaseCommit(commit.subject)) continue
    const parsed = parseCommit(commit.subject, commit.body)
    if (parsed.breaking) return 'major'
    if (parsed.type === 'feat') bump = 'minor'
    else if ((parsed.type === 'fix' || parsed.type === 'perf') && bump === null) bump = 'patch'
  }
  return bump
}

export function bumpVersion(current, bump) {
  if (current === null) return '1.0.0'
  if (bump === null) return null
  const [major, minor, patch] = current.split('.').map(Number)
  if (bump === 'major') return `${major + 1}.0.0`
  if (bump === 'minor') return `${major}.${minor + 1}.0`
  return `${major}.${minor}.${patch + 1}`
}
