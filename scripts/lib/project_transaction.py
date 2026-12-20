#!/usr/bin/env python3
"""Local framework installer with preview, durable journal, and guarded rollback."""
from __future__ import annotations

import argparse
import errno
import fcntl
import json
import os
import re
import shutil
import signal
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from uuid import uuid4

from project_plan import (
    CONTENT_TYPES, MIGRATION_POLICY, PROFILES, SETTINGS, Change, Conflict, File, Planner,
    is_directory, json_output, json_read, parent_fd, read_file, relative, sha,
)


VERSION = "6.4.1"
PREFIX = "backup-v6.4-"
PHASES = {"prepared", "committed", "rolling-back", "rolled-back"}
ID_PATTERN = re.compile(r"backup-v6\.4-\d{8}T\d{6}\.\d{6}Z-[0-9a-f]{8}")
ENGINE = Path(__file__).resolve().parent
PAYLOAD = ENGINE.parent.parent


def order_directories(paths):
    return sorted(paths, key=lambda path: (len(relative(path)), path))


def order_changes(changes):
    # Install/replace scripts, then update their registrations, then retire
    # proven obsolete scripts. Reversing this order restores dependencies.
    return sorted(changes, key=lambda c: (2 if c.after is None else 1 if c.path == SETTINGS else 0, c.path))


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def sync_tree(path):
    for directory, _, _ in os.walk(path, topdown=False):
        sync_directory(directory)


def exclusive_file(path, data, mode):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fchmod(stream.fileno(), mode)
        os.fsync(stream.fileno())


def atomic(root, path, item, workspace):
    temp = workspace / ("replace-" + uuid4().hex)
    rel = path.relative_to(root).as_posix()
    try:
        exclusive_file(temp, item.data, item.mode)
        with parent_fd(root, rel) as (dest_fd, dest), parent_fd(
                root, temp.relative_to(root).as_posix()) as (work_fd, src):
            os.replace(src, dest, src_dir_fd=work_fd, dst_dir_fd=dest_fd)
            os.fsync(dest_fd)
            if workspace != path.parent:
                os.fsync(work_fd)
    finally:
        temp.unlink(missing_ok=True)


def digest_info(file):
    return {"sha256": sha(file.data), "mode": file.mode} if file is not None else None


def project_identity(root):
    st = root.stat()
    return [st.st_dev, st.st_ino]


def within(root, path):
    return path == root or path.startswith(root + "/")


def package_members(source_rel, destination, *, directories=False):
    source = PAYLOAD / source_rel
    return {
        PurePosixPath(destination, item.relative_to(source).as_posix()).as_posix()
        for item in source.rglob("*")
        if item.name != ".DS_Store" and (item.is_file() or directories and item.is_dir())
    }


def payload_starters():
    result = set()
    for name in CONTENT_TYPES:
        result.update(package_members(f"templates/content/starter/{name}", ".", directories=True))
    return result


def payload_paths():
    paths = {".gitignore", "CLAUDE.md", "manifest.md", ".claude/.gitignore", SETTINGS, MIGRATION_POLICY,
             ".claude/ARCHITECTURE.md", ".claude/BACKLOG.md", ".claude/INVARIANTS.md",
             ".claude/SNAPSHOT.md", ".claude/dialogs/.gitkeep", ".claude/dialogs/README.md",
             ".claude/hooks/post-compact.sh", "scripts/framework-state-mode.sh",
             "scripts/switch-repo-access.sh", "scripts/save-dialogs.sh",
             ".claude/rules/orchestration-model.md", ".claude/skills/handoff/SKILL.md",
             ".claude/agents/content-reviewer/content-reviewer.md"}
    for section in ("agents", "rules", "skills"):
        paths.update(package_members(f".claude/{section}", f".claude/{section}"))
        paths.update(package_members(f"templates/content/{section}", f".claude/{section}"))
    paths.update(package_members("templates/content/content-templates", "templates"))
    paths.update(package_members("templates/methodology", "methodology"))
    return paths


def allowed_entry(path, action, install_paths, fingerprints):
    if action == "ARCHIVE":
        return path in fingerprints["assets"] and (
            path in {".claude/COMMIT_POLICY.md", ".claude/hooks/pre-compact.sh",
                     ".claude/hooks/post-tool-checkpoint.sh", ".claude/hooks/subagent-done.sh"}
            or any(within(prefix, path) for prefix in (
                ".claude/commands", ".codex/commands", ".claude/protocols")))
    return action in {"ADD", "UPDATE"} and path in install_paths


def mkdir(path, mode=0o755):
    path.mkdir(mode=mode)
    sync_directory(path.parent)


def change_directory(root, path, add):
    with parent_fd(root, path) as (parent, name):
        if add:
            os.mkdir(name, mode=0o755, dir_fd=parent)
        else:
            os.rmdir(name, dir_fd=parent)
        os.fsync(parent)


