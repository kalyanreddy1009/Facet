import { execFileSync } from 'node:child_process'

const RECORD = '\u001e'
const FIELD = '\u001f'

function git(args) {
  return execFileSync('git', args, { encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 })
}

export function latestTag() {
  const tags = git(['tag', '--merged', 'HEAD']).split('\n').map((t) => t.trim()).filter((t) => /^v?\d+\.\d+\.\d+$/.test(t))
  const key = (tag) => tag.replace(/^v/, '').split('.').map(Number)
  tags.sort((a, b) => {
    const [x, y] = [key(a), key(b)]
    return x[0] - y[0] || x[1] - y[1] || x[2] - y[2]
  })
  return tags.at(-1) ?? null
}

// range example: "v1.0.0..HEAD", or "HEAD" for all history.
export function commitsInRange(range) {
  const out = git(['log', `--format=%H${FIELD}%s${FIELD}%b${RECORD}`, range])
  return out
    .split(RECORD)
    .map((record) => record.replace(/^\n/, ''))
    .filter((record) => record.length > 0)
    .map((record) => {
      const [hash, subject, body = ''] = record.split(FIELD)
      return { hash, subject, body: body.trim() }
    })
}
