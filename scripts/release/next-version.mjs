import { appendFileSync } from 'node:fs'
import { pathToFileURL } from 'node:url'
import { bumpFor, bumpVersion, isReleaseCommit } from './conventional.mjs'
import { commitsInRange, latestTag } from './git-history.mjs'

export function planRelease(tag, commits) {
  const relevant = commits.filter((commit) => !isReleaseCommit(commit.subject))
  const current = tag ? tag.replace(/^v/, '') : null
  if (current === null) {
    return { current, next: relevant.length > 0 ? '1.0.0' : null, bump: relevant.length > 0 ? 'major' : null, commits: relevant }
  }
  const bump = bumpFor(relevant)
  return { current, next: bumpVersion(current, bump), bump, commits: relevant }
}

function main() {
  const tag = latestTag()
  const commits = commitsInRange(tag ? `${tag}..HEAD` : 'HEAD')
  const plan = planRelease(tag, commits)
  process.stdout.write(`${JSON.stringify(plan)}\n`)
  if (process.env.GITHUB_OUTPUT) {
    appendFileSync(process.env.GITHUB_OUTPUT, `next=${plan.next ?? ''}\nbump=${plan.bump ?? ''}\ncurrent=${plan.current ?? ''}\n`)
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) main()