def preflight_writes(root, paths):
    root_device = root.stat().st_dev
    candidates = {root / ".claude"}
    for path in paths:
        candidates.add((root / path).parent)
    for parent in candidates:
        while not parent.exists():
            parent = parent.parent
        if parent.stat().st_dev != root_device:
            raise Conflict(f"{parent.relative_to(root)}: managed paths must share the project filesystem")
        if not os.access(parent, os.W_OK | os.X_OK):
            raise Conflict(f"{parent.relative_to(root)}: directory is not writable")


class Transaction:
    def __init__(self, root, backup, metadata, fingerprints):
        self.root = root
        self.backup = backup
        self.label = backup.relative_to(root).as_posix()
        self.workspace = backup / "work"
        self.metadata = metadata
        self.phase = self.metadata["phase"]
        if (self.metadata.get("schema") != 1 or self.phase not in PHASES
                or self.metadata.get("project_identity") != project_identity(root)
                or self.metadata.get("profile") not in PROFILES
                or self.metadata.get("content_type") not in ("", *CONTENT_TYPES)):
            raise Conflict(f"{self.label}: transaction schema or project identity mismatch")
        if not is_directory(root, self.label + "/work"):
            raise Conflict(f"{self.label}: transaction staging directory is missing")
        self.directories = order_directories(self.metadata["created_directories"])
        self.changes = []
        seen = set()
        starters = payload_starters() if self.metadata.get("mode") == "init" else set()
        install_paths = payload_paths() | starters
        for entry in self.metadata["entries"]:
            path = entry["path"]
            parts = relative(path)
            if path in seen or (parts[0] == ".claude" and len(parts) > 1
                                and parts[1].startswith(PREFIX)):
                raise Conflict(f"{self.label}: invalid duplicate or journal destination")
            seen.add(path)
            if not allowed_entry(path, entry["action"], install_paths, fingerprints):
                raise Conflict(f"{self.label}: path outside framework scope: {path}")
            self.changes.append(Change(path, self.load("before", path, entry["before"]),
                                       self.load("after", path, entry["after"]), entry["action"]))
            if entry["action"] == "ARCHIVE":
                self.load("archive", path, entry["before"])
                if sha(self.changes[-1].before.data) not in fingerprints["assets"][path]:
                    raise Conflict(f"{self.label}: unrecognized archive: {path}")
        for directory in self.directories:
            if not (directory in {".claude/logs", ".claude/logs/errors", ".claude/logs/sessions",
                                  ".claude/logs/migrations"}
                    or directory in starters or any(path.startswith(directory + "/") for path in seen)):
                raise Conflict(f"{self.label}: directory outside framework scope: {directory}")

    def load(self, section, rel, expected):
        if expected is None:
            return None
        saved = read_file(self.root, f"{self.label}/{section}/{rel}")
        if saved is None or sha(saved.data) != expected["sha256"] or not (
                type(expected["mode"]) is int and 0 <= expected["mode"] <= 0o7777):
            raise Conflict(f"{self.label}/{section}/{rel}: backup bytes fail verification")
        return File(saved.data, expected["mode"])

    @classmethod
    def latest(cls, root, fingerprints):
        if not is_directory(root, ".claude"):
            return None
        for candidate in sorted((root / ".claude").glob(PREFIX + "*"), reverse=True):
            if not ID_PATTERN.fullmatch(candidate.name):
                continue
            rel = candidate.relative_to(root).as_posix()
            if not is_directory(root, rel):
                continue
            document = read_file(root, rel + "/journal.json")
            if document:
                backup_stat = candidate.lstat()
                journal_stat = (candidate / "journal.json").lstat()
                if (backup_stat.st_uid != os.geteuid() or journal_stat.st_uid != os.geteuid()
                        or stat.S_IMODE(backup_stat.st_mode) & 0o077 or document.mode & 0o077):
                    raise Conflict(f"{rel}: transaction directory and journal are not private")
                return cls(root, candidate, json_read(document.data, rel + "/journal.json"), fingerprints)
            # No ready journal means no project destination was modified.
        return None

    @classmethod
    def prepare(cls, planner):
        root = planner.root
        planner.check_observations()
        preflight_writes(root, set(planner.changes) | planner.dirs)
        claude = root / ".claude"
        made_claude = not is_directory(root, ".claude")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
        backup = claude / (PREFIX + stamp + "-" + uuid4().hex[:8])
        try:
            if made_claude:
                mkdir(claude)
            mkdir(backup, 0o700)
            # This file protects the archived bytes even after a rollback
            # restores/removes the parent .gitignore, and before data is copied.
            exclusive_file(backup / ".gitignore", b"*\n", 0o600)
            mkdir(backup / "work", 0o700)
            entries = []
            for change in order_changes(planner.changes.values()):
                copies = {"before": change.before, "after": change.after}
                if change.action == "ARCHIVE":
                    copies["archive"] = change.before
                for section, file in copies.items():
                    if file is not None:
                        dest = backup / section / change.path
                        dest.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
                        exclusive_file(dest, file.data, 0o600)
                entries.append({"path": change.path, "action": change.action,
                                "before": digest_info(change.before), "after": digest_info(change.after)})
            sync_tree(backup)
            metadata = {
                "schema": 1, "version": VERSION, "phase": "prepared",
                "project_identity": project_identity(root), "mode": planner.mode,
                "profile": planner.profile, "content_type": planner.content_type,
                "created_directories": order_directories(planner.dirs), "entries": entries,
            }
            atomic(root, backup / "journal.json", File(json_output(metadata), 0o600), backup / "work")
            return cls(root, backup, metadata, planner.fingerprints)
        except BaseException:
            # A prepared journal is sufficient for a later apply/rollback.
            if not (backup / "journal.json").is_file():
                if backup.is_dir():
                    shutil.rmtree(backup)
                if made_claude:
                    try:
                        claude.rmdir()
                    except OSError:
                        pass
            raise

    def set_phase(self, phase):
        self.metadata["phase"] = phase
        atomic(self.root, self.backup / "journal.json",
               File(json_output(self.metadata), 0o600), self.workspace)
        self.phase = phase

    def pending(self, rollback):
        strict = rollback and self.phase == "committed"
        pending = []
        conflicts = []
        ordered = reversed(self.changes) if rollback else self.changes
        for change in ordered:
            try:
                current = read_file(self.root, change.path)
            except Conflict as exc:
                conflicts.append(str(exc))
                continue
            expected, desired = ((change.after, change.before) if rollback else
                                 (change.before, change.after))
            if current != expected and (strict or current != desired):
                conflicts.append(f"{change.path}: changed since {'apply' if rollback else 'journal preparation'}")
            elif current != desired:
                pending.append((change, expected, desired))
        if conflicts:
            raise Conflict("\n".join(conflicts))
        for path in self.directories:
            is_directory(self.root, path)
        preflight_writes(self.root, [c.path for c, _, _ in pending] + self.directories)
        return pending

    def print_recovery(self, pending, rollback):
        for change, _, _ in sorted(pending, key=lambda row: row[0].path):
            action = ("RESTORE" if change.before else "REMOVE") if rollback else change.action
            print(f"PLAN {action} {change.path}")
        for path in self.directories:
            if rollback and path != ".claude" and is_directory(self.root, path):
                print(f"PLAN RMDIR_IF_EMPTY {path}")
            if not rollback and not is_directory(self.root, path):
                print(f"PLAN MKDIR {path}")

    def apply(self, pending, rollback):
        if rollback:
            self.set_phase("rolling-back")
        else:
            for name in self.directories:
                if not is_directory(self.root, name):
                    change_directory(self.root, name, add=True)
        for change, expected, desired in pending:
            if read_file(self.root, change.path) != expected:
                raise Conflict(f"{change.path}: changed during apply; journal {self.label} retained")
            dest = self.root / change.path
            if desired is None:
                with parent_fd(self.root, change.path) as (parent, leaf):
                    os.unlink(leaf, dir_fd=parent)
                    os.fsync(parent)
            else:
                atomic(self.root, dest, desired, self.workspace)
        if rollback:
            for path in reversed(self.directories):
                if path == ".claude":  # Retain the archive and read-only rollback evidence.
                    continue
                try:
                    change_directory(self.root, path, add=False)
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    if exc.errno not in {errno.ENOTEMPTY, errno.EEXIST}:
                        raise
        self.set_phase("rolled-back" if rollback else "committed")


