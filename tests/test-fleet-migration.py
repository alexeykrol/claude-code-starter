#!/usr/bin/env python3
"""Exercise the pinned 6.4.0 migration against disposable projections.

This historical harness expects the 6.4.0 launcher and payload. It does not
declare adoption policies for existing projects and is not a 6.4.1 release
check. Use the synthetic transaction and content-install tests for 6.4.1.

    python3 tests/test-fleet-migration.py \
        --corpus-root ~/Code --launcher /tmp/release/init-project.sh \
        --payload /tmp/release/claude-code-starter --report /tmp/fleet.json

The corpus is read only. Shadows reconstruct repository shape, relevant policy
and config, separate HEAD/index/worktree states, and ignored paths. Exact stock
assets are preserved. The launcher runs locally in each shadow, with source
Git history, Git config, Claude sessions, and project execution outside scope.
"""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
from typing import NamedTuple


GROUPS = {"Архив": 57, "Доноры": 18}
PILOTS = {"MaaS", "Project_init_land", "course-distributor"}
NESTED_DONORS = ("AI-movie-company/partner", "Synthetic_User/sites/synthpeople")
RUNTIME_DIRS = {".git", ".venv", "venv", "node_modules", "dist", "build", "__pycache__"}
POLICY_DIRS = {".claude", ".codex", ".agents", "methodology", "scripts", "templates"}
POLICY_RUNTIME = {"archive", "logs", "dialogs", "sessions", "history", "memory"}
POLICY_TEXT = {"AGENTS.md", "CLAUDE.md", "manifest.md", ".claude/.framework-config"}
CONFIG_PATHS = {".mcp.json", ".claude.json", ".claude/settings.json", ".claude/settings.local.json"}
ASSET_SIZE_LIMIT = 512 * 1024
ANSI = re.compile(r"\x1b\[[0-9;]*m")
STOCK_COMMAND = re.compile(
    r"(?:(?:/bin/)?(?:ba)?sh )?(?:(?:\$\{?CLAUDE_PROJECT_DIR\}?/|\./)?"
    r"\.claude/hooks/[\w.-]+(?:\.sh|\.py))"
)
MANAGED_HOOK_NAMES = ("pre-compact.sh", "post-compact.sh", "post-tool-checkpoint.sh", "subagent-done.sh")
SECRET_LINE = re.compile(
    r"(?i)(?:-----BEGIN [^-]+-----|https?://[^/\s:@]+:[^/\s@]+@|"
    r"(?:sk-(?:proj-|live-)?|gh[pousr]_|github_pat_|xox[baprs]-|AKIA|eyJ)[a-z\d_-]{12,}|"
    r"(?:password|secret|api[_-]?key|access[_-]?token|authorization)\s*[:=]\s*[^\s]+|"
    r"(?:\d{6,}:)?[A-Za-z0-9_-]{32,}[A-Za-z0-9_-]*[0-9][A-Za-z0-9_-]*)"
)
SAFE_VALUES = {
    "", "command", "http", "prompt", "agent", "default", "acceptEdits", "plan",
    "dontAsk", "bypassPermissions", "auto", "low", "medium", "high", "max",
    "claude", "codex", "code", "content", "hybrid", "Read", "Edit", "Write", "Glob",
    "Grep", "Bash", "Bash(*)", "*", "WebSearch", "WebFetch", "private-solo", "private-shared",
    "public", "book", "course", "knowledge-base", "documents", "transcripts", "mixed",
}
SAFE_JSON_KEYS = {
    "$schema", "version", "description", "permissions", "allow", "deny", "ask", "command",
    "type", "matcher", "defaultMode", "hooks", "env", "timeout", "async", "statusMessage",
    "thinkingBudget", "alwaysThinkingEnabled", "effortLevel", "enabledPlugins", "model",
    "extraKnownMarketplaces", "mcpServers", "url", "args", "disabled", "project", "profile",
    "PreCompact", "PostCompact", "PreToolUse", "PostToolUse", "PostToolUseFailure", "Stop",
    "SessionStart", "SessionEnd", "SubagentStart", "SubagentStop", "Notification",
    "UserPromptSubmit", "PermissionRequest", "ConfigChange", "WorktreeCreate", "WorktreeRemove",
}
SAFE_META_KEYS = {"repo_access", "project_type", "content_type", "state_mode", "framework_version", "version"}
MUTABLE = {"CLAUDE.md", ".claude/settings.json", ".claude/.gitignore", ".gitignore"}
IGNORE_BLOCK = re.compile(rb"(?ms)^# >>> framework-public-ignore\r?\n(.*?)^# <<< framework-public-ignore(?:\r?\n|$)")
FRAMEWORK_IGNORE_RULES = {b".claude/", b"CLAUDE.md", b"manifest.md", b"AGENTS.md"}


class Entry(NamedTuple):
    mode: str
    oid: str
    stage: int = 0


