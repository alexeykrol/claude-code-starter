#!/bin/bash
#
# save-dialogs.sh — preserve Claude Code session JSONL files into project archive.
#
# Behavior:
#   - Reads the current project's JSONL files from Claude Code's config directory
#   - Copies each into .claude/dialogs/<YYYY-MM-DD>_<session-id-short>.jsonl
#   - Idempotent: skips files whose hash matches an existing copy
#   - Updates .claude/dialogs/INDEX.md with one row per new/updated file
#   - Optional: --note "<topic>" attaches a note to new rows
#
# Usage:
#   bash scripts/save-dialogs.sh
#   bash scripts/save-dialogs.sh --session <full-session-id>
#   bash scripts/save-dialogs.sh --note "тема диалога"
#
# Exits 0 even when source directory missing (prints a warning).

set -euo pipefail
umask 077

# ---------- args ----------
NOTE=""
SESSION=""
while [ $# -gt 0 ]; do
    case "$1" in
        --note)
            shift
            if [ $# -eq 0 ]; then
                echo "save-dialogs.sh: --note requires a value" >&2
                exit 1
            fi
            NOTE="$1"
            shift
            ;;
        --note=*)
            NOTE="${1#--note=}"
            shift
            ;;
        --session)
            if [ "$#" -lt 2 ] || [[ ! "$2" =~ ^[[:alnum:]][[:alnum:]-]*$ ]]; then
                echo "save-dialogs.sh: --session requires a full session ID" >&2
                exit 1
            fi
            SESSION="$2"
            shift 2
            ;;
        -h|--help)
            cat <<EOF
Usage: save-dialogs.sh [--session full-session-id] [--note "topic"]
Preserves Claude Code JSONL session logs into .claude/dialogs/.
EOF
            exit 0
            ;;
        *)
            echo "save-dialogs.sh: unknown argument: $1" >&2
            exit 1
            ;;
    esac
done

# ---------- detect CWD and encoded path ----------
CWD="$(pwd)"

# Encode path the way Claude Code does it: each '/' -> '-', and '_' -> '-' too.
# Leading '/' also becomes '-', producing e.g.
#   /Users/foo/bar      -> -Users-foo-bar
#   /Users/foo/my_proj  -> -Users-foo-my-proj
ENCODED="$(printf '%s' "$CWD" | sed -e 's|/|-|g' -e 's|_|-|g')"

SRC_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/projects/$ENCODED"
DST_DIR="./.claude/dialogs"
INDEX="$DST_DIR/INDEX.md"

# ---------- preflight ----------
if [ ! -d "$SRC_DIR" ]; then
    echo "save-dialogs.sh: no Claude Code project dir at $SRC_DIR — nothing to save"
    exit 0
fi

if [ -L .claude ] || [ -L "$DST_DIR" ] || [ -L "$INDEX" ]; then
    echo "save-dialogs.sh: archive path contains a symbolic link" >&2
    exit 1
fi

if [ -n "$SESSION" ] && { [ ! -f "$SRC_DIR/$SESSION.jsonl" ] || [ -L "$SRC_DIR/$SESSION.jsonl" ]; }; then
    echo "save-dialogs.sh: requested session was not found for this project" >&2
    exit 1
fi

mkdir -p "$DST_DIR"

# ---------- helpers ----------

# Portable hash (sha1) — picks whichever is available on macOS/Linux.
hash_file() {
    local f="$1"
    if command -v shasum >/dev/null 2>&1; then
        shasum -a 1 "$f" 2>/dev/null | awk '{print $1}'
    elif command -v sha1sum >/dev/null 2>&1; then
        sha1sum "$f" 2>/dev/null | awk '{print $1}'
    else
        # last resort — file size + mtime; not a real hash but stable enough
        if [ "$(uname)" = "Darwin" ]; then
            stat -f '%z-%m' "$f" 2>/dev/null
        else
            stat -c '%s-%Y' "$f" 2>/dev/null
        fi
    fi
}

# Portable mtime as YYYY-MM-DD.
mtime_date() {
    local f="$1"
    if [ "$(uname)" = "Darwin" ]; then
        stat -f '%Sm' -t '%Y-%m-%d' "$f" 2>/dev/null
    else
        date -u -r "$f" '+%Y-%m-%d' 2>/dev/null || date '+%Y-%m-%d'
    fi
}

ensure_index_header() {
    if [ ! -f "$INDEX" ]; then
        cat > "$INDEX" <<EOF
# Dialog Archive

Сохранённые JSONL-диалоги Claude Code. Подробнее: rule \`dialog-preservation\`.

| Date | File | Session | Note |
|------|------|---------|------|
EOF
    fi
}

# ---------- collect candidates ----------
shopt -s nullglob 2>/dev/null || true

SAVED=0
NEW=0
UPDATED=0

# Collect JSONLs without interpreting whitespace as a path separator.
JSONLS=()
for f in "$SRC_DIR"/*.jsonl; do
    if [ -f "$f" ] && [ ! -L "$f" ] && { [ -z "$SESSION" ] || [ "${f##*/}" = "$SESSION.jsonl" ]; }; then
        JSONLS+=("$f")
    fi
done

if [ "${#JSONLS[@]}" -eq 0 ]; then
    echo "save-dialogs.sh: no *.jsonl files in $SRC_DIR"
    exit 0
fi

ensure_index_header

# ---------- iterate ----------
for SRC in "${JSONLS[@]}"; do
    BASENAME="$(basename "$SRC")"
    SESSION_FULL="${BASENAME%.jsonl}"
    # first 8 chars of session id
    SESSION_SHORT="$(printf '%s' "$SESSION_FULL" | cut -c1-8)"
    DATE_STR="$(mtime_date "$SRC")"
    [ -z "$DATE_STR" ] && DATE_STR="$(date '+%Y-%m-%d')"

    DST="$DST_DIR/${DATE_STR}_${SESSION_SHORT}.jsonl"
    if [ -L "$DST" ]; then
        echo "save-dialogs.sh: refusing to follow a symbolic link in the archive" >&2
        exit 1
    fi

    STATUS=""
    if [ -f "$DST" ]; then
        SRC_HASH="$(hash_file "$SRC")"
        DST_HASH="$(hash_file "$DST")"
        if [ -n "$SRC_HASH" ] && [ "$SRC_HASH" = "$DST_HASH" ]; then
            # identical — skip silently
            continue
        else
            cp "$SRC" "$DST"
            STATUS="updated"
            UPDATED=$((UPDATED + 1))
        fi
    else
        cp "$SRC" "$DST"
        STATUS="new"
        NEW=$((NEW + 1))
    fi
    SAVED=$((SAVED + 1))

    # Append a row to INDEX.md only for genuinely new files.
    # For updates we leave the existing row alone (note may already be set).
    if [ "$STATUS" = "new" ]; then
        FILE_NAME="$(basename "$DST")"
        # Escape pipe chars in note (paranoia)
        SAFE_NOTE="$(printf '%s' "$NOTE" | tr '\r\n' '  ' | sed 's/|/\\|/g')"
        printf '| %s | %s | %s | %s |\n' \
            "$DATE_STR" "$FILE_NAME" "$SESSION_SHORT" "$SAFE_NOTE" \
            >> "$INDEX"
    fi
done

# ---------- summary ----------
TOTAL=0
for f in "$DST_DIR"/*.jsonl; do
    [ -f "$f" ] || continue
    TOTAL=$((TOTAL + 1))
done

echo "saved: $SAVED, new: $NEW, updated: $UPDATED, total in archive: $TOTAL"
