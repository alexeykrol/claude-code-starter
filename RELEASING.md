# Releasing Claude Code Starter

This file is the maintainer playbook for shipping a GitHub Release.

## Release Assets

Every release should publish:
- `init-project.sh`
- `framework.tar.gz`
- `checksums.txt`
- `RELEASE_NOTES.md`

## What Is Scripted

Already automated:
- release input validation
- asset build
- checksum generation
- copying versioned release notes into the release bundle

Still manual:
- creating the Git tag if needed
- creating the GitHub Release
- attaching built assets
- publishing the release

## Validate

```bash
scripts/validate-release.sh
```

This checks:
- required files exist
- bash scripts parse
- the README heading, badges and release URLs match the launcher version
- the transaction engine and global setup match the launcher version
- `CHANGELOG.md` and both release notes files contain the current version

## Build

```bash
scripts/build-release.sh
```

Or explicitly:

```bash
scripts/build-release.sh 6.4.2
```

Output:

```text
dist-release/<version>/
  init-project.sh
  framework.tar.gz
  checksums.txt
  RELEASE_NOTES.md
```

## Test the candidate

Run the fixture suites from the source checkout before building:

```bash
python3 -m unittest discover -s tests
bash tests/test-content-install.sh
```

Use the extracted `framework.tar.gz` as the installer template for tests in disposable projects. To test the packaged payload, point the same transaction suite at its extracted directory:

```bash
STARTER_TEST_PACKAGE=/path/to/claude-code-starter python3 -m unittest discover -s tests -p test_migration_transactions.py
```

Run the transaction tests from a checkout with full Git history so the legacy asset and rollback tests can read their pinned fixtures.

## Publish Checklist

1. Ensure `main` is clean.
2. **Refresh descriptive docs** so they don't drift behind the code:
   - `README.md` — exact title, badges, release and installer URLs, "Что устанавливается в проект", links to current release notes
   - `RELEASING.md` — current version examples
   - `templates/global/CLAUDE.addendum.md` — new global rules / skills / methodology
   - `CHANGELOG.md` — entry for the new version
   `scripts/validate-release.sh` checks that the advertised version matches the launcher.
3. Run `scripts/validate-release.sh`.
4. Run `scripts/build-release.sh`.
5. Review `dist-release/<version>/RELEASE_NOTES.md`.
6. Create tag `v<version>` if it does not already exist.
7. Create GitHub Release from `v<version>`.
8. Use the versioned release body. [Version 6.4.2](release-notes/GITHUB_RELEASE_v6.4.2.md)
9. Upload:
   - `dist-release/<version>/init-project.sh`
   - `dist-release/<version>/framework.tar.gz`
   - `dist-release/<version>/checksums.txt`
   - `dist-release/<version>/RELEASE_NOTES.md`
10. Download the four published assets and check them with `shasum -a 256 -c checksums.txt`. Run the downloaded launcher in an empty project directory without `--template` and check for `Downloaded release payload` in the output.

## Asset Roles

### `init-project.sh`

The public single-file installer.

### `framework.tar.gz`

The payload archive for standalone installs. It must contain one top-level folder named `claude-code-starter/` and include:
- `.claude/` — rules, skills, agents, hooks, dialogs/, architecture and invariants templates
- `scripts/` — `init-project.sh`, `migrate.sh`, `save-dialogs.sh`, `install-global.sh`, `framework-state-mode.sh`, `switch-repo-access.sh`, `lib/`
- `templates/` — `content/`, `global/`, `methodology/`
- `CLAUDE.md`
- `manifest.md`
- `.gitignore`
- `README.md`
- `CHANGELOG.md`
- `release-notes/` — both notes for this version

### `checksums.txt`

SHA-256 checksums for release verification.

### `RELEASE_NOTES.md`

The versioned note that ships with the assets.