@dataclass(frozen=True)
class Target:
    root: Path
    group: str
    name: str

    @property
    def label(self):
        return f"{self.group}/{self.name}" if self.group else str(self.root)


@dataclass(frozen=True)
class StockAssets:
    current: set
    legacy: dict
    hooks: dict
    permissions: dict
    payload_fingerprint: str | None

    def matches(self, path, fingerprint):
        return fingerprint in self.current or fingerprint in self.legacy.get(path, {})


def digest(data):
    return sha256(data).hexdigest()


def json_digest(value):
    return digest(json.dumps(value, sort_keys=True, separators=(",", ":")).encode())


def redacted(value):
    return "projected-" + digest(value.encode("utf-8", "surrogateescape"))[:16]


def run(cwd, env, args, *, data=None, check=True):
    result = subprocess.run(
        args, cwd=cwd, env=env, input=data, stdin=subprocess.DEVNULL if data is None else None,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60,
    )
    if check and result.returncode:
        raise RuntimeError(f"{args[0]} {args[1]} exited {result.returncode}")
    return result


def isolated_env(scratch):
    return {
        "PATH": os.defpath + ":/opt/homebrew/bin:/usr/local/bin",
        "XDG_CONFIG_HOME": str(scratch / ".config"),
        "LANG": "en_US.UTF-8", "LC_ALL": "en_US.UTF-8", "TZ": "UTC",
        "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1",
        "GIT_ALLOW_PROTOCOL": "", "GIT_AUTHOR_NAME": "Fleet projection",
        "GIT_AUTHOR_EMAIL": "fleet@example.invalid", "GIT_COMMITTER_NAME": "Fleet projection",
        "GIT_COMMITTER_EMAIL": "fleet@example.invalid",
        "FRAMEWORK_ARCHIVE_URL": "file:///nonexistent-fleet-payload",
        "FRAMEWORK_FALLBACK_URL": "file:///nonexistent-fleet-fallback",
        "FRAMEWORK_GIT_URL": "file:///nonexistent-fleet-git",
    }


class Git:
    def __init__(self, root, env):
        self.root = root
        self.env = env
        self.blobs = {}
        self.options = ["-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}"]

    def cmd(self, *args, **kwargs):
        return run(self.root, self.env, ["git", *self.options, *args], **kwargs)

    def read(self, *args, **kwargs):
        return self.cmd(*args, **kwargs).stdout

    def neutralize_filters(self):
        # A worktree status can invoke the local clean filters. Read only
        # their names, then override each executable route before status.
        result = self.cmd("config", "--null", "--name-only", "--get-regexp", r"^filter\.", check=False)
        if result.returncode not in {0, 1}:
            raise RuntimeError("git config could not inspect filter names")
        names = {key.rsplit(".", 1)[0] for key in split_paths(result.stdout)}
        for name in names:
            if "=" in name or "\n" in name:
                raise RuntimeError("git filter name cannot be overridden safely")
            for field in ("process=", "clean=", "smudge=", "required=false"):
                self.options.extend(("-c", f"{name}.{field}"))

    def signature(self):
        index = Path(os.fsdecode(self.read("rev-parse", "--git-path", "index").rstrip(b"\n")))
        index = index if index.is_absolute() else self.root / index
        head = self.read("rev-parse", "--verify", "HEAD", check=False).decode().strip()
        return {"head": head, "index_sha256": digest(index.read_bytes()) if index.exists() else None}

    def status(self):
        raw = self.read(
            "status", "--porcelain=v1", "-z", "--no-renames",
            "--untracked-files=all", "--ignore-submodules=all",
        )
        return {line[3:]: line[:2] for line in split_paths(raw)}

    def tree(self, head):
        entries = {}
        if head:
            for record in split_paths(self.read("ls-tree", "-rz", "--full-tree", head)):
                meta, path = record.split("\t", 1)
                mode, _, oid = meta.split()
                entries[path] = Entry(mode, oid)
        return entries

    def index(self):
        entries = {}
        for record in split_paths(self.read("ls-files", "--stage", "-z")):
            meta, path = record.split("\t", 1)
            mode, oid, stage = meta.split()
            entries.setdefault(path, []).append(Entry(mode, oid, int(stage)))
        return entries

    def git_blob(self, oid):
        # Intentionally exclude large blobs and prevent partial-clone fetches.
        if oid not in self.blobs:
            size = int(self.read("cat-file", "-s", oid))
            self.blobs[oid] = self.read("cat-file", "blob", oid) if size <= ASSET_SIZE_LIMIT else None
        return self.blobs[oid]

    def set_index(self, entries):
        stream = bytearray()
        for path, entry in entries:
            metadata = f"{entry.mode} {entry.oid} {entry.stage}\t".encode()
            stream.extend(metadata + os.fsencode(path) + b"\0")
        self.read("read-tree", "--empty")
        if stream:
            self.read("update-index", "-z", "--index-info", data=bytes(stream))


