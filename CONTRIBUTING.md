# Contributing to Facet

Please open an issue before large changes. The product boundaries in
[README.md](README.md) (no scraping, no auto-submit, no telemetry, nothing
claimed that the Stone does not support) are design, not gaps to fill.

## Commits

Use [Conventional Commits](https://www.conventionalcommits.org/): `<type>(<scope>): <description>`.
The type decides the released version, so choose it honestly.

- `feat` releases a minor version; `fix` and `perf` release a patch.
- Add `!` after the type or a `BREAKING CHANGE:` footer for a major release.
- `docs`, `test`, `ci`, `chore`, `refactor`, `style` and `build` do not release.

Sign off every commit (`git commit -s`) to certify the Developer Certificate of
Origin. Contributions are accepted under the project's licence,
[AGPL-3.0-only](LICENSE). [docs/RELEASING.md](docs/RELEASING.md) covers the release flow.

## Before opening a pull request

```bash
cd backend && .venv/bin/python scripts/check_all.py
cd frontend && npm run check && npx tsc --noEmit && npx eslint src scripts && npm run build
node extension/check.mjs
node scripts/check-workflow.mjs && node scripts/release/release.check.mjs && node scripts/check-docs.mjs
```

There is no test framework. New logic leaves one runnable check in the style of
the module beside it.
