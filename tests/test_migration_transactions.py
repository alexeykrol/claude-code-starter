"""Verify installation and migration against disposable local projects."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1]
PACKAGE = Path(os.environ.get("STARTER_TEST_PACKAGE", SOURCE)).resolve()
LEGACY_SOURCE = "cac59bd"


def invoke(project, *args):
    return subprocess.run(
        ["bash", str(PACKAGE / "init-project.sh"), "--template", str(PACKAGE), *args],
        cwd=project,
        capture_output=True,
        text=True,
        timeout=30,
    )


def snapshot(project, *, include_journal=True):
    files = {}
    for path in project.rglob("*"):
        relative = path.relative_to(project)
        if relative.parts[0] == ".git" or not path.is_file():
            continue
        retired = (len(relative.parts) >= 2 and relative.parts[0] == ".claude"
                   and relative.parts[1].startswith("backup-v6.4-"))
        if retired and not include_journal:
            continue
        files[str(relative)] = (path.read_bytes(), path.stat().st_mode & 0o777)
    return files


def plan_lines(process):
    return [line for line in process.stdout.splitlines() if line.startswith("PLAN ")]


def legacy_file(path):
    result = subprocess.run(
        ["git", "-C", str(SOURCE), "show", f"{LEGACY_SOURCE}:{path}"],
        capture_output=True,
    )
    if result.returncode != 0:
        raise unittest.SkipTest(f"v6.3 baseline missing from local Git: {path}")
    return result.stdout


class MigrationTransactions(unittest.TestCase):
    def test_fresh_profiles_have_safe_hooks_and_repeat_cleanly(self):
        for profile in ("code", "content", "hybrid"):
            with self.subTest(profile=profile), tempfile.TemporaryDirectory(prefix="Проект с пробелом ") as tmp:
                project = Path(tmp)
                args = ["--mode", "init", "--type", profile, "--name", "Learning project"]
                if profile in {"content", "hybrid"}:
                    args.extend(["--content-type", "book"])
                dry = invoke(project, *args, "--dry-run")
                self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)
                self.assertEqual(list(project.iterdir()), [])
                applied = invoke(project, *args)
                self.assertEqual(applied.returncode, 0, applied.stdout + applied.stderr)
                self.assertEqual(plan_lines(dry), plan_lines(applied))
                self.assertTrue(plan_lines(applied))
                for name in ("SNAPSHOT", "BACKLOG", "ARCHITECTURE", "INVARIANTS"):
                    self.assertTrue((project / ".claude" / f"{name}.md").is_file())
                self.assertNotIn("релиз v6.3", (project / ".claude/SNAPSHOT.md").read_text())
                settings = json.loads((project / ".claude/settings.json").read_text())
                self.assertEqual(set(settings.get("hooks", {})), {"PostCompact"})
                self.assertNotIn("Bash(*)", settings.get("permissions", {}).get("allow", []))
                if profile == "hybrid":
                    reviewer = project / ".claude/agents/content-reviewer/content-reviewer.md"
                    self.assertIn("\nname: content-reviewer\n", reviewer.read_text())
                before = snapshot(project)
                recovery = subprocess.run(
                    ["bash", ".claude/hooks/post-compact.sh"],
                    cwd=project, capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(recovery.returncode, 0, recovery.stdout + recovery.stderr)
                self.assertIn("SNAPSHOT.md", recovery.stdout)
                self.assertLess(len(recovery.stdout.splitlines()), 4)
                self.assertEqual(snapshot(project), before)
                repeated = invoke(project, *args)
                self.assertEqual(repeated.returncode, 0, repeated.stdout + repeated.stderr)
                self.assertEqual(snapshot(project), before)

    def test_migration_preserves_index_and_rolls_back_exact_paths(self):
        legacy_path = ".claude/hooks/pre-compact.sh"
        legacy_hook = legacy_file(legacy_path)
        legacy_settings = json.loads(legacy_file(".claude/settings.json"))
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / legacy_path).parent.mkdir(parents=True)
            (project / legacy_path).write_bytes(legacy_hook)
            (project / legacy_path).chmod(0o755)
            custom_registration = {"matcher": "Read", "hooks": [
                {"type": "command", "command": "printf custom"}]}
            legacy_settings["hooks"]["PreCompact"].append(custom_registration)
            legacy_settings["description"] = "under the owner's control"
            (project / ".claude/settings.json").write_text(json.dumps(legacy_settings))
            (project / ".claude/settings.local.json").write_text('{"testKey":true}\n')
            (project / "CLAUDE.md").write_text("# Product\n\n## Product decisions\n\nKeep my exact decision.\n")
            (project / "code.txt").write_text("staged content")
            git = ["git", "-c", "core.hooksPath=/dev/null", "-C", str(project)]
            subprocess.run([*git, "init", "-q"], check=True)
            subprocess.run([*git, "add", "--", "code.txt"], check=True)
            (project / "code.txt").write_text("unstaged content")
            (project / "draft.txt").write_text("untracked content")
            index = (project / ".git/index").read_bytes()
            before = snapshot(project)
            args = ["--mode", "migrate", "--type", "code"]
            dry = invoke(project, *args, "--dry-run")
            self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)
            self.assertEqual(snapshot(project), before)
            applied = invoke(project, *args)
            self.assertEqual(applied.returncode, 0, applied.stdout + applied.stderr)
            self.assertEqual(plan_lines(dry), plan_lines(applied))
            self.assertEqual((project / ".git/index").read_bytes(), index)
            self.assertEqual((project / "code.txt").read_text(), "unstaged content")
            self.assertEqual((project / "draft.txt").read_text(), "untracked content")
            self.assertEqual((project / ".claude/settings.local.json").read_text(),
                             '{"testKey":true}\n')
            clean = json.loads((project / ".claude/settings.json").read_text())
            self.assertEqual(clean["description"], legacy_settings["description"])
            self.assertEqual(clean["hooks"]["PreCompact"], [custom_registration])
            self.assertFalse((project / legacy_path).exists())
            self.assertIn("Keep my exact decision.", (project / "CLAUDE.md").read_text())

            after = snapshot(project)
            again = invoke(project, *args)
            self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
            self.assertEqual(snapshot(project), after)
            rollback = invoke(project, "--rollback")
            self.assertEqual(rollback.returncode, 0, rollback.stdout + rollback.stderr)
            self.assertEqual(snapshot(project, include_journal=False), before)
            self.assertEqual((project / ".git/index").read_bytes(), index)

    def test_rollback_protects_a_subsequent_edit(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            installed = invoke(project, "--mode", "init", "--type", "code")
            self.assertEqual(installed.returncode, 0, installed.stdout + installed.stderr)
            (project / "CLAUDE.md").write_text("My decision after the installation.\n")
            before = snapshot(project)
            refused = invoke(project, "--rollback")
            self.assertEqual(refused.returncode, 2, refused.stdout + refused.stderr)
            self.assertEqual(snapshot(project), before)

    def test_legacy_policy_retires_only_stock_and_keeps_a_wrapped_hook(self):
        old_hook = ".claude/hooks/pre-compact.sh"
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / old_hook).parent.mkdir(parents=True)
            (project / old_hook).write_bytes(legacy_file(old_hook))
            original = legacy_file("CLAUDE.md") + b"\n## Product contract\n\nExact local words.\n"
            (project / "CLAUDE.md").write_bytes(original)
            (project / ".claude/settings.json").write_bytes(legacy_file(".claude/settings.json"))
            custom_hook = {"hooks": {"PreCompact": [{"hooks": [{"type": "command",
                "command": "bash", "args": [old_hook]}]}]}}
            local = json.dumps(custom_hook)
            (project / ".claude/settings.local.json").write_text(local)
            result = invoke(project, "--mode", "migrate", "--type", "code")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            policy = (project / "CLAUDE.md").read_text()
            self.assertNotIn("автоматический commit tracked", policy)
            self.assertIn("Exact local words.", policy)
            self.assertEqual((project / old_hook).read_bytes(), legacy_file(old_hook))
            self.assertEqual((project / ".claude/settings.local.json").read_text(), local)

    def test_auto_profile_stays_stable_with_an_existing_unclassified_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            manifest = "project_name=Existing work\nrepo_access=private-solo\n"
            (project / "manifest.md").write_text(manifest)
            (project / "app.py").write_text("# Existing application\n")
            for index in range(4):
                (project / f"notes-{index}.md").write_text("# Existing documentation\n")
            before = snapshot(project)
            result = invoke(project, "--mode", "migrate")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual((project / "manifest.md").read_text(), manifest)
            installed = snapshot(project)
            repeated = invoke(project, "--mode", "migrate")
            self.assertEqual(repeated.returncode, 0, repeated.stdout + repeated.stderr)
            self.assertIn("RESULT no-op", repeated.stdout)
            self.assertEqual(snapshot(project), installed)
            rollback = invoke(project, "--rollback")
            self.assertEqual(rollback.returncode, 0, rollback.stdout + rollback.stderr)
            self.assertEqual(snapshot(project, include_journal=False), before)

    def test_existing_project_defaults_to_local_framework_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            original_ignore = b"# Project ignore settings\r\n*.tmp\r\n!docs/source.tmp\r\n"
            (project / ".gitignore").write_bytes(original_ignore)
            git = ["git", "-c", "core.hooksPath=/dev/null", "-C", str(project)]
            subprocess.run([*git, "init", "-q"], check=True)
            result = invoke(project, "--mode", "migrate", "--type", "code")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("repo_access=private-shared", (project / "manifest.md").read_text())
            for path in (".claude/SNAPSHOT.md", "CLAUDE.md", "manifest.md", "AGENTS.md"):
                ignored = subprocess.run([*git, "check-ignore", "--quiet", "--", path])
                self.assertEqual(ignored.returncode, 0, path)
            for path in ("docs/source.tmp", "drafts/chapter.md"):
                included = subprocess.run([*git, "check-ignore", "--quiet", "--", path])
                self.assertEqual(included.returncode, 1, path)
            self.assertTrue((project / ".gitignore").read_bytes().startswith(original_ignore))
            rollback = invoke(project, "--rollback")
            self.assertEqual(rollback.returncode, 0, rollback.stdout + rollback.stderr)
            self.assertEqual((project / ".gitignore").read_bytes(), original_ignore)

    def test_journal_cannot_target_an_unmanaged_product_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            installed = invoke(project, "--mode", "init", "--type", "code")
            self.assertEqual(installed.returncode, 0, installed.stdout + installed.stderr)
            journal, = (project / ".claude").glob("backup-v6.4-*/journal.json")
            metadata = json.loads(journal.read_text())
            data = b"project code\n"
            product = project / "production.py"
            product.write_bytes(data)
            template_entry = next(entry for entry in metadata["entries"] if entry["path"] == "CLAUDE.md")
            fake_entry = {"path": product.name, "action": "ADD", "before": None,
                          "after": {**template_entry["after"], "sha256": sha256(data).hexdigest()}}
            metadata["entries"].append(fake_entry)
            (journal.parent / "after" / product.name).write_bytes(data)
            journal.write_text(json.dumps(metadata))
            before = snapshot(project)
            rollback = invoke(project, "--rollback")
            self.assertNotEqual(rollback.returncode, 0, rollback.stdout + rollback.stderr)
            self.assertEqual(snapshot(project), before)

    def test_conflicting_path_stops_before_any_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / ".claude/SNAPSHOT.md").mkdir(parents=True)
            (project / "README.md").write_text("Project description")
            args = ["--mode", "migrate", "--type", "code"]
            before = snapshot(project)
            for extra in (["--dry-run"], []):
                invalid = invoke(project, *args, *extra)
                self.assertEqual(invalid.returncode, 2, invalid.stdout + invalid.stderr)
                self.assertIn("SNAPSHOT.md", invalid.stdout + invalid.stderr)
                self.assertEqual(snapshot(project), before)
                self.assertTrue((project / ".claude/SNAPSHOT.md").is_dir())

    def test_save_dialog_can_copy_only_the_requested_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            sandbox = Path(tmp).resolve()
            project = sandbox / "workspace"
            project.mkdir()
            config = sandbox / "claude config"
            encoded = str(project).replace("/", "-").replace("_", "-")
            sessions = config / "projects" / encoded
            sessions.mkdir(parents=True)
            (sessions / "12345678-aaaa.jsonl").write_text('{"test":"selected"}\n')
            (sessions / "87654321-bbbb.jsonl").write_text('{"test":"unrelated"}\n')
            script = str(PACKAGE / "scripts/save-dialogs.sh")
            result = subprocess.run(
                ["bash", script, "--session", "12345678-aaaa", "--note", "test | passed"],
                cwd=project, env={**os.environ, "CLAUDE_CONFIG_DIR": str(config)},
                capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            archive = project / ".claude/dialogs"
            saved = list(archive.glob("*.jsonl"))
            self.assertEqual(len(saved), 1)
            self.assertEqual(saved[0].read_text(), '{"test":"selected"}\n')
            self.assertEqual(saved[0].stat().st_mode & 0o777, 0o600)
            self.assertIn(r"test \| passed", (archive / "INDEX.md").read_text())


if __name__ == "__main__":
    unittest.main()