def split_paths(raw):
    return [os.fsdecode(item) for item in raw.split(b"\0") if item]


def repo_root(path):
    marker = path / ".git"
    return path.is_dir() and not path.is_symlink() and marker.is_dir() and not marker.is_symlink()


def discover(base):
    targets = []
    exclusions = []
    for group in GROUPS:
        for path in sorted((base / group).iterdir()):
            if repo_root(path):
                targets.append(Target(path, group, path.name))
            elif path.is_dir():
                reason = "linked_worktree" if (path / ".git").is_file() else "not_independent_git_root"
                exclusions.append({"path": f"{group}/{path.name}", "reason": reason})
    for name in NESTED_DONORS:
        path = base / "Доноры" / name
        if not repo_root(path):
            raise ValueError(f"Missing independent donor repository: {name}")
        targets.append(Target(path, "Доноры", name))
    exclusions.append({"path": "Архив/course-producer/tools/graphify", "reason": "external_dependency"})
    found = Counter(target.group for target in targets)
    if found != GROUPS:
        raise ValueError(f"Corpus changed: expected {GROUPS}, found {dict(found)}")
    return targets, exclusions


def redact_json(value):
    if isinstance(value, dict):
        return {
            (key if key in SAFE_JSON_KEYS else redacted(key)): redact_json(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact_json(item) for item in value]
    if isinstance(value, str) and value not in SAFE_VALUES and not STOCK_COMMAND.fullmatch(value):
        hook_names = [name for name in MANAGED_HOOK_NAMES if name in value]
        return " ".join([redacted(value), *hook_names])
    return value


def redact_policy(path, data, stock_assets):
    if stock_assets.matches(path, digest(data)):
        return data
    if path in CONFIG_PATHS:
        def unique_pairs(pairs):
            values = dict(pairs)
            if len(values) != len(pairs):
                raise ValueError("duplicate key")
            return values

        def invalid_constant(value):
            raise ValueError(value)

        try:
            document = json.loads(data, object_pairs_hook=unique_pairs, parse_constant=invalid_constant)
        except (ValueError, UnicodeError):
            return b"{ invalid fleet JSON: " + digest(data).encode() + b"\n"
        projected = redact_json(document)
        if projected == document:
            return data
        return (json.dumps(projected, ensure_ascii=True, indent=2) + "\n").encode()
    if path == ".gitignore" or path.endswith("/.gitignore"):
        # Preserve patterns (Git needs them), and the framework access markers.
        lines = data.splitlines(keepends=True)
        return b"".join(line if not SECRET_LINE.search(line.decode(errors="replace"))
                        else b"# projected sensitive ignore entry\n" for line in lines)
    if path in {"AGENTS.md", "CLAUDE.md"} or path.startswith(".claude/rules/") and path.endswith(".md"):
        try:
            text = data.decode("utf-8")
        except UnicodeError:
            text = None
        if text is not None and "-----BEGIN " not in text:
            # Keep original instruction structure, section fingerprints and
            # conditional YAML front matter unless a credential-like line is found.
            return "".join(line if not SECRET_LINE.search(line) else f"{redacted(line)}\n"
                           for line in text.splitlines(keepends=True)).encode()
    if path in POLICY_TEXT:
        lines = []
        for raw in data.splitlines(keepends=True):
            body = raw.decode("utf-8", "surrogateescape").rstrip("\r\n")
            newline = raw[len(raw.rstrip(b"\r\n")):]
            heading = re.match(r"^#{1,6} +", body)
            key, _, value = body.partition("=")
            if (key in SAFE_META_KEYS and (value.strip() in SAFE_VALUES or re.fullmatch(r"v?\d+(?:\.\d+){0,3}", value.strip()))):
                lines.append(body.encode() + newline)
            elif body.strip():
                prefix = heading[0] if heading else ""
                lines.append((prefix + redacted(body)).encode() + newline)
            else:
                lines.append(newline)
        return b"".join(lines)
    return b"inert project file " + digest(data).encode() + b"\n"


def relevant(path):
    parts = Path(path).parts
    if not parts or any(part in {".git", ".."} for part in parts) or Path(path).is_absolute():
        return False
    if parts[0] in RUNTIME_DIRS:
        return False
    if parts[0] in {".claude", ".codex"} and len(parts) > 1:
        if parts[1] in POLICY_RUNTIME or parts[1].startswith("backup-"):
            if parts[1] == "dialogs":
                return len(parts) == 2 or (len(parts) == 3 and parts[2] in {"README.md", ".gitkeep", "INDEX.md"})
            if parts[1] == "logs":
                return len(parts) == 2 or (len(parts) == 3 and parts[2] in {"errors", "migrations", "sessions"})
            return len(parts) == 2
    return len(parts) <= (8 if parts[0] in POLICY_DIRS else 4)


def is_policy_path(path):
    return (
        path in POLICY_TEXT or path in CONFIG_PATHS or path == ".gitignore"
        or path.endswith("/.gitignore") or Path(path).parts[0] in POLICY_DIRS
    )


def read_policy_file(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise RuntimeError("source policy path changed type during fixture construction")
        data = handle.read(ASSET_SIZE_LIMIT + 1)
    if len(data) > ASSET_SIZE_LIMIT:
        raise RuntimeError("source policy path grew during fixture construction")
    return data


def worktree_paths(source):
    directories = set()
    files = {}
    nested = set()
    for location, dirs, names in os.walk(source, followlinks=False):
        here = Path(location)
        for name in dirs[:]:
            path = here / name
            rel = path.relative_to(source).as_posix()
            if not relevant(rel):
                dirs.remove(name)
            elif path.is_symlink():
                dirs.remove(name)
                files[rel] = path.lstat()
            elif (path / ".git").exists() or (path / ".git").is_symlink():
                dirs.remove(name)
                nested.add(rel)
                directories.add(rel)
            else:
                directories.add(rel)
        for name in names:
            path = here / name
            rel = path.relative_to(source).as_posix()
            if relevant(rel):
                files[rel] = path.lstat()
    return directories, files, nested


def blob_payload(source, path, entry, stock_assets, state="index"):
    if entry.mode == "120000":
        original = source.git_blob(entry.oid)
        return b"/nonexistent-fleet-symlink-" + digest(original).encode()
    if is_policy_path(path):
        original = source.git_blob(entry.oid)
        if original is not None:
            return redact_policy(path, original, stock_assets)
    return f"inert projected {state} file\n".encode()


def materialize(original, target, env, stock_assets):
    source = Git(original.root, env)
    if Path(os.fsdecode(source.read("rev-parse", "--show-toplevel").rstrip(b"\n"))).resolve() != original.root.resolve():
        raise RuntimeError("source worktree root differs from the selected repository")
    source.neutralize_filters()
    signature = source.signature()
    status = source.status()
    source_head = source.tree(signature["head"])
    source_index = source.index()
    dirs, files, nested = worktree_paths(original.root)

    def selected(path):
        return relevant(path) and not any(path.startswith(directory + "/") for directory in nested)

    head = {path: entry for path, entry in source_head.items() if selected(path)}
    index = {path: entries for path, entries in source_index.items() if selected(path)}

    target.mkdir()
    shadow = Git(target, env)
    shadow.read("init", "--quiet", "--template=")
    blob_cache = {}

    def put_blob(data):
        fingerprint = digest(data)
        if fingerprint not in blob_cache:
            blob_cache[fingerprint] = shadow.read("hash-object", "-w", "--stdin", data=data).decode().strip()
        return blob_cache[fingerprint]

    def project_entry(path, entry, state):
        if entry.mode == "160000":
            return Entry(entry.mode, "1" * 40, entry.stage)
        payload = blob_payload(source, path, entry, stock_assets, state=state)
        return Entry(entry.mode, put_blob(payload), entry.stage)

    projected_head = {path: project_entry(path, entry, "base") for path, entry in head.items()}
    shadow.set_index(projected_head.items())
    tree = shadow.read("write-tree").decode().strip()
    commit = shadow.read("commit-tree", tree, "-m", "Fleet projection baseline").decode().strip()
    shadow.read("update-ref", "HEAD", commit)

    projected_index = {}
    for path, entries in index.items():
        projected_index[path] = []
        for entry in entries:
            original_head = head.get(path)
            if original_head and entry.stage == 0 and entry.oid == original_head.oid and entry.mode == original_head.mode:
                projected = projected_head[path]
            else:
                projected = project_entry(path, entry, "staged")
            projected_index[path].append(projected)
    shadow.set_index((path, entry) for path, entries in projected_index.items() for entry in entries)

    for name in sorted(dirs):
        (target / name).mkdir(parents=True, exist_ok=True)
    content_projection = {"verbatim": [], "sanitized": [], "stock": []}
    for path, info in files.items():
        output = target / path
        output.parent.mkdir(parents=True, exist_ok=True)
        mode = info.st_mode
        if stat.S_ISLNK(mode):
            destination = digest(os.fsencode(os.readlink(original.root / path)))
            output.symlink_to(f"/nonexistent-fleet-symlink-{destination}")
        elif stat.S_ISREG(mode):
            changes = status.get(path, "  ")
            tracked = index.get(path, [])
            baseline = next((entry for entry in tracked if entry.stage == 0), None)
            if is_policy_path(path) and info.st_size <= ASSET_SIZE_LIMIT:
                raw = read_policy_file(original.root / path)
                content = redact_policy(path, raw, stock_assets)
                if stock_assets.matches(path, digest(raw)):
                    strategy = "stock"
                else:
                    strategy = "verbatim" if content == raw else "sanitized"
                content_projection[strategy].append(path)
            elif baseline is not None and changes[1] == " ":
                content = blob_payload(source, path, baseline, stock_assets, "base" if head.get(path) == baseline else "staged")
            elif changes[1] != " " and changes != "??":
                content = b"inert projected dirty file\n"
            else:
                content = b"inert projected local file\n"
            if baseline is not None and changes[1] == "M" and not is_policy_path(path):
                content += b"existing unstaged change\n"
            output.write_bytes(content)
            output.chmod(stat.S_IMODE(mode))

    # Project Git's ignored/untracked distinction without inheriting machine
    # excludes or installing local Git config. Exact status of projected policy
    # files is checked in the report so lost distinctions remain visible.
    ignored = (path for path in files if path not in source_index and path not in status)
    excludes = target / ".git/info/exclude"
    excludes.parent.mkdir(exist_ok=True)
    with excludes.open("wb") as handle:
        for path in sorted(ignored):
            if "\n" not in path:
                pattern = re.sub(r"([*?\[\\ ])", r"\\\1", path)
                handle.write(os.fsencode(f"/{pattern}\n"))

    shadow_status = shadow.status()
    states = {}
    lost = []
    for path in sorted({*head, *index, *files}):
        if not is_policy_path(path):
            continue
        original_state = status.get(path, "  " if path in source_index else "!!")
        shadow_state = shadow_status.get(path, "  " if path in projected_index else "!!")
        if original_state != "  " or path in POLICY_TEXT or path in CONFIG_PATHS:
            states[path] = original_state
        if original_state != shadow_state:
            lost.append({"path": path, "source": original_state, "shadow": shadow_state})

    return source, shadow, {
        "source": signature,
        "source_status_counts": dict(Counter(status.values())),
        "source_status_sha256": digest(json.dumps(status, sort_keys=True).encode()),
        "source_index_paths": len(source_index),
        "projected_index_paths": len(index),
        "projected_worktree_paths": len(files),
        "projected_worktree_dirs": len(dirs),
        "nested_exclusions": sorted(nested),
        "policy_content_projection": {kind: sorted(paths) for kind, paths in content_projection.items()},
        "policy_states": states,
        "policy_state_differences": lost,
    }


def snapshot(root):
    inventory = {}
    for location, dirs, names in os.walk(root, followlinks=False):
        here = Path(location)
        if here == root:
            dirs.remove(".git")
        for name in dirs + names:
            path = here / name
            rel = path.relative_to(root).as_posix()
            info = path.lstat()
            mode = stat.S_IMODE(info.st_mode)
            if stat.S_ISLNK(info.st_mode):
                inventory[rel] = ("link", mode, os.readlink(path))
            elif stat.S_ISDIR(info.st_mode):
                inventory[rel] = ("directory", mode)
            elif stat.S_ISREG(info.st_mode):
                inventory[rel] = ("file", mode, digest(path.read_bytes()))
            else:
                inventory[rel] = ("special", mode)
    return inventory


def diff(before, after):
    return sorted(path for path in before.keys() | after.keys() if before.get(path) != after.get(path))


def release_call(launcher, payload, shadow, env, *args):
    proc = run(shadow, env, ["bash", str(launcher), "--template", str(payload), *args], check=False)
    output = ANSI.sub("", (proc.stdout + b"\n" + proc.stderr).decode(errors="replace"))
    lines = output.splitlines()
    plan = []
    for line in lines:
        match = re.match(r"^PLAN (ADD|UPDATE|ARCHIVE|MKDIR|KEEP|RESTORE|REMOVE|RMDIR_IF_EMPTY) (.+)$", line)
        if match:
            plan.append(match.groups())
    signal = [line.replace(str(shadow), "<shadow>").replace(str(payload), "<payload>") for line in lines
              if re.search(r"^RESULT |^CONFLICT|^ERROR|[✗⚠]|scenario detected|project type|content type", line, re.I)]
    return {
        "exit": proc.returncode,
        "result": next((line.split(maxsplit=2)[1] for line in lines if line.startswith("RESULT ")), None),
        "profile": next((line[8:] for line in lines if line.startswith("PROFILE ")), None),
        "plan": plan,
        "diagnostic": signal[-50:],
    }


def new_journals(before, after):
    return {path for path in after.keys() - before.keys()
            if path.startswith(".claude/backup-v6.4-") and path.count("/") == 1}


def without_journals(after, journals, before):
    cleaned = {path: kind for path, kind in after.items()
               if not any(path == journal or path.startswith(journal + "/") for journal in journals)}
    if ".claude" not in before and not any(path.startswith(".claude/") for path in cleaned):
        cleaned.pop(".claude", None)
    return cleaned


def settings_context(target):
    path = target / ".claude/settings.json"
    if path.is_symlink() or not path.is_file():
        return None
    try:
        value = json.loads(path.read_bytes())
    except (ValueError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def unmanaged_gitignore(data):
    def keep_custom(match):
        custom = []
        for line in match[1].splitlines(keepends=True):
            directive = line.rstrip(b"\r\n").removeprefix(b"# ").removeprefix(b"/")
            if directive not in FRAMEWORK_IGNORE_RULES:
                custom.append(line)
        if not custom:
            return b""
        block = match[0]
        offset = match.start(1) - match.start()
        return block[:offset] + b"".join(custom) + block[offset + len(match[1]):]

    return IGNORE_BLOCK.sub(keep_custom, data).rstrip(b"\r\n")


def custom_hook_signatures(settings, stock_hooks):
    signatures = Counter()
    hooks = settings.get("hooks", {})
    if not isinstance(hooks, dict):
        return None
    for event, groups in hooks.items():
        if not isinstance(groups, list):
            return None
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                return None
            actions = [{**group, "hooks": [action]} for action in group["hooks"]] or [group]
            for action in actions:
                fingerprint = json_digest(action)
                if fingerprint not in stock_hooks.get(event, {}):
                    signatures[event, fingerprint] += 1
    return signatures


def exercise(project, launcher, payload, stock_assets):
    record = {"target": project.label, "pilot": project.group == "Архив" and project.name in PILOTS, "defects": []}

    def expect(condition, kind, step, **details):
        if not condition:
            record["defects"].append({"kind": kind, "step": step, **details})

    with tempfile.TemporaryDirectory(prefix="project-init-fleet-") as temp:
        scratch = Path(temp)
        env = isolated_env(scratch)
        target = scratch / project.root.name
        try:
            source, shadow, profile = materialize(project, target, env, stock_assets)
            record["projection"] = profile
            if launcher is None:
                record["outcome"] = "inventory_only"
                return record
            stages = {}
            record["stages"] = stages
            before = snapshot(target)
            before_settings = settings_context(target)
            ignore_path = target / ".gitignore"
            raw_ignore = ignore_path.read_bytes() if before.get(".gitignore", (None,))[0] == "file" else None
            git_before = shadow.signature()
            baseline_status = shadow.status()

            def launch(step, *flags):
                stages[step] = payload_result = release_call(launcher, payload, target, env, *flags)
                expect(shadow.signature() == git_before, "git_head_or_index_changed", step)
                return payload_result, snapshot(target)

            preview, after = launch("dry_run", "--mode", "migrate", "--dry-run")
            expect(before == after, "dry_run_mutated_worktree", "dry_run", paths=diff(before, after))
            expect(preview["exit"] in {0, 2}, "unexpected_exit", "dry_run", actual=preview["exit"])
            if preview["exit"] not in {0, 2} or before != after:
                return record

            applied, after = launch("apply", "--mode", "migrate")
            expect(applied["exit"] == preview["exit"], "preview_exit_drift", "apply", actual=applied["exit"], expected=preview["exit"])
            if preview["exit"] == 2:
                expect(before == after, "conflict_mutated_worktree", "apply", paths=diff(before, after))
                for step, result in (("dry_run", preview), ("apply", applied)):
                    expect(any(line.startswith("CONFLICT ") for line in result["diagnostic"]),
                           "missing_conflict_diagnosis", step)
                record["outcome"] = "conflict"
                return record
            if applied["exit"] != 0:
                return record

            preview_changes = [(operation, path) for operation, path in preview["plan"] if operation != "KEEP"]
            applied_changes = [(operation, path) for operation, path in applied["plan"] if operation != "KEEP"]
            expect(sorted(preview_changes) == sorted(applied_changes), "preview_plan_drift", "apply")
            expect(preview["profile"] == applied["profile"] and bool(applied["profile"]), "preview_profile_drift", "apply")
            expect(preview["result"] in {"dry-run", "no-op"}, "unknown_result", "dry_run", actual=preview["result"])
            expect(applied["result"] in {"applied", "no-op"}, "unknown_result", "apply", actual=applied["result"])
            journals = new_journals(before, after)
            expected_changes = {path for _, path in applied_changes}
            removed_journal = without_journals(after, journals, before)
            changed = diff(before, removed_journal)
            unexpected = [path for path in changed if path not in expected_changes]
            expect(not unexpected, "unplanned_path_changes", "apply", paths=unexpected)
            for operation, path in applied_changes:
                if operation in {"ADD", "MKDIR"}:
                    kind = "file" if operation == "ADD" else "directory"
                    expect(path not in before and after.get(path, (None,))[0] == kind,
                           "addition_not_materialized", "apply", path=path)
                elif operation == "ARCHIVE":
                    expect(path in before and path not in after, "archive_not_materialized", "apply", path=path)
                    expected = before.get(path, ())
                    saved_archives = [after.get(f"{journal}/archive/{path}", ()) for journal in journals]
                    expect(any(len(saved) == 3 and saved[0] == "file" and saved[2:] == expected[2:]
                               for saved in saved_archives),
                           "archive_content_changed", "apply", path=path)
                elif operation == "UPDATE":
                    expect(path in before and path in after and before[path] != after[path], "update_not_materialized", "apply", path=path)
                    if path in before and path in after:
                        expect(before[path][:2] == after[path][:2], "update_changed_type_or_mode", "apply", path=path)
            protected = [path for path in changed if path in before and path not in MUTABLE
                         and not (before[path][0] == "file" and before[path][2] in stock_assets.legacy.get(path, {}))]
            expect(not protected, "preexisting_path_changed", "apply", paths=protected)
            if raw_ignore is not None and ".gitignore" in changed:
                expect(unmanaged_gitignore(raw_ignore) == unmanaged_gitignore(ignore_path.read_bytes()),
                       "unmanaged_ignore_rule_changed", "apply")
                for path in (".claude/SNAPSHOT.md", "CLAUDE.md", "manifest.md", "AGENTS.md"):
                    ignored = shadow.cmd("check-ignore", "--no-index", "-q", "--", path, check=False)
                    expect(ignored.returncode == 0, "local_framework_path_is_not_ignored", "apply", path=path)
            if before_settings and ".claude/settings.json" in changed:
                after_settings = settings_context(target)
                expect(after_settings is not None, "settings_no_longer_json_object", "apply")
                if after_settings is not None:
                    for key, value in before_settings.items():
                        if key == "hooks" or (key == "permissions" and json_digest(value) in stock_assets.permissions):
                            continue
                        expect(key in after_settings and value == after_settings[key],
                               "custom_setting_changed", "apply", key=key)
                    old_hooks = custom_hook_signatures(before_settings, stock_assets.hooks)
                    current_hooks = custom_hook_signatures(after_settings, stock_assets.hooks)
                    expect(current_hooks is not None, "invalid_hook_settings", "apply")
                    if old_hooks is not None and current_hooks is not None:
                        missing_hooks = old_hooks - current_hooks
                        expect(not missing_hooks, "custom_hook_registration_lost", "apply", count=sum(missing_hooks.values()))
            if applied["result"] == "no-op":
                expect(before == after, "no_op_mutated_worktree", "apply", paths=diff(before, after))
                record["outcome"] = "already_current"
                return record
            expect(len(journals) == 1 and all(f"{path}/journal.json" in after for path in journals),
                   "missing_or_multiple_journals", "apply", paths=sorted(journals))
            if len(journals) == 1:
                journal = next(iter(journals))
                journal_path = target / journal / "journal.json"
                if journal_path.is_file():
                    ignored = shadow.cmd("check-ignore", "-q", "--", f"{journal}/journal.json", check=False)
                    expect(ignored.returncode == 0, "journal_is_not_ignored", "apply", path=journal)
                    manifest = json.loads(journal_path.read_bytes())
                    recorded = {entry["path"]: entry for entry in manifest["entries"]}
                    for operation, path in applied_changes:
                        if operation not in {"UPDATE", "ARCHIVE"} or path not in before:
                            continue
                        prior = before[path]
                        actual = recorded.get(path, {}).get("before")
                        expect(actual == {"mode": prior[1], "sha256": prior[2]},
                               "journal_recorded_wrong_before_state", "apply", path=path)

            again, after_rerun = launch("rerun", "--mode", "migrate")
            expect(again["exit"] == 0 and again["result"] == "no-op", "rerun_not_no_op", "rerun", actual=again["result"])
            expect(after == after_rerun, "rerun_mutated_worktree", "rerun", paths=diff(after, after_rerun))

            rolled_preview, after_preview = launch("rollback_dry_run", "--rollback", "--dry-run")
            expect(rolled_preview["exit"] == 0, "unexpected_exit", "rollback_dry_run", actual=rolled_preview["exit"])
            expect(after_rerun == after_preview, "rollback_dry_run_mutated_worktree", "rollback_dry_run", paths=diff(after_rerun, after_preview))

            rolled, restored = launch("rollback", "--rollback")
            expect(rolled["exit"] == 0 and rolled["result"] == "rolled-back", "rollback_failed", "rollback", actual=rolled["result"])
            expect(rolled["plan"] == rolled_preview["plan"], "rollback_preview_plan_drift", "rollback")
            cleaned = without_journals(restored, journals, before)
            expect(before == cleaned, "rollback_did_not_restore_worktree", "rollback", paths=diff(before, cleaned))
            for journal in journals:
                ignored = shadow.cmd("check-ignore", "-q", "--", f"{journal}/journal.json", check=False)
                expect(ignored.returncode == 0, "journal_is_not_ignored", "rollback", path=journal)
            expected_status = {path: state for path, state in shadow.status().items()
                               if not any(path == journal or path.startswith(journal + "/") for journal in journals)}
            expect(expected_status == baseline_status, "rollback_did_not_restore_status", "rollback")
            record["outcome"] = "migrated_and_rolled_back"
        except (OSError, RuntimeError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired) as error:
            record["defects"].append({"kind": "harness_error", "step": "fixture_or_launcher", "type": type(error).__name__})
            if isinstance(error, RuntimeError):
                record["defects"][-1]["detail"] = str(error)
        finally:
            if "projection" in record:
                try:
                    expect(source.signature() == profile["source"], "source_head_or_index_changed", "source_readback")
                    current = digest(json.dumps(source.status(), sort_keys=True).encode())
                    expect(current == profile["source_status_sha256"], "source_status_changed", "source_readback")
                except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
                    expect(False, "source_readback_failed", "source_readback", type=type(error).__name__)
    return record


def stock_fingerprints(payload):
    if payload is None:
        return StockAssets(set(), {}, {}, {}, None)
    files = {}
    for path in payload.rglob("*"):
        if path.is_file() and not path.is_symlink():
            files[path.relative_to(payload).as_posix()] = digest(path.read_bytes())
    registry = payload / "scripts/lib/legacy-fingerprints.json"
    fingerprints = json.loads(registry.read_bytes()) if registry.is_file() else {}
    return StockAssets(set(files.values()), fingerprints.get("assets", {}), fingerprints.get("hook_matchers", {}),
                       fingerprints.get("broad_permission_blocks", {}), json_digest(files))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sources = parser.add_mutually_exclusive_group(required=True)
    sources.add_argument("--corpus-root", type=Path)
    sources.add_argument("--project", type=Path, action="append", help="Run one explicit independent Git project")
    parser.add_argument("--launcher", type=Path)
    parser.add_argument("--payload", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--only", action="append", help="Only run an exact target label, e.g. Архив/MaaS")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--inventory-only", action="store_true")
    args = parser.parse_args()
    if args.jobs < 1 or args.jobs > 4:
        parser.error("--jobs must be between 1 and 4")
    if not args.inventory_only and (args.launcher is None or args.payload is None):
        parser.error("--launcher and --payload are required for migration runs")

    launcher = args.launcher.resolve() if args.launcher else None
    payload = args.payload.resolve() if args.payload else None
    report = args.report.resolve()
    if report.exists():
        parser.error("use a new report path so prior evidence remains available")
    if not args.inventory_only and (not launcher.is_file() or not (payload / "scripts/migrate.sh").is_file()):
        parser.error("supply the release launcher and unpacked release payload")
    if args.inventory_only:
        launcher = None
    base = args.corpus_root.resolve() if args.corpus_root else None
    if base:
        if any(report.is_relative_to(base / group) for group in GROUPS):
            parser.error("the report must be outside the source corpus")
        targets, exclusions = discover(base)
    else:
        targets, exclusions = [], []
        for path in args.project:
            if not repo_root(path):
                parser.error(f"not an independent Git root: {path}")
            path = path.resolve()
            if report.is_relative_to(path):
                parser.error("the report must be outside each source project")
            targets.append(Target(path, "", path.name))
    if args.only:
        selected = set(args.only)
        missing = selected - {target.label for target in targets}
        if missing:
            parser.error(f"unknown target labels: {', '.join(sorted(missing))}")
        targets = [target for target in targets if target.label in selected]

    stock = stock_fingerprints(payload)
    results = []
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for record in pool.map(lambda target: exercise(target, launcher, payload, stock), targets):
            results.append(record)
            state = "defect" if record["defects"] else record.get("outcome", "unknown")
            print(f"{state}\t{record['target']}", flush=True)

    summary = Counter("defect" if record["defects"] else record.get("outcome", "unknown") for record in results)
    artifact = {
        "corpus": str(base) if base else None, "expected_groups": GROUPS if base else None, "excluded": exclusions,
        "inventory_only": args.inventory_only, "summary": dict(summary), "targets": results,
        "launcher_sha256": digest(launcher.read_bytes()) if launcher else None,
        "payload_fingerprint": stock.payload_fingerprint,
        "projection_limits": [
            "Independent synthetic Git repos. No history, source hooks, remotes or Git config copied.",
            "Ordinary payloads are inert. Known exact stock and screened Markdown are preserved. Settings values are redacted except known schema values.",
            "Project shape copied through depth 4, policy paths through depth 8. Dependency and policy runtime trees are omitted.",
            "Symlink targets are inert. Deep file status is counted even when the path is excluded from the shadow.",
            "No Claude/Codex session, hook, application, external service or production migration exercised.",
        ],
    }
    with report.open("x", encoding="utf-8") as handle:
        json.dump(artifact, handle, ensure_ascii=True, indent=2)
        handle.write("\n")
    print(json.dumps(dict(summary), ensure_ascii=False, sort_keys=True))
    return 1 if summary["defect"] or summary["unknown"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
