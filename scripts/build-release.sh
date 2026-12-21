#!/bin/bash
#
# Build GitHub Release assets for Claude Code Starter.
#
# Outputs:
# - dist-release/<version>/init-project.sh
# - dist-release/<version>/framework.tar.gz
# - dist-release/<version>/checksums.txt
# - dist-release/<version>/RELEASE_NOTES.md
#

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

SOURCE_VERSION="$(sed -n 's/^VERSION="${FRAMEWORK_VERSION:-\(.*\)}"/\1/p' "$REPO_DIR/init-project.sh" | head -1)"
VERSION="${1:-$SOURCE_VERSION}"

if [[ ! "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || [ "$VERSION" != "$SOURCE_VERSION" ]; then
    echo "build-release: expected the source version $SOURCE_VERSION, got $VERSION"
    exit 1
fi

bash "$SCRIPT_DIR/validate-release.sh"

OUT_DIR="$REPO_DIR/dist-release/$VERSION"
STAGE_DIR="$OUT_DIR/stage/claude-code-starter"

rm -rf "$OUT_DIR"
mkdir -p "$STAGE_DIR/.claude" "$STAGE_DIR/scripts" "$STAGE_DIR/scripts/lib" "$STAGE_DIR/templates"

copy_required() {
    local src="$1"
    local dst="$2"
    mkdir -p "$(dirname "$dst")"
    cp "$src" "$dst"
}

copy_required "$REPO_DIR/init-project.sh" "$OUT_DIR/init-project.sh"
copy_required "$REPO_DIR/init-project.sh" "$STAGE_DIR/init-project.sh"
copy_required "$REPO_DIR/CLAUDE.md" "$STAGE_DIR/CLAUDE.md"
copy_required "$REPO_DIR/manifest.md" "$STAGE_DIR/manifest.md"
copy_required "$REPO_DIR/.gitignore" "$STAGE_DIR/.gitignore"
copy_required "$REPO_DIR/README.md" "$STAGE_DIR/README.md"
copy_required "$REPO_DIR/CHANGELOG.md" "$STAGE_DIR/CHANGELOG.md"
copy_required "$REPO_DIR/.claude/settings.json" "$STAGE_DIR/.claude/settings.json"

for document in ARCHITECTURE INVARIANTS; do
    copy_required "$REPO_DIR/.claude/$document.md" "$STAGE_DIR/.claude/$document.md"
done

for dir in rules skills agents hooks; do
    cp -R "$REPO_DIR/.claude/$dir" "$STAGE_DIR/.claude/"
done
copy_required "$REPO_DIR/.claude/dialogs/README.md" "$STAGE_DIR/.claude/dialogs/README.md"
copy_required "$REPO_DIR/.claude/dialogs/.gitkeep" "$STAGE_DIR/.claude/dialogs/.gitkeep"

for script in init-project.sh migrate.sh switch-repo-access.sh framework-state-mode.sh install-global.sh save-dialogs.sh; do
    copy_required "$REPO_DIR/scripts/$script" "$STAGE_DIR/scripts/$script"
done

# Shared install library (used by both init and migrate)
cp -R "$REPO_DIR/scripts/lib/" "$STAGE_DIR/scripts/lib/"

# Content framework templates (rules, skills, agents, content unit templates, starter)
cp -R "$REPO_DIR/templates/content" "$STAGE_DIR/templates/content"

# Global layer templates (CLAUDE.md addendum + /setup-project skill + global methodology)
cp -R "$REPO_DIR/templates/global" "$STAGE_DIR/templates/global"

# Methodology scaffold (project-level, copied into every install)
cp -R "$REPO_DIR/templates/methodology" "$STAGE_DIR/templates/methodology"

# Strip Python caches and OS metadata that may have been copied
find "$STAGE_DIR" -type d -name '__pycache__' -prune -exec rm -rf {} +
find "$STAGE_DIR" -type f \( -name '*.pyc' -o -name '.DS_Store' \) -delete

for note in "v$VERSION.md" "GITHUB_RELEASE_v$VERSION.md"; do
    copy_required "$REPO_DIR/release-notes/$note" "$STAGE_DIR/release-notes/$note"
done
copy_required "$STAGE_DIR/release-notes/v$VERSION.md" "$OUT_DIR/RELEASE_NOTES.md"

chmod +x "$OUT_DIR/init-project.sh" "$STAGE_DIR/init-project.sh" "$STAGE_DIR/scripts/"*.sh "$STAGE_DIR/.claude/hooks/"*.sh
# scripts/lib/install_common.sh is sourced (no chmod needed) and merge_claude_md.py
# is invoked via `python3` (no chmod needed). Skip them in the chmod sweep.

tar -czf "$OUT_DIR/framework.tar.gz" -C "$OUT_DIR/stage" claude-code-starter

(
    cd "$OUT_DIR"
    shasum -a 256 init-project.sh framework.tar.gz RELEASE_NOTES.md > checksums.txt
)

rm -rf "$OUT_DIR/stage"

echo "build-release: created assets in $OUT_DIR"
ls -1 "$OUT_DIR"
