## Claude Code Starter v6.4.1

The installer gives existing projects control over which framework files and session rules they adopt. A migration policy records the project profile, repository access, canonical document paths and selected files. Preview with `--mode migrate --adopt /path/to/policy.json --dry-run`. Applying the plan saves that policy for future runs.

`/start` and `/finish` follow the configured document paths. The fresh-project template registers a single `PostCompact` recovery reminder. Use `/save-dialog` to save a session explicitly. Installation and migration changes have a guarded rollback.

For a first install, put the release's `init-project.sh` in an empty folder and run:

```bash
bash init-project.sh --mode init --type code --name "My First Project"
```

The release includes the installer, framework payload, SHA-256 checksums and versioned notes. [Installation and migration guide](https://github.com/alexeykrol/claude-code-starter/blob/v6.4.1/README.md)
