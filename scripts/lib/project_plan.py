"""Read-only project planner shared by bootstrap, upgrade and dry-run."""
from __future__ import annotations

import hashlib
import errno
import json
import os
import re
import stat
from dataclasses import dataclass
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

from merge_claude_md import normalize_title


PROFILES = ("code", "content", "hybrid")
CONTENT_TYPES = ("book", "course", "knowledge-base", "documents", "transcripts", "mixed")
SETTINGS = ".claude/settings.json"
LOCAL_SETTINGS = ".claude/settings.local.json"
MIGRATION_POLICY = ".claude/project-init.json"
DOCUMENTS = {role: f".claude/{role.upper()}.md" for role in (
    "architecture", "backlog", "invariants", "snapshot")}
POST_HOOK = ".claude/hooks/post-compact.sh"
OLD_HOOKS = tuple(".claude/hooks/" + name for name in (
    "pre-compact.sh", "post-tool-checkpoint.sh", "subagent-done.sh"))
BACKUP_IGNORE = "backup-v6.4-*/"
LOCAL_REPO_MODES = ("public", "private-shared")
REPO_MODES = ("private-solo", *LOCAL_REPO_MODES)
PUBLIC_IGNORE_START = b"# >>> framework-public-ignore"
PUBLIC_IGNORE_END = b"# <<< framework-public-ignore"
PRIVATE_FRAMEWORK_PATHS = (b"/.claude/", b"/CLAUDE.md", b"/manifest.md", b"/AGENTS.md")
RETIRED_CLAUDE_SECTIONS = {normalize_title(title) for title in (
    "Подсистемы", "Коммиты", "Агенты", "Назначение этого файла")}
IGNORED_SCAN_DIRS = {
    ".git", ".claude", ".codex", "node_modules", ".venv", "venv", "dist",
    "dist-release", "build", ".next", ".cache", "__pycache__", ".worktrees",
}
CODE_SUFFIXES = set((".py .js .ts .tsx .jsx .mjs .cjs .mts .cts .go .rs .php .sh .rb "
                    ".java .cs .swift .kt").split())
DOC_SUFFIXES = set(".md .txt .rst .adoc .pdf .docx .doc .pptx".split())
CODE_MANIFESTS = {"package.json", "pyproject.toml", "Cargo.toml", "composer.json", "go.mod"}
CONTENT_DIRS = set("content chapters lessons modules courses docs source briefs bible drafts "
                   "templates transcripts assets articles".split())
CODE_DIRS = set("src lib app apps packages pages components tests e2e migrations infra".split())


class Conflict(Exception):
    """Visible preflight conflict. Ordinary project paths have not changed."""


@dataclass(frozen=True)
class File:
    data: bytes
    mode: int = 0o644


@dataclass(frozen=True)
class Change:
    path: str
    before: File | None
    after: File | None
    action: str


def sha(data):
    return hashlib.sha256(data).hexdigest()


def json_digest(value):
    return sha(json.dumps(value, sort_keys=True, separators=(",", ":")).encode())


