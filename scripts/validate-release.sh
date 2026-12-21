#!/bin/bash
#
# Validate release readiness for Claude Code Starter.
#

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

VERSION="$(sed -n 's/^VERSION="${FRAMEWORK_VERSION:-\(.*\)}"/\1/p' "$REPO_DIR/init-project.sh" | head -1)"

if [ -z "$VERSION" ]; then
    echo "validate-release: failed to resolve version from init-project.sh"
    exit 1
fi

required_files=(
    "$REPO_DIR/init-project.sh"
    "$REPO_DIR/CLAUDE.md"
    "$REPO_DIR/README.md"
    "$REPO_DIR/CHANGELOG.md"
    "$REPO_DIR/RELEASING.md"
    "$REPO_DIR/manifest.md"
    "$REPO_DIR/.gitignore"
    "$REPO_DIR/.claude/SNAPSHOT.md"
    "$REPO_DIR/.claude/ARCHITECTURE.md"
    "$REPO_DIR/.claude/BACKLOG.md"
    "$REPO_DIR/.claude/INVARIANTS.md"
    "$REPO_DIR/.claude/settings.json"
    "$REPO_DIR/.claude/rules/dialog-preservation.md"
    "$REPO_DIR/.claude/skills/save-dialog/SKILL.md"
    "$REPO_DIR/.claude/dialogs/.gitkeep"
    "$REPO_DIR/scripts/init-project.sh"
    "$REPO_DIR/scripts/migrate.sh"
    "$REPO_DIR/scripts/lib/legacy-fingerprints.json"
    "$REPO_DIR/scripts/lib/project_plan.py"
    "$REPO_DIR/scripts/lib/project_transaction.py"
    "$REPO_DIR/scripts/switch-repo-access.sh"
    "$REPO_DIR/scripts/framework-state-mode.sh"
    "$REPO_DIR/scripts/build-release.sh"
    "$REPO_DIR/scripts/save-dialogs.sh"
    "$REPO_DIR/scripts/install-global.sh"
    "$REPO_DIR/templates/methodology/_HOW-THIS-GROWS.md"
    "$REPO_DIR/templates/methodology/00-example-llm-as-component.md"
    "$REPO_DIR/templates/global/CLAUDE.addendum.md"
    "$REPO_DIR/templates/global/skills/setup-project/SKILL.md"
    "$REPO_DIR/release-notes/v$VERSION.md"
    "$REPO_DIR/release-notes/GITHUB_RELEASE_v$VERSION.md"
)

for path in "${required_files[@]}"; do
    if [ ! -e "$path" ]; then
        echo "validate-release: missing required file: $path"
        exit 1
    fi
done

for script in \
    "$REPO_DIR/init-project.sh" \
    "$REPO_DIR/scripts/init-project.sh" \
    "$REPO_DIR/scripts/migrate.sh" \
    "$REPO_DIR/scripts/switch-repo-access.sh" \
    "$REPO_DIR/scripts/framework-state-mode.sh" \
    "$REPO_DIR/scripts/build-release.sh" \
    "$REPO_DIR/scripts/install-global.sh" \
    "$REPO_DIR/scripts/save-dialogs.sh" \
    "$REPO_DIR/.claude/hooks/post-compact.sh"; do
    bash -n "$script"
done

python3 - "$REPO_DIR" "$VERSION" <<'PYTHON'
import json
import re
from pathlib import Path
import sys

root = Path(sys.argv[1])
version = sys.argv[2]
repo = "https://github.com/alexeykrol/claude-code-starter"
readme = (root / "README.md").read_text()
readme_header = readme.splitlines()[:12]
if readme_header[0:1] != [f"# Claude Code Starter v{version}"]:
    raise SystemExit(f"validate-release: README heading must be Claude Code Starter v{version}")
if f"{repo}/releases/tag/v{version})" not in "\n".join(readme_header):
    raise SystemExit(f"validate-release: README needs a direct v{version} release link near the top")
installer_links = set(re.findall(rf"{re.escape(repo)}/releases/download/([^/]+)/init-project\.sh\)", readme))
if installer_links != {f"v{version}"}:
    raise SystemExit(f"validate-release: all README installer links must use v{version}")
if not any(f"version-v{version}-" in line for line in readme_header if line.startswith("[![Version]")):
    raise SystemExit(f"validate-release: README badge must show v{version}")
if f"](release-notes/v{version}.md)" not in readme:
    raise SystemExit(f"validate-release: README must link to v{version} release notes")

