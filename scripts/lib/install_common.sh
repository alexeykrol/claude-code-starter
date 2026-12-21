#!/bin/bash
# Claude Code Starter — Shared local project entrypoint
# Version: 6.4.2

project_install() {
    local mode="$1"
    shift
    if ! command -v python3 >/dev/null 2>&1 || ! python3 -IBc \
        'import sys; sys.exit(sys.version_info < (3, 8))'; then
        printf '%s\n' 'Claude Code Starter requires Python 3.8 or later.' >&2
        return 1
    fi
    exec python3 -B "$SCRIPT_DIR/lib/project_transaction.py" --mode "$mode" "$@"
}
