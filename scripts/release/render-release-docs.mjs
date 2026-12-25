import { readFile, writeFile } from 'node:fs/promises'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { commitsInRange } from './git-history.mjs'
import { addRelease, emptyReleases, renderReadme } from './release-docs.mjs'

const root = (path) => fileURLToPath(new URL(`../../${path}`, import.meta.url))

export function parseArgs(argv) {
  const options = { write: false, check: false, readme: root('README.md'), releases: root('docs/releases.json') }
  const valued = { '--add-release': 'addRelease', '--date': 'date', '--backend-digest': 'backendDigest', '--frontend-digest': 'frontendDigest', '--notes-from': 'notesFrom', '--readme': 'readme', '--releases': 'releases' }
  for (let index = 0; index < argv.length; index++) {
    const arg = argv[index]
    if (arg === '--write') options.write = true
    else if (arg === '--check') options.check = true
    else if (valued[arg]) {
      const value = argv[++index]
      if (value === undefined || value.startsWith('--')) throw new Error(`${arg} needs a value`)
      options[valued[arg]] = value
    } else throw new Error(`Unknown argument: ${arg}`)
  }
  if (options.write && options.check) throw new Error('Use either --write or --check, not both')
  if (options.addRelease && !(options.date && options.backendDigest && options.frontendDigest && options.notesFrom)) {
    throw new Error('--add-release needs --date, --backend-digest, --frontend-digest and --notes-from')
  }
  return options
}

async function readOptional(path) {
  try {
    return await readFile(path, 'utf8')
  } catch (error) {
    if (error.code === 'ENOENT') return null
    throw error
  }
}

async function loadReleases(path) {
  const text = await readOptional(path)
  if (text === null) return emptyReleases()
  const data = JSON.parse(text)
  if (data.schemaVersion !== 1 || !Array.isArray(data.releases)) throw new Error(`${path} is not a schemaVersion 1 releases file`)
  return data
}

export async function run(argv) {
  const options = parseArgs(argv)
  let data = await loadReleases(options.releases)
  if (options.addRelease) {
    data = addRelease(data, {
      version: options.addRelease,
      date: options.date,
      digests: { backend: options.backendDigest, frontend: options.frontendDigest },
      commits: commitsInRange(options.notesFrom),
    })
    await writeFile(options.releases, `${JSON.stringify(data, null, 2)}\n`)
  }
  const readme = await readFile(options.readme, 'utf8')
  const outputs = [
    [options.readme, renderReadme(readme, data), readme],
  ]
  const releasesText = `${JSON.stringify(data, null, 2)}\n`
  if (options.check) {
    // Windows checkouts may convert LF to CRLF; line endings are not content, so compare without them.
    const sameText = (left, right) => left !== null && right !== null && left.replaceAll('\r\n', '\n') === right.replaceAll('\r\n', '\n')
    const stale = outputs.filter(([, next, current]) => !sameText(next, current)).map(([path]) => path)
    if (!sameText(await readOptional(options.releases), releasesText)) stale.push(options.releases)
    if (stale.length > 0) {
      console.error(`Stale generated release docs: ${stale.join(', ')}. Run: node scripts/release/render-release-docs.mjs --write`)
      return 1
    }
    console.log('Release docs are up to date.')
    return 0
  }
  if (options.write) {
    await writeFile(options.releases, releasesText)
    for (const [path, next] of outputs) await writeFile(path, next)
    console.log(`Rendered release docs (${data.releases.length} releases).`)
  }
  return 0
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  run(process.argv.slice(2)).then((code) => { process.exitCode = code }, (error) => {
    console.error(`Release docs failed: ${error.message}`)
    process.exitCode = 1
  })
}