def arguments():
    class Parser(argparse.ArgumentParser):
        def error(self, message):
            raise ValueError(message)

    parser = Parser(description=__doc__.splitlines()[0])
    parser.add_argument("--mode", choices=("auto", "init", "migrate"), default="migrate")
    parser.add_argument("--template", type=Path, default=PAYLOAD)
    parser.add_argument("--name")
    parser.add_argument("--type", choices=("auto", *PROFILES), default="auto")
    parser.add_argument("--content-type", choices=CONTENT_TYPES, default="")
    parser.add_argument("--adopt", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    special = parser.add_mutually_exclusive_group()
    special.add_argument("--rollback", action="store_true")
    special.add_argument("--apply-proposal", action="store_true")
    special.add_argument("--force", action="store_true")
    return parser.parse_args()


def has_project_files(root, transaction):
    for entry in root.iterdir():
        if entry.name in {".git", ".DS_Store", "init-project.sh"}:
            continue
        if entry.name == ".claude" and is_directory(root, ".claude"):
            remaining = list(entry.iterdir())
            if not remaining or (transaction and all(ID_PATTERN.fullmatch(p.name) for p in remaining)):
                continue
        return True
    return False


def run(args, root):
    if args.force:
        raise ValueError("--force is not supported in v6.4; local edits are preserved. Review and resolve them manually.")
    if args.apply_proposal:
        raise ValueError("--apply-proposal is not supported in v6.4; review local sections, edit manually, then rerun --dry-run.")
    fingerprints = json.loads((ENGINE / "legacy-fingerprints.json").read_bytes())
    if fingerprints["format"] != 1:
        raise ValueError("unrecognized legacy fingerprint catalog")
    transaction = Transaction.latest(root, fingerprints)
    if args.mode == "auto":
        if args.rollback or args.adopt or read_file(root, MIGRATION_POLICY):
            args.mode = "migrate"
        elif transaction and transaction.phase == "prepared":
            args.mode = transaction.metadata["mode"]
        elif transaction and transaction.phase == "committed" and transaction.metadata["mode"] == "init":
            args.mode = "init"
        else:
            args.mode = "migrate" if has_project_files(root, transaction) else "init"
    if args.adopt and (args.mode != "migrate" or args.rollback):
        raise ValueError("--adopt is for migration plans, not bootstrap or rollback")
    if args.rollback or (transaction is not None and transaction.phase in {"prepared", "rolling-back"}):
        if transaction is None:
            raise ValueError("no v6.4 transaction to roll back; legacy backup directories were not modified")
        if transaction.phase == "rolled-back":
            print("RESULT no-op (latest transaction already rolled back)")
            return
        if transaction.phase == "rolling-back" and not args.rollback:
            raise Conflict(f"{transaction.label}: rollback interrupted; rerun with --rollback")
        if transaction.phase == "prepared" and not args.rollback:
            if transaction.metadata.get("version") != VERSION:
                raise Conflict(f"{transaction.label}: an older installation was interrupted; preview --rollback first")
            if args.mode != transaction.metadata.get("mode"):
                raise Conflict(f"{transaction.label}: resume with the original mode or use --rollback")
            if args.adopt:
                raise Conflict(f"{transaction.label}: finish or roll back the interrupted transaction before changing policy")
            print(f"NOTE resuming interrupted installation {transaction.label}")
        pending = transaction.pending(args.rollback)
        transaction.print_recovery(pending, args.rollback)
        if args.dry_run:
            print("RESULT dry-run")
            return
        transaction.apply(pending, args.rollback)
        print(f"RESULT {'rolled-back' if args.rollback else 'applied'} {transaction.label}")
        return
    init_resume = False
    if args.mode == "init" and has_project_files(root, transaction):
        if not (transaction and transaction.phase == "committed" and transaction.metadata.get("mode") == "init"):
            raise Conflict("bootstrap requires an empty project; use --mode migrate with a migration policy")
        init_resume = True
    source = args.template.resolve(strict=True)
    if not source.is_dir() or source == root:
        raise ValueError("template must be a separate framework checkout or unpacked release")
    adoption = args.adopt.read_bytes() if args.adopt else None
    planner = Planner(root, source, args.mode, args.name, args.type, args.content_type,
                      fingerprints, datetime.now(timezone.utc).date().isoformat(),
                      adoption=adoption).build()
    if planner.changes or planner.dirs:
        if init_resume:
            raise Conflict("bootstrap already ran for this project; use --mode migrate with a migration policy")
        preflight_writes(root, set(planner.changes) | planner.dirs)
    planner.print_plan()
    if not planner.changes and not planner.dirs:
        print("RESULT no-op")
    elif args.dry_run:
        print("RESULT dry-run")
    else:
        transaction = Transaction.prepare(planner)
        transaction.apply(transaction.pending(False), False)
        print(f"RESULT applied {transaction.label}")


def main():
    try:
        args = arguments()
    except ValueError as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 1
    root = Path.cwd().resolve()
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, (fcntl.LOCK_SH if args.dry_run else fcntl.LOCK_EX) | fcntl.LOCK_NB)
    except BlockingIOError:
        print("CONFLICT another framework transaction is running for this project", file=sys.stderr)
        os.close(fd)
        return 2

    def interrupted(_sig, _frame):
        raise KeyboardInterrupt()

    signal.signal(signal.SIGTERM, interrupted)
    try:
        run(args, root)
        return 0
    except Conflict as exc:
        for line in str(exc).splitlines():
            print(f"CONFLICT {line}", file=sys.stderr)
        return 2
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("ERROR interrupted; rerun to resume or use --rollback if a journal was prepared", file=sys.stderr)
        return 1
    finally:
        os.close(fd)


if __name__ == "__main__":
    sys.exit(main())
