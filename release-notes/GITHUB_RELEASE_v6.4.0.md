# Claude Code Starter v6.4.0

Use a short project entry, read detailed rules as needed, and carry current facts forward with the existing `/start` and `/finish` skills. Project memory retains the same documentation layout for code, content and hybrid work.

For an existing project, run `bash init-project.sh --mode migrate --dry-run` from its root to review file changes and conflicts before migration. The default `PostCompact` hook emits a pointer to the project snapshot. Run `/start` to recover the relevant project context in the session.

See the versioned release notes and the README exercise for first-time installation and rollback.
