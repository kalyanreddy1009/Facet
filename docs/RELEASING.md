# Releasing Facet

Releases are automatic. Every push to `main` runs `.github/workflows/release.yml`:

1. **Quality** runs `.github/workflows/quality.yml`: every backend suite, the
   frontend checks and build, a dependency audit, the extension check, and both
   container images built and started together. Pull requests run the same file.
2. **Plan** works out the version from every commit since the latest `vX.Y.Z` tag.
   With nothing to release, the run ends there.
3. **Publish** builds and pushes both images, tags the tested commit, creates the
   GitHub Release, then updates the release sections of `README.md` and
   `docs/releases.json` and commits them as `chore(release): vX.Y.Z [skip ci]`.

## Commit types and version bumps

| Commit | Bump |
| --- | --- |
| `type!:` subject, or a `BREAKING CHANGE:` footer | major |
| `feat` | minor |
| `fix`, `perf` | patch |
| anything else | no release |

The highest bump wins. With no tag yet, the first release is **v1.0.0**.
Preview locally with `node scripts/release/next-version.mjs`.

## Container images

`docker.io/kalyanreddy1009/facet-backend` and `docker.io/kalyanreddy1009/facet-frontend`,
for `linux/amd64` and `linux/arm64`, tagged `X.Y.Z`, `X.Y`, `X`, `latest` and `sha-<short commit>`.

They need two repository secrets, `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN`
(Settings, Secrets and variables, Actions). Without both, the release still
happens and the run shows a warning that it has no images.

The images hold no user data: `.dockerignore` keeps `data/` and `workspace/` out.

## Generated text

The text between `<!-- NAME:START -->` and `<!-- NAME:END -->` in `README.md`
comes from `docs/releases.json`. Do not edit either by hand. `CHANGELOG.md` is
written by hand and the workflow never touches it.

- Regenerate: `node scripts/release/render-release-docs.mjs --write`
- Check: `node scripts/release/render-release-docs.mjs --check`

## When a publish fails

- **Before the tag:** fix the cause and re-run the workflow. Image tags are
  overwritten by a build of the same commit.
- **After the tag:** that version is used up, and re-running the job fails at the
  tag step. If the GitHub Release is missing, create it with
  `gh release create vX.Y.Z --generate-notes --verify-tag`. If the docs commit is
  missing, add the entry on an up-to-date `main` and push it. Use `none` for both
  digests when the release has no images:

  ```bash
  node scripts/release/render-release-docs.mjs --add-release X.Y.Z --date YYYY-MM-DD \
    --backend-digest none --frontend-digest none --notes-from vPREVIOUS..vX.Y.Z --write
  ```
- Branch protection on `main` must let the github-actions bot push, or the docs
  commit fails. The tag and release are already published by then.
- Never move or reuse a published tag. Ship a new fix instead.

A release does not deploy anything. A hosted server is updated by hand:
[runbook.md](runbook.md).