def json_output(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def json_read(data, path):
    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate key {key!r}")
            result[key] = value
        return result

    def reject_constant(value):
        raise ValueError(value)

    try:
        value = json.loads(data, object_pairs_hook=unique_pairs, parse_constant=reject_constant)
        if not isinstance(value, dict):
            raise ValueError("expected a JSON object")
        return value
    except (ValueError, UnicodeError) as exc:
        raise Conflict(f"{path}: {exc}") from exc


def relative(path):
    parts = PurePosixPath(path).parts
    if not parts or parts[0] == "/" or any(p in {"..", ".", ".git"} for p in parts):
        raise ValueError(f"invalid managed path: {path!r}")
    return parts


def walk_path(root, path):
    """Inspect each ancestor without following a symlink in a managed path."""
    parts = relative(path)
    current = root
    for i, part in enumerate(parts):
        current /= part
        try:
            entry = current.lstat()
        except FileNotFoundError:
            return root / path, None
        if i < len(parts) - 1 and not stat.S_ISDIR(entry.st_mode):
            raise Conflict(f"{current.relative_to(root)}: expected a directory (no symlinks)")
    return current, entry


@contextmanager
def parent_fd(root, path):
    """Open a managed path's parent one directory at a time without following links."""
    *parents, leaf = relative(path)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(root, flags)
    try:
        for component in parents:
            child = os.open(component, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd, leaf
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise Conflict(f"{path}: encountered a symlink or non-directory in managed path") from exc
        raise
    finally:
        os.close(fd)


def read_file(root, path):
    try:
        with parent_fd(root, path) as (parent, name):
            info = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode):
                raise Conflict(f"{path}: expected a regular file (no symlinks)")
            desc = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            with os.fdopen(desc, "rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode):
                    raise Conflict(f"{path}: expected a regular file")
                data = stream.read()
            return File(data, stat.S_IMODE(info.st_mode))
    except FileNotFoundError:
        return None


def is_directory(root, path):
    _, info = walk_path(root, path)
    if info is not None and not stat.S_ISDIR(info.st_mode):
        raise Conflict(f"{path}: expected a directory (no symlinks)")
    return info is not None


def render(data, **fields):
    for key, text in fields.items():
        data = data.replace(("{{" + key + "}}").encode(), text.encode())
    return data


def strip_ending(text):
    return text.replace("\r\n", "\n").rstrip("\n")


def heading_spans(text):
    """H2 spans with original offsets. Never normalize/re-render local content."""
    positions = []
    fence = None
    offset = 0
    for line in text.splitlines(keepends=True):
        m_fence = re.match(r"^\s*(\x60{3}|~~~)", line)
        if m_fence:
            if fence is None:
                fence = m_fence[1]
            elif fence == m_fence[1]:
                fence = None
        elif fence is None:
            heading = re.match(r"^##\s+(.+?)\s*$", line)
            if heading:
                positions.append((normalize_title(heading[1]), offset))
        offset += len(line)
    return [(title, start, positions[i + 1][1] if i + 1 < len(positions) else len(text))
            for i, (title, start) in enumerate(positions)]


def manifest_value(data, key, valid):
    matches = re.findall(rb"^" + key.encode() + rb"=([^\r\n]*)\r?$", data, re.MULTILINE)
    if len(matches) == 1:
        try:
            value = matches[0].decode().strip()
        except UnicodeError:
            return None
        if value in valid:
            return value
    return None


def policy_path(value):
    if not isinstance(value, str) or "\\" in value or any(ord(c) < 32 for c in value):
        raise Conflict("project migration paths must use relative POSIX filenames")
    try:
        canonical = "/".join(relative(value))
    except ValueError as exc:
        raise Conflict(str(exc)) from exc
    if canonical != value:
        raise Conflict(f"use the canonical relative path for {value!r}")
    return value


def migration_policy(data):
    value = json_read(data, MIGRATION_POLICY)
    required = {"profile", "repo_access", "documents", "install"}
    flags = {"update_hooks", "retire_legacy", "remove_stock_permissions"}
    extras = flags | {"content_type"}
    if required - value.keys() or value.keys() - required - extras:
        raise Conflict(f"{MIGRATION_POLICY}: expected {', '.join(sorted(required))}; "
                       f"optional: {', '.join(sorted(extras))}")
    if value["profile"] not in PROFILES or value["repo_access"] not in REPO_MODES:
        raise Conflict(f"{MIGRATION_POLICY}: choose an explicit profile and repo_access")
    if value["profile"] in {"content", "hybrid"}:
        if value.get("content_type") not in CONTENT_TYPES:
            raise Conflict(f"{MIGRATION_POLICY}: content and hybrid require an explicit content_type")
    elif "content_type" in value:
        raise Conflict(f"{MIGRATION_POLICY}: code does not use content_type")
    documents = value["documents"]
    if not isinstance(documents, dict) or documents.keys() - DOCUMENTS.keys():
        raise Conflict(f"{MIGRATION_POLICY}: unknown document role")
    for path in documents.values():
        if PurePosixPath(policy_path(path)).suffix.lower() not in {".md", ".markdown", ".txt"}:
            raise Conflict(f"{path}: expected a Markdown or text document")
        if path.startswith(".claude/backup-v6.4-"):
            raise Conflict(f"{path}: a backup journal cannot serve as a project document")
    install = value["install"]
    if install != "standard":
        if not isinstance(install, list) or len(set(map(policy_path, install))) != len(install):
            raise Conflict(f"{MIGRATION_POLICY}: install must be a list of distinct file paths or 'standard'")
    if any(type(value.get(key, False)) is not bool for key in flags):
        raise Conflict(f"{MIGRATION_POLICY}: optional switches must be booleans")
    return value


def hook_references(value, scripts):
    if isinstance(value, dict):
        return set().union(*(hook_references(child, scripts) for child in value.values()))
    if isinstance(value, list):
        return set().union(*(hook_references(child, scripts) for child in value))
    if isinstance(value, str):
        return {path for path in scripts if PurePosixPath(path).name in value}
    return set()


def local_gitignore(data):
    """Enable only the stock framework paths in the shared-mode ignore block."""
    newline = b"\r\n" if b"\r\n" in data else b"\n"
    lines = data.splitlines(keepends=True)
    begin = end = None
    for i, line in enumerate(lines):
        entry = line.rstrip(b"\r\n")
        if entry == PUBLIC_IGNORE_START:
            begin, end = i, None
        elif begin is not None and entry == PUBLIC_IGNORE_END:
            end = i
    # Prefer the last complete canonical block. When a later negation could
    # override it, a scoped trailing block establishes the desired priority.
    if end is not None and not any(line.startswith(b"!") for line in lines[begin + 1:]):
        required = set(PRIVATE_FRAMEWORK_PATHS)
        body = []
        for line in lines[begin + 1:end]:
            value = line.rstrip(b"\r\n")
            candidate = b"/" + (value[2:] if value.startswith(b"# ") else value).lstrip(b"/")
            if candidate in PRIVATE_FRAMEWORK_PATHS:
                required.discard(candidate)
                if value.startswith(b"# "):
                    line = value[2:] + line[len(value):]
            body.append(line)
        body.extend(path + newline for path in PRIVATE_FRAMEWORK_PATHS if path in required)
        lines[begin + 1:end] = body
        return b"".join(lines)
    block = newline.join((PUBLIC_IGNORE_START, *PRIVATE_FRAMEWORK_PATHS, PUBLIC_IGNORE_END))
    return data + (b"" if data.endswith(newline) or not data else newline) + block + newline


def detect_profile(root, profile, content_type, manifest):
    if profile == "auto":
        profile = manifest_value(manifest, "project_type", PROFILES) or "auto"
    if not content_type:
        content_type = manifest_value(manifest, "content_type", CONTENT_TYPES) or ""
    if profile != "auto" and (profile == "code" or content_type):
        return profile, "" if profile == "code" else content_type
    top_files, top_dirs = set(), set()
    code = docs = 0
    lessons = lectures = sections = False
    for directory, subdirs, filenames in os.walk(root, followlinks=False):
        depth = len(Path(directory).relative_to(root).parts)
        if depth and (".git" in subdirs or ".git" in filenames):
            subdirs[:] = []
            continue
        subdirs[:] = sorted(set(subdirs) - IGNORED_SCAN_DIRS)
        if depth == 0:
            top_files, top_dirs = set(filenames), set(subdirs)
        if depth >= 3:
            subdirs[:] = []
        sections |= any(s.startswith("Section-") for s in subdirs)
        for name in filenames:
            if depth == 0 and name in {"init-project.sh", "AGENTS.md", "CLAUDE.md", "manifest.md"}:
                continue
            suffix = Path(name).suffix.lower()
            code += suffix in CODE_SUFFIXES
            docs += suffix in DOC_SUFFIXES
            lessons |= name.startswith("lesson-") and name.endswith(".md")
            lectures |= "-Lecture-" in name and name.endswith(".md")
    if profile == "auto":
        code_manifest = bool(top_files & CODE_MANIFESTS)
        content_dirs = len(top_dirs & CONTENT_DIRS)
        code_dirs = len(top_dirs & CODE_DIRS)
        content_entry = "INDEX.md" in top_files or bool(top_dirs & {"chapters", "content", "docs"})
        ratio = 100 * docs / max(1, code + docs)
        if code + docs >= 10 or content_dirs >= 2 or code_dirs >= 2:
            if (20 <= ratio <= 80 or (content_dirs >= 2 and code_dirs >= 2)
                    or (code_manifest and content_dirs >= 2)):
                profile = "hybrid"
            elif code_dirs <= 1 and ((ratio >= 70 and content_entry)
                                      or (content_dirs >= 3 and not code_manifest)):
                profile = "content"
        if profile == "auto":
            profile = "code"
    if profile == "code":
        return profile, ""
    if not content_type:
        if sections or lectures:
            content_type = "transcripts"
        elif top_dirs & {"chapters", "briefs", "bible"}:
            content_type = "book"
        elif top_dirs & {"modules", "lessons"} or lessons:
            content_type = "course"
        elif "articles" in top_dirs or ("INDEX.md" in top_files and "categories" in top_dirs):
            content_type = "knowledge-base"
        elif "docs" in top_dirs:
            content_type = "documents"
        else:
            content_type = "mixed"
    return profile, content_type


class Planner:
    def __init__(self, root, source, mode, name, profile, content_type, fingerprints, timestamp,
                 adoption=None):
        self.root = root
        self.source = source
        self.mode = mode
        self.name = name or root.name
        if any(c in self.name for c in "\x00\r\n"):
            raise ValueError("project name must be on a single line")
        self.fingerprints = fingerprints
        self.changes = {}
        self.dirs = set()
        self.notes = {}
        self.observations = {}
        manifest = self.read("manifest.md")
        manifest_bytes = manifest.data if manifest else b""
        policy_file = self.read(MIGRATION_POLICY)
        if mode == "init" and (policy_file or adoption):
            raise Conflict("use --mode migrate for an existing project migration policy")
        self.policy = None
        if mode == "migrate":
            if adoption is None and policy_file is None:
                raise Conflict(f"existing projects require {MIGRATION_POLICY} or --adopt PATH; "
                               "choose the profile, repo_access, document paths and files to install")
            existing = migration_policy(policy_file.data) if policy_file else None
            self.policy = migration_policy(adoption) if adoption is not None else existing
            if self.policy != existing:
                self.schedule(MIGRATION_POLICY, json_output(self.policy))
            if profile not in ("auto", self.policy["profile"]) or (
                    content_type and content_type != self.policy.get("content_type")):
                raise Conflict("command-line profile conflicts with the migration policy")
        self.available = set()
        self.full_install = self.policy is None or self.policy["install"] == "standard"
        self.documents = self.policy["documents"] if self.policy else DOCUMENTS
        if self.policy:
            self.profile = self.policy["profile"]
            self.content_type = self.policy.get("content_type", "")
            self.repo_access = self.policy["repo_access"]
        else:
            self.profile, self.content_type = detect_profile(root, profile, content_type, manifest_bytes)
            self.repo_access = manifest_value(manifest_bytes, "repo_access", REPO_MODES) or "private-solo"
        self.local_mode = self.repo_access in LOCAL_REPO_MODES
        self.fields = {"PROJECT_NAME": self.name, "CONTENT_TYPE": self.content_type,
                       "PROJECT_TYPE": self.profile, "DATE": timestamp}

    def read(self, path):
        if path not in self.observations:
            self.observations[path] = read_file(self.root, path)
        return self.observations[path]

    def directory(self, path):
        parts = relative(path)
        for depth in range(1, len(parts) + 1):
            relative_dir = "/".join(parts[:depth])
            if relative_dir not in self.dirs and not is_directory(self.root, relative_dir):
                self.dirs.add(relative_dir)

    def source_file(self, path):
        result = read_file(self.source, path)
        if result is None:
            raise ValueError(f"payload missing required source {path}")
        return result

    def schedule(self, dest, data, mode=0o644, action=None):
        previous = self.read(dest)
        if data is None:
            if previous is not None:
                self.changes[dest] = Change(dest, previous, None, action or "ARCHIVE")
            return
        current = File(data, previous.mode if previous else mode)
        if current != previous:
            parent = PurePosixPath(dest).parent
            if parent != PurePosixPath("."):
                self.directory(str(parent))
            self.changes[dest] = Change(dest, previous, current, action or (
                "UPDATE" if previous else "ADD"))

    def known(self, dest, contents):
        return sha(contents) in self.fingerprints["assets"].get(dest, {})

    def selected(self, dest):
        self.available.add(dest)
        return self.full_install or dest in self.policy["install"]

    def asset(self, source, dest=None, *, upgrade=True, placeholders=False, executable=False,
              transform=None, required=False):
        dest = dest or source
        if not required and not self.selected(dest):
            return
        packaged = self.source_file(source)
        before = self.read(dest)
        data = render(packaged.data, **self.fields) if placeholders else packaged.data
        if transform:
            data = transform(data)
        if before is None or before.data == data or (upgrade and self.known(dest, before.data)):
            self.schedule(dest, data, 0o755 if executable else 0o644)
        elif upgrade:
            self.notes[dest] = "kept local contents"

    def tree(self, src, dst, *, upgrade=True):
        if not is_directory(self.source, src):
            raise ValueError(f"payload missing required directory {src}")
        for path in sorted((self.source / src).rglob("*")):
            relative_source = str(path.relative_to(self.source))
            relative_dest = str(PurePosixPath(dst, path.relative_to(self.source / src).as_posix()))
            if path.name == ".DS_Store":
                continue
            if path.is_dir() and is_directory(self.source, relative_source):
                if self.full_install:
                    self.directory(relative_dest)
            else:
                self.asset(relative_source, relative_dest, upgrade=upgrade)

    def merge_claude(self, src):
        path = "CLAUDE.md"
        if not self.selected(path):
            return
        template = render(self.source_file(src).data, **self.fields)
        prev = self.read(path)
        if prev is None:
            self.schedule(path, template)
            return
        try:
            local = prev.data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise Conflict(f"{path}: expected UTF-8 Markdown") from exc
        wanted = template.decode("utf-8")
        old_by_title = {}
        for title, start, end in heading_spans(local):
            old_by_title.setdefault(title, []).append((start, end))
        replacements, additions, overlaps = [], [], []
        newline = "\r\n" if "\r\n" in local else "\n"
        for title, start, end in heading_spans(wanted):
            wanted_section = strip_ending(wanted[start:end])
            if title not in old_by_title:
                if not re.search(r"\{\{[^}]+\}\}", wanted_section):
                    additions.append(wanted_section.replace("\n", newline))
                continue
            candidates = old_by_title[title]
            if len(candidates) != 1:
                overlaps.append(title)
                continue
            old_start, old_end = candidates[0]
            section = local[old_start:old_end]
            content = strip_ending(section)
            if wanted_section == content:
                continue
            if sha(content.encode()) in self.fingerprints["claude_sections"].get(title, {}):
                suffix = section[len(section.rstrip("\r\n")):]
                replacements.append((old_start, old_end, wanted_section.replace("\n", newline) + suffix))
            else:
                overlaps.append(title)
        current_titles = {title for title, _, _ in heading_spans(wanted)}
        for title in RETIRED_CLAUDE_SECTIONS - current_titles:
            for start, end in old_by_title.get(title, ()):
                candidate = strip_ending(local[start:end])
                if sha(candidate.encode()) in self.fingerprints["claude_sections"].get(title, {}):
                    replacements.append((start, end, ""))
                else:
                    overlaps.append(title)
        for start, end, section in reversed(sorted(replacements)):
            local = local[:start] + section + local[end:]
        if additions:
            suffix = "" if local.endswith(newline * 2) or not local else (
                newline if local.endswith(newline) else newline * 2)
            local += suffix + (newline * 2).join(additions) + newline
        self.schedule(path, local.encode())
        if overlaps:
            self.notes[path] = "kept local sections: " + ", ".join(sorted(set(overlaps)))

    def gitignore(self):
        target = self.read(".gitignore")
        if self.local_mode or (target is None and not self.policy):
            content = target.data if target else (b"" if self.policy else self.source_file(".gitignore").data)
            self.schedule(".gitignore", local_gitignore(content) if self.local_mode else content)
        # Scope additions to .claude so project-specific ignore rules never
        # need rewriting. Write privacy defaults after any local negations.
        path = ".claude/.gitignore"
        old = self.read(path)
        source = old.data if old else b""
        required = {b"/" + BACKUP_IGNORE.encode(), b"/dialogs/*.jsonl",
                    b"/dialogs/INDEX.md", b"/logs/", b"/settings.local.json"}
        missing = sorted(required - set(source.splitlines()))
        if missing:
            nl = b"\r\n" if b"\r\n" in source else b"\n"
            source += (b"" if source.endswith(nl) or not source else nl) + nl.join(missing) + nl
        self.schedule(path, source)

    def update_settings(self):
        old = self.read(SETTINGS)
        value = json_read(old.data, SETTINGS) if old else {}
        original = json_digest(value)
        if not self.policy or self.policy.get("update_hooks"):
            self.hooks(value)
        if self.policy and self.policy.get("remove_stock_permissions"):
            permissions = value.get("permissions")
            if permissions is not None and json_digest(permissions) in self.fingerprints["broad_permission_blocks"]:
                value.pop("permissions")
            elif permissions is not None:
                self.notes[SETTINGS] = "kept locally configured permissions"
        if original != json_digest(value):
            self.schedule(SETTINGS, json_output(value))

    def hooks(self, value):
        tpl = json_read(self.source_file(SETTINGS).data, f"payload {SETTINGS}")
        desired = tpl["hooks"]["PostCompact"][0]
        existing_hooks = value.get("hooks", {})
        if not isinstance(existing_hooks, dict):
            raise Conflict(f"{SETTINGS}: hooks must be an object")
        for event, groups in existing_hooks.items():
            if not isinstance(groups, list) or any(
                not isinstance(group, dict) or not isinstance(group.get("hooks"), list)
                or any(not isinstance(item, dict) for item in group["hooks"])
                for group in groups
            ):
                raise Conflict(f"{SETTINGS}: {event} must contain hook matcher objects")
        active_scripts = {path: self.read(path) for path in (*OLD_HOOKS, POST_HOOK)}
        known = {path for path, item in active_scripts.items() if item and self.known(path, item.data)}
        default_post = self.source_file(POST_HOOK).data
        custom_post = (active_scripts[POST_HOOK] is not None and POST_HOOK not in known
                       and active_scripts[POST_HOOK].data != default_post)
        # A local override is never edited, archived or copied. A reference
        # to a legacy script is evidence to keep that script for local review.
        _, local_info = walk_path(self.root, LOCAL_SETTINGS)
        if local_info and stat.S_ISREG(local_info.st_mode):
            local_hooks = self.read(LOCAL_SETTINGS)
            try:
                local_value = json_read(local_hooks.data, LOCAL_SETTINGS)
            except Conflict:
                referenced = set(active_scripts)
            else:
                referenced = hook_references(local_value.get("hooks"), active_scripts)
        elif local_info:  # Opaque local/symlinked configuration: assume it may reference any.
            referenced = set(active_scripts)
        else:
            self.read(LOCAL_SETTINGS)
            referenced = set()
        used_post = POST_HOOK in referenced
        updated_hooks = {}
        for event, groups in existing_hooks.items():
            updated_groups = []
            for group in groups:
                actions = []
                for action in group["hooks"]:
                    paths = hook_references(action, active_scripts)
                    path = next(iter(paths)) if len(paths) == 1 else None
                    signature = json_digest({**group, "hooks": [action]})
                    shipped = signature in self.fingerprints["hook_matchers"].get(event, {})
                    remove = (shipped and path in active_scripts
                              and (path in known or active_scripts[path] is None))
                    if path == POST_HOOK and custom_post:
                        remove = False
                    if remove:
                        continue
                    referenced.update(paths)
                    if POST_HOOK in paths and event == "PostCompact":
                        used_post = True
                    actions.append(action)
                if actions or not group["hooks"]:  # preserve empty custom matchers
                    updated_groups.append({**group, "hooks": actions})
            if updated_groups or not groups:
                updated_hooks[event] = updated_groups
        if not used_post and not custom_post:
            updated_hooks.setdefault("PostCompact", []).append(desired)
        if POST_HOOK in referenced and POST_HOOK in known and not any(
            desired in groups for groups in updated_hooks.values()
        ):
            self.notes[POST_HOOK] = "kept for a local hook registration"
        else:
            self.asset(POST_HOOK, executable=True, required=True)
        if custom_post:
            self.notes[POST_HOOK] = "kept local hook; no framework PostCompact added"

        for path in OLD_HOOKS:
            if path in known and path not in referenced:
                self.schedule(path, None)
            elif active_scripts[path] is not None:
                self.notes[path] = "kept local hook or hook referenced by local configuration"

        if updated_hooks or "hooks" in value:
            value["hooks"] = updated_hooks

    def install_manifest(self):
        path = "manifest.md"
        original = self.read(path)
        if original is None:
            source = self.source_file(path).data.replace(
                b"repo_access=private-solo", f"repo_access={self.repo_access}".encode(), 1)
            self.schedule(path, render(source, **self.fields))
            return
        if not self.policy:
            return
        explicit = re.findall(rb"^repo_access=(.*?)\r?$", original.data, re.MULTILINE)
        if explicit:
            if len(explicit) != 1 or manifest_value(original.data, "repo_access", REPO_MODES) != self.repo_access:
                raise Conflict(f"{path}: existing repo_access conflicts with the migration policy; reconcile it explicitly")
            return
        newline = b"\r\n" if b"\r\n" in original.data else b"\n"
        separator = b"" if not original.data or original.data.endswith(newline) else newline
        self.schedule(path, original.data + separator + f"repo_access={self.repo_access}".encode() + newline)

    def install_documents(self):
        for role, path in self.documents.items():
            if path == DOCUMENTS[role]:
                layer = role.upper()
                if self.profile == "content" or (role == "snapshot" and self.profile == "hybrid"):
                    src = f"templates/content/{layer}.md"
                elif role in {"backlog", "snapshot"}:
                    src = f"templates/global/.claude/{layer}.md"
                else:
                    src = path
                self.asset(src, path, upgrade=False, placeholders=True)
            if path not in self.changes and self.read(path) is None:
                raise Conflict(f"{MIGRATION_POLICY}: mapped {role} document is missing: {path}")

    def build(self):
        profile = self.profile
        self.install_manifest()
        self.install_documents()
        if self.full_install:
            for directory in (".claude/logs/sessions", ".claude/logs/migrations", ".claude/logs/errors"):
                self.directory(directory)
        if not self.policy or self.policy.get("update_hooks") or self.policy.get("remove_stock_permissions"):
            self.update_settings()
        self.gitignore()
        for name in ("framework-state-mode", "switch-repo-access", "save-dialogs"):
            self.asset(f"scripts/{name}.sh", executable=True)
        for name in ("autonomy", "delegation", "context-management", "production-safety",
                     "local-first", "logging", "dialog-preservation"):
            self.asset(f".claude/rules/{name}.md")
        self.asset("templates/global/rules/orchestration-model.md", ".claude/rules/orchestration-model.md")
        self.asset("templates/global/skills/handoff/SKILL.md", ".claude/skills/handoff/SKILL.md")
        for name in (".gitkeep", "README.md"):
            self.asset(f".claude/dialogs/{name}")
        self.tree("templates/methodology", "methodology")

        for name in ("start", "finish", "save-dialog"):
            self.asset(f".claude/skills/{name}/SKILL.md")
        self.asset(".claude/agents/researcher/researcher.md")
        if profile in ("code", "hybrid"):
            self.asset(".claude/rules/commit-policy.md")
            for name in ("testing", "playwright", "db-migrate"):
                self.asset(f".claude/skills/{name}/SKILL.md")
            if profile == "code":
                self.asset(".claude/skills/housekeeping/SKILL.md")
            for name in ("implementer", "reviewer"):
                self.asset(f".claude/agents/{name}/{name}.md")
        if profile in ("content", "hybrid"):
            content = "templates/content"
            for name in ("content-commit-policy.md", "content-formats.md", "content-pipeline.md",
                         "content-quality.md", "source-management.md"):
                dest = "commit-policy.md" if name == "content-commit-policy.md" and profile == "content" else name
                self.asset(f"{content}/rules/{name}", f".claude/rules/{dest}")
            for name in ("research", "outline", "write-content", "review-content",
                         "enrich", "content-index", "housekeeping"):
                self.asset(f"{content}/skills/{name}/SKILL.md", f".claude/skills/{name}/SKILL.md")
            for agent in ("writer", "editor", "reviewer"):
                target = "content-reviewer" if profile == "hybrid" and agent == "reviewer" else agent
                transform = (lambda data: data.replace(b"\nname: reviewer\n", b"\nname: content-reviewer\n", 1)
                             ) if target == "content-reviewer" else None
                self.asset(f"{content}/agents/{agent}/{agent}.md", f".claude/agents/{target}/{target}.md",
                           transform=transform)
            self.tree(f"{content}/content-templates", "templates", upgrade=False)
            if self.mode == "init" and self.content_type != "mixed":
                self.tree(f"{content}/starter/{self.content_type}", ".", upgrade=False)
        self.merge_claude("CLAUDE.md" if profile == "code" else "templates/content/CLAUDE.md")
        if not self.full_install:
            unknown = set(self.policy["install"]) - self.available
            if unknown:
                raise Conflict(f"{MIGRATION_POLICY}: paths unavailable for {profile}: {', '.join(sorted(unknown))}")
        if not self.policy or self.policy.get("retire_legacy"):
            self.retire_legacy()
        for role, path in self.documents.items():
            change = self.changes.get(path)
            if change and change.before:
                raise Conflict(f"{path}: selected operation would change the canonical {role} document")
        return self

    def retire_legacy(self):
        for path in sorted(self.fingerprints["assets"]):
            if path.startswith((".claude/commands/", ".claude/protocols/", ".codex/commands/")) or path == ".claude/COMMIT_POLICY.md":
                try:
                    before = self.read(path)
                except Conflict:
                    self.notes[path] = "kept opaque legacy path"
                    continue
                if before:
                    if self.known(path, before.data):
                        self.schedule(path, None)
                    else:
                        self.notes[path] = "kept unrecognized legacy asset"
    def print_plan(self):
        print(f"PROFILE {self.profile}" + (f" {self.content_type}" if self.content_type else ""))
        print(f"REPO_ACCESS {self.repo_access}")
        for path in sorted(self.dirs | self.changes.keys() | self.notes.keys()):
            if path in self.dirs:
                print(f"PLAN MKDIR {path}")
            if path in self.changes:
                print(f"PLAN {self.changes[path].action} {path}")
            if path in self.notes:
                print(f"PLAN KEEP {path} [{self.notes[path]}]")

    def check_observations(self):
        for path, old in self.observations.items():
            if read_file(self.root, path) != old:
                raise Conflict(f"{path}: changed after planning; rerun after review")
        for path in self.dirs:
            if is_directory(self.root, path):
                raise Conflict(f"{path}: created after planning; rerun after review")