for path, heading in (
    (f"release-notes/v{version}.md", f"# Claude Code Starter v{version}"),
    (f"release-notes/GITHUB_RELEASE_v{version}.md", f"## Claude Code Starter v{version}"),
    ("templates/global/CLAUDE.addendum.md", f"## Claude Code Starter v{version}"),
):
    if heading not in (root / path).read_text().splitlines():
        raise SystemExit(f"validate-release: {path} must include {heading}")

setup = (root / "templates/global/skills/setup-project/SKILL.md").read_text()
if f'VERSION = "{version}"' not in setup or f'`v{version}`' not in setup:
    raise SystemExit(f"validate-release: /setup-project source and tag must match v{version}")

settings = json.loads((root / ".claude/settings.json").read_text())
hooks = settings.get("hooks", {})
if set(hooks) != {"PostCompact"}:
    raise SystemExit("validate-release: project defaults must register only PostCompact")
commands = [
    item.get("command")
    for group in hooks["PostCompact"]
    for item in group.get("hooks", [])
]
if len(commands) != 1 or "post-compact.sh" not in commands[0]:
    raise SystemExit("validate-release: the default recovery command has changed")
if not (root / ".claude/hooks/post-compact.sh").is_file():
    raise SystemExit("validate-release: default recovery command is missing")

permissions = settings.get("permissions", {})
if {"Bash", "Bash(*)"}.intersection(permissions.get("allow", [])):
    raise SystemExit("validate-release: general Bash grants are forbidden in the project template")
if permissions.get("defaultMode") == "bypassPermissions":
    raise SystemExit("validate-release: the default template bypasses permissions")
PYTHON

if ! grep -q "## \\[$VERSION\\]" "$REPO_DIR/CHANGELOG.md"; then
    echo "validate-release: CHANGELOG.md does not contain an entry for version $VERSION"
    exit 1
fi

# Content drift — README must have a highlight paragraph for the current
# version, not just a badge bump. Pattern: "**Новое в v6.2.1:**" or
# "**What's new in v6.2.1:**". This catches the recurring "I bumped the
# badge but the highlight still describes the prior release" failure mode.
if ! grep -qE "\*\*(Новое в|What'?s new in) v$VERSION[^0-9.]" "$REPO_DIR/README.md"; then
    echo "validate-release: README.md has no '**Новое в v$VERSION:**' highlight paragraph (content drift)"
    echo "  Hint: add a one-paragraph highlight near the top describing what changed in this release."
    exit 1
fi

# Evolution table — if a "## Эволюция версий" / "## Evolution" section
# exists, it must include a column referencing the current minor/patch.
if grep -qE "^## (Эволюция версий|Evolution|v[0-9]+ vs v[0-9]+)" "$REPO_DIR/README.md"; then
    if ! grep -q "v$VERSION" "$REPO_DIR/README.md"; then
        echo "validate-release: README.md has an evolution section but no v$VERSION column (content drift)"
        exit 1
    fi
fi

# Onboarding-file guard — see FRAMEWORK-CASE-ONBOARDING.md.
# The framework must not ship a separate ONBOARDING.md template; the
# constitution lives in CLAUDE.md (which the harness auto-loads). A
# parallel onboarding file inevitably drifts from CLAUDE.md and reads
# like a second source of truth.
if find "$REPO_DIR/templates" -type f -name 'ONBOARDING.md' 2>/dev/null | grep -q .; then
    echo "validate-release: templates/ contains an ONBOARDING.md; constitution must live only in CLAUDE.md (see FRAMEWORK-CASE-ONBOARDING.md)"
    exit 1
fi
if [ -f "$REPO_DIR/.claude/ONBOARDING.md" ]; then
    echo "validate-release: .claude/ONBOARDING.md exists in repo root; constitution must live only in CLAUDE.md"
    exit 1
fi

# Internal script version comments — catch stale "Version: X.Y.Z" headers.
for script in \
    "$REPO_DIR/init-project.sh" \
    "$REPO_DIR/scripts/init-project.sh" \
    "$REPO_DIR/scripts/migrate.sh" \
    "$REPO_DIR/scripts/install-global.sh" \
    "$REPO_DIR/scripts/lib/install_common.sh"; do
    if [ -f "$script" ] && ! grep -Fxq "# Version: $VERSION" "$script"; then
        echo "validate-release: $script does not advertise Version: $VERSION (drift)"
        exit 1
    fi
done

if ! grep -Fxq "VERSION = \"$VERSION\"" "$REPO_DIR/scripts/lib/project_transaction.py"; then
    echo "validate-release: transaction engine version differs from launcher"
    exit 1
fi

echo "validate-release: release inputs look consistent for v$VERSION"
