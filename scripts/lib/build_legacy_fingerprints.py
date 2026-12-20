"""Release-maintainer utility. The installer consumes only the checked-in JSON.

Regenerate with Python 3.9+ from a checkout with full Git history:
    python3 -B scripts/lib/build_legacy_fingerprints.py > scripts/lib/legacy-fingerprints.json
"""

import hashlib
import json
import re
import subprocess
from collections import defaultdict

from merge_claude_md import normalize_title, parse_md


def git(*args):
    return subprocess.check_output(["git", *args])


def digest(value):
    return hashlib.sha256(value).hexdigest()


def json_digest(value):
    return digest(json.dumps(value, sort_keys=True, separators=(",", ":")).encode())


def section_digest(section):
    # The older framework's additive merge removed trailing separator newlines.
    # Only its newline normalization is allowed; internal whitespace is exact.
    return digest((section.raw_heading + "\n" + section.content.rstrip("\n")).encode())


def asset_target(path):
    if path.startswith((".claude/commands/", ".codex/commands/", ".claude/protocols/",
                        ".claude/hooks/", ".claude/rules/", ".claude/skills/",
                        ".claude/agents/")) or path in {
        ".claude/COMMIT_POLICY.md", ".claude/dialogs/README.md",
        "scripts/framework-state-mode.sh", "scripts/switch-repo-access.sh",
        "scripts/save-dialogs.sh",
    }:
        return [path]
    if path.startswith("templates/content/"):
        subpath = path.removeprefix("templates/content/")
        folder, _, rest = subpath.partition("/")
        if folder in {"rules", "skills", "agents"}:
            dest = ".claude/" + subpath
            if rest == "content-commit-policy.md":
                return [dest, ".claude/rules/commit-policy.md"]
            if rest == "reviewer/reviewer.md":
                return [dest, ".claude/agents/content-reviewer/content-reviewer.md"]
            return [dest]
    if path.startswith("templates/global/"):
        subpath = path.removeprefix("templates/global/")
        if subpath in {"rules/orchestration-model.md", "skills/handoff/SKILL.md"}:
            return [".claude/" + subpath]
    if path.startswith("templates/methodology/"):
        return [path.removeprefix("templates/")]
    return []


def main():
    tags = git("tag", "--list").decode().splitlines()
    refs = {tag: tag for tag in tags if tag == "archive-v4-head-2026-04-06"
            or re.fullmatch(r"v[1-5]\.\d+\.\d+", tag)
            or re.fullmatch(r"v6\.[1-3]\.\d+", tag)}
    # The v5 public release has no local v5.0.0 tag. These published-lineage
    # checkpoints are pinned, not guessed by searching an arbitrary checkout.
    refs["v5.0-source"] = "df301e0b4f965b6b3b41f3c3aa14df0e911f1d54"
    refs["v5.0-hook-merge-fix"] = "6efa54cf0f59709d22c334f86a545ee22dfc010e"
    refs["v6.4.0-candidate"] = "332fde623a2f7d568dc3c12a73a23323cfa0ea0d"
    assets = defaultdict(lambda: defaultdict(set))
    sections = defaultdict(lambda: defaultdict(set))
    hook_actions = defaultdict(lambda: defaultdict(set))
    permissions = defaultdict(set)
    for ref, commit in sorted(refs.items()):
        files = git("ls-tree", "-rz", commit, "--", ".claude", ".codex", "CLAUDE.md",
                    "templates", "scripts").split(b"\0")
        for entry in filter(None, files):
            metadata, path_bytes = entry.split(b"\t", 1)
            if metadata.startswith(b"120000"):
                continue
            path = path_bytes.decode()
            dests = asset_target(path)
            if not dests and path not in {"CLAUDE.md", "templates/content/CLAUDE.md",
                                           ".claude/settings.json"}:
                continue
            value = git("cat-file", "blob", metadata.split()[-1].decode())
            provenance = f"{ref}:{path}"
            for dest in dests:
                assets[dest][digest(value)].add(provenance)
            if path.endswith("CLAUDE.md"):
                for sec in parse_md(value.decode())[2]:
                    sections[normalize_title(sec.title)][section_digest(sec)].add(provenance)
            elif path == ".claude/settings.json":
                settings = json.loads(value)
                defaults = settings.get("permissions", {})
                if "Bash(*)" in defaults.get("allow", []):
                    permissions[json_digest(defaults)].add(provenance)
                for event, groups in settings.get("hooks", {}).items():
                    for wrapper in groups:
                        if not set(wrapper) <= {"matcher", "hooks"} or len(wrapper.get("hooks", [])) != 1:
                            continue
                        action = wrapper["hooks"][0]
                        command = action.get("command", "")
                        if command.startswith("bash .claude/hooks/") or command == (
                                'bash "${CLAUDE_PROJECT_DIR:-.}/.claude/hooks/post-compact.sh"'):
                            hook_actions[event][json_digest(wrapper)].add(provenance)

    def compact(nested):
        return {path: {sha: sorted(refs) for sha, refs in hashes.items()}
                for path, hashes in nested.items()}

    print(json.dumps({
        "format": 1,
        "sources": {ref: git("rev-parse", commit + "^{commit}").decode().strip()
                    for ref, commit in refs.items()},
        "assets": compact(assets),
        "claude_sections": compact(sections),
        "hook_matchers": compact(hook_actions),
        "broad_permission_blocks": {sha: sorted(refs) for sha, refs in permissions.items()},
    }, ensure_ascii=False, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
