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
V640_SOURCE = "332fde623a2f7d568dc3c12a73a23323cfa0ea0d"
V641_SOURCE = "f025e55ee177728c941bb48c8d5c27bfd2ff93f2"
CANONICAL_DOCUMENTS = {
    role: f".claude/{role.upper()}.md"
    for role in ("snapshot", "backlog", "architecture", "invariants")
}
GIT_ENV = {
    **os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
}


def invoke(project, *args, package=PACKAGE, launcher="init-project.sh"):
    return subprocess.run(
        ["bash", str(package / launcher), "--template", str(package), *args],
        cwd=project,
        capture_output=True,
        stdin=subprocess.DEVNULL,
        text=True,
        timeout=30,
    )


def adopt(policy, *, profile="code", repo_access="private-solo", documents=None,
          install="standard", content_type=None, update_hooks=None, retire_legacy=None):
    value = {
        "profile": profile, "repo_access": repo_access,
        "documents": CANONICAL_DOCUMENTS if documents is None else documents,
        "install": install,
    }
    if content_type is not None:
        value["content_type"] = content_type
    if update_hooks is not None:
        value["update_hooks"] = update_hooks
    if retire_legacy is not None:
        value["retire_legacy"] = retire_legacy
    policy.write_text(json.dumps(value), encoding="utf-8")
    return ["--adopt", str(policy)]


def layout(project):
    return {str(path.relative_to(project)) for path in project.rglob("*")}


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


def legacy_file(path, revision=LEGACY_SOURCE):
    result = subprocess.run(
        ["git", "-C", str(SOURCE), "show", f"{revision}:{path}"],
        capture_output=True, env=GIT_ENV, timeout=10,
    )
    if result.returncode != 0:
        raise unittest.SkipTest(f"baseline {revision} missing from local Git: {path}")
    return result.stdout


def legacy_template(destination, revision=V640_SOURCE):
    archive = subprocess.run(
        ["git", "-C", str(SOURCE), "archive", revision],
        capture_output=True, env=GIT_ENV, timeout=10,
    )
    if archive.returncode != 0:
        raise unittest.SkipTest(f"baseline {revision} missing from local Git")
    destination.mkdir()
    subprocess.run(["tar", "-xf", "-", "-C", str(destination)],
                   input=archive.stdout, capture_output=True, check=True, timeout=10)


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
                self.assertIn("RESULT no-op", repeated.stdout)
                self.assertEqual(snapshot(project), before)

    def test_public_launcher_repeats_resumes_and_reinstalls_bootstrap_without_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            applied = invoke(project)
            self.assertEqual(applied.returncode, 0, applied.stdout + applied.stderr)
            self.assertIn("RESULT applied", applied.stdout)
            manifest = project / "manifest.md"
            self.assertTrue(manifest.is_file())
            installed = snapshot(project)
            installed_without_journal = snapshot(project, include_journal=False)
            journal, = (project / ".claude").glob("backup-v6.4-*/journal.json")
            metadata = json.loads(journal.read_text())
            self.assertEqual(metadata["mode"], "init")

            repeated = invoke(project)
            self.assertEqual(repeated.returncode, 0, repeated.stdout + repeated.stderr)
            self.assertIn("RESULT no-op", repeated.stdout)
            self.assertEqual(snapshot(project), installed)

            # Model an interrupted bootstrap with some destinations already written.
            metadata["phase"] = "prepared"
            journal.write_text(json.dumps(metadata))
            manifest.unlink()
            interrupted = snapshot(project)
            preview = invoke(project, "--dry-run")
            self.assertEqual(preview.returncode, 0, preview.stdout + preview.stderr)
            self.assertIn("resuming interrupted installation", preview.stdout)
            self.assertEqual(snapshot(project), interrupted)
            resumed = invoke(project)
            self.assertEqual(resumed.returncode, 0, resumed.stdout + resumed.stderr)
            self.assertIn("resuming interrupted installation", resumed.stdout)
            self.assertEqual(json.loads(journal.read_text())["phase"], "committed")
            self.assertEqual(snapshot(project, include_journal=False), installed_without_journal)

            rolled_back = invoke(project, "--rollback")
            self.assertEqual(rolled_back.returncode, 0, rolled_back.stdout + rolled_back.stderr)
            self.assertEqual(json.loads(journal.read_text())["phase"], "rolled-back")
            self.assertEqual(snapshot(project, include_journal=False), {})
            reinstalled = invoke(project)
            self.assertEqual(reinstalled.returncode, 0, reinstalled.stdout + reinstalled.stderr)
            self.assertIn("RESULT applied", reinstalled.stdout)
            self.assertEqual(snapshot(project, include_journal=False), installed_without_journal)
            self.assertEqual(len(list((project / ".claude").glob("backup-v6.4-*/journal.json"))), 2)

    def test_migration_preserves_index_and_rolls_back_exact_paths(self):
        legacy_path = ".claude/hooks/pre-compact.sh"
        legacy_hook = legacy_file(legacy_path)
        legacy_settings = json.loads(legacy_file(".claude/settings.json"))
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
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
            subprocess.run([*git, "init", "-q"], check=True, env=GIT_ENV)
            subprocess.run([*git, "add", "--", "code.txt"], check=True, env=GIT_ENV)
            (project / "code.txt").write_text("unstaged content")
            (project / "draft.txt").write_text("untracked content")
            index = (project / ".git/index").read_bytes()
            before = snapshot(project)
            policy = adopt(Path(tmp) / "owner policy.json", update_hooks=True, retire_legacy=True)
            args = ["--mode", "migrate", *policy]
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
            journal, = (project / ".claude").glob("backup-v*/journal.json")
            entries = json.loads(journal.read_text())["entries"]
            self.assertIn(".claude/project-init.json", {entry["path"] for entry in entries})

            after = snapshot(project)
            (Path(tmp) / "owner policy.json").unlink()
            again = invoke(project, "--mode", "migrate")
            self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
            self.assertIn("RESULT no-op", again.stdout)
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
            project = Path(tmp) / "project"
            (project / old_hook).parent.mkdir(parents=True)
            (project / old_hook).write_bytes(legacy_file(old_hook))
            original = legacy_file("CLAUDE.md") + b"\n## Product contract\n\nExact local words.\n"
            (project / "CLAUDE.md").write_bytes(original)
            (project / ".claude/settings.json").write_bytes(legacy_file(".claude/settings.json"))
            custom_hook = {"hooks": {"PreCompact": [{"hooks": [{"type": "command",
                "command": "bash", "args": [old_hook]}]}]}}
            local = json.dumps(custom_hook)
            (project / ".claude/settings.local.json").write_text(local)
            policy = adopt(Path(tmp) / "adoption.json", update_hooks=True, retire_legacy=True)
            result = invoke(project, "--mode", "migrate", *policy)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            policy = (project / "CLAUDE.md").read_text()
            self.assertNotIn("автоматический commit tracked", policy)
            self.assertIn("Exact local words.", policy)
            self.assertEqual((project / old_hook).read_bytes(), legacy_file(old_hook))
            self.assertEqual((project / ".claude/settings.local.json").read_text(), local)

    def test_retirement_refuses_to_archive_a_mapped_state_document(self):
        legacy_path = ".claude/protocols/cold-start.md"
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            mapped = project / legacy_path
            mapped.parent.mkdir(parents=True)
            mapped.write_bytes(legacy_file(legacy_path, "v4.0.2"))
            before = snapshot(project)
            before_layout = layout(project)
            external = Path(tmp) / "adoption.json"
            unmapped = adopt(external, documents={}, install=[], retire_legacy=True)
            control = invoke(project, "--mode", "migrate", *unmapped, "--dry-run")
            self.assertEqual(control.returncode, 0, control.stdout + control.stderr)
            self.assertIn(f"PLAN ARCHIVE {legacy_path}", plan_lines(control))
            self.assertEqual(snapshot(project), before)
            self.assertEqual(layout(project), before_layout)

            policy = adopt(external, documents={"snapshot": legacy_path}, install=[], retire_legacy=True)
            for preview in ([], ["--dry-run"]):
                refused = invoke(project, "--mode", "migrate", *policy, *preview)
                self.assertEqual(refused.returncode, 2, refused.stdout + refused.stderr)
                self.assertIn(legacy_path, refused.stdout + refused.stderr)
                self.assertEqual(snapshot(project), before)
                self.assertEqual(layout(project), before_layout)

    def test_hook_updates_preserve_permissions_until_explicitly_selected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "project"
            (project / ".claude").mkdir(parents=True)
            settings = project / ".claude/settings.json"
            original = json.loads(legacy_file(".claude/settings.json"))
            settings.write_text(json.dumps(original))
            policy_path = root / "policy.json"
            args = adopt(policy_path, documents={}, install=[], update_hooks=True)
            applied = invoke(project, "--mode", "migrate", *args)
            self.assertEqual(applied.returncode, 0, applied.stdout + applied.stderr)
            after_hooks = json.loads(settings.read_bytes())
            self.assertEqual(set(after_hooks["hooks"]), {"PostCompact"})
            self.assertEqual(after_hooks["permissions"], original["permissions"])
            policy = json.loads(policy_path.read_text())
            policy["update_hooks"] = False
            policy["remove_stock_permissions"] = True
            policy_path.write_text(json.dumps(policy))
            applied = invoke(project, "--mode", "migrate", *args)
            self.assertEqual(applied.returncode, 0, applied.stdout + applied.stderr)
            self.assertNotIn("permissions", json.loads(settings.read_bytes()))
            self.assertEqual(json.loads(settings.read_bytes())["hooks"], after_hooks["hooks"])
            rolled_back = invoke(project, "--rollback")
            self.assertEqual(rolled_back.returncode, 0, rolled_back.stdout + rolled_back.stderr)
            self.assertEqual(json.loads(settings.read_bytes()), after_hooks)

    def test_no_policy_refuses_even_with_a_profile_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "manifest.md").write_text("project_name=Existing work\nproject_type=code\n")
            (project / "app.py").write_text("# Existing application\n")
            before = snapshot(project)
            before_layout = layout(project)
            for profile_args in ([], ["--mode", "migrate"], ["--mode", "migrate", "--type", "code"]):
                for preview in ([], ["--dry-run"]):
                    with self.subTest(args=profile_args + preview):
                        result = invoke(project, *profile_args, *preview)
                        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                        self.assertIn("--adopt", result.stdout + result.stderr)
                        self.assertEqual(snapshot(project), before)
                        self.assertEqual(layout(project), before_layout)

    def test_explicit_bootstrap_cannot_bypass_policy_in_an_existing_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("# Existing application\n")
            before = snapshot(project)
            before_layout = layout(project)
            for launcher, mode in (("init-project.sh", ["--mode", "init"]),
                                   ("scripts/init-project.sh", [])):
                for preview in ([], ["--dry-run"]):
                    with self.subTest(launcher=launcher, preview=preview):
                        result = invoke(project, *mode, "--type", "code", *preview, launcher=launcher)
                        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                        self.assertIn("--mode migrate", result.stdout + result.stderr)
                        self.assertEqual(snapshot(project), before)
                        self.assertEqual(layout(project), before_layout)

    def test_bootstrap_repeat_cannot_restore_a_removed_asset_without_adoption(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            args = ["--mode", "init", "--type", "code"]
            installed = invoke(project, *args)
            self.assertEqual(installed.returncode, 0, installed.stdout + installed.stderr)
            (project / ".claude/skills/start/SKILL.md").unlink()
            before = snapshot(project)
            before_layout = layout(project)
            result = invoke(project, *args)
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertIn("--mode migrate", result.stdout + result.stderr)
            self.assertEqual(snapshot(project), before)
            self.assertEqual(layout(project), before_layout)

    def test_field_adoption_uses_declared_profile_and_keeps_local_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "field project"
            project.mkdir()
            manifest = b"project_name=Field notes\r\nproject_type=code\r\nowner_note=preserve these bytes\r\n"
            (project / "manifest.md").write_bytes(manifest)
            (project / "app.py").write_text("# Product-specific workflow glue\n")
            docs = {
                "snapshot": "STATUS.md", "backlog": "planning/TODO.md",
                "architecture": "docs/Design Contract.md", "invariants": ".claude/PRODUCT-RULES.md",
            }
            for role, name in docs.items():
                path = project / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(f"# Locally maintained {role}\r\n".encode())
                path.chmod(0o640)
            settings = project / ".claude/settings.json"
            settings.write_text('{"hooks":{"Stop":[{"hooks":[{"type":"command","command":"echo local"}]}]}}\n')
            old_hook = project / ".claude/hooks/pre-compact.sh"
            old_hook.parent.mkdir()
            old_hook.write_bytes(legacy_file(".claude/hooks/pre-compact.sh"))
            local_rule = ".claude/rules/content-quality.md"
            policy_path = Path(tmp) / "proposed adoption.json"
            policy = adopt(policy_path, profile="content", content_type="book",
                           documents=docs, install=[local_rule])
            before = snapshot(project)
            before_layout = layout(project)
            dry = invoke(project, "--mode", "migrate", *policy, "--dry-run")
            self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)
            self.assertEqual(snapshot(project), before)
            self.assertEqual(layout(project), before_layout)
            result = invoke(project, "--mode", "migrate", *policy)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("PROFILE content book", result.stdout)
            self.assertEqual(plan_lines(dry), plan_lines(result))
            current_manifest = (project / "manifest.md").read_bytes()
            self.assertEqual(current_manifest, manifest + b"repo_access=private-solo\r\n")
            adopted = json.loads((project / ".claude/project-init.json").read_text())
            for field, expected in json.loads(policy_path.read_text()).items():
                self.assertEqual(adopted[field], expected, field)

            installed = snapshot(project)
            installed_without_journal = snapshot(project, include_journal=False)
            self.assertEqual(set(installed_without_journal) - set(before),
                             {".claude/.gitignore", ".claude/project-init.json", local_rule})
            self.assertIn(b"backup-", installed_without_journal[".claude/.gitignore"][0])
            for path, original in before.items():
                if path != "manifest.md":
                    self.assertEqual(installed_without_journal[path], original, path)
            self.assertFalse((project / ".claude/skills").exists())
            for canonical_path in CANONICAL_DOCUMENTS.values():
                self.assertFalse((project / canonical_path).exists(), canonical_path)

            policy_path.unlink()
            repeated = invoke(project, "--mode", "migrate")
            self.assertEqual(repeated.returncode, 0, repeated.stdout + repeated.stderr)
            self.assertIn("RESULT no-op", repeated.stdout)
            self.assertEqual(snapshot(project), installed)
            rollback = invoke(project, "--rollback")
            self.assertEqual(rollback.returncode, 0, rollback.stdout + rollback.stderr)
            self.assertEqual(snapshot(project, include_journal=False), before)

    def test_standard_install_templates_only_the_mapped_canonical_documents(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            project.mkdir()
            (project / "STATUS.md").write_bytes(b"# Current operating state\n")
            (project / "Roadmap.txt").write_bytes(b"# Product backlog\n")
            docs = {**CANONICAL_DOCUMENTS, "snapshot": "STATUS.md", "backlog": "Roadmap.txt"}
            policy = adopt(Path(tmp) / "adoption.json", documents=docs)
            installed = invoke(project, "--mode", "migrate", *policy)
            self.assertEqual(installed.returncode, 0, installed.stdout + installed.stderr)
            self.assertTrue((project / ".claude/rules/autonomy.md").is_file())
            for role in ("architecture", "invariants"):
                self.assertTrue((project / CANONICAL_DOCUMENTS[role]).is_file())
            for role in ("snapshot", "backlog"):
                self.assertFalse((project / CANONICAL_DOCUMENTS[role]).exists())
            self.assertEqual((project / "STATUS.md").read_bytes(), b"# Current operating state\n")
            self.assertEqual((project / "Roadmap.txt").read_bytes(), b"# Product backlog\n")

    def test_conflicting_or_duplicate_repository_access_stops_before_any_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            project.mkdir()
            policy = adopt(Path(tmp) / "adoption.json", repo_access="private-shared")
            for declarations in ("repo_access=public\n", "repo_access=private-shared\n" * 2):
                (project / "manifest.md").write_text("project_name=Existing work\n" + declarations)
                before = snapshot(project)
                before_layout = layout(project)
                for preview in ([], ["--dry-run"]):
                    with self.subTest(declarations=declarations, preview=preview):
                        refused = invoke(project, "--mode", "migrate", *policy, *preview)
                        self.assertEqual(refused.returncode, 2, refused.stdout + refused.stderr)
                        self.assertIn("repo_access", refused.stdout + refused.stderr)
                        self.assertEqual(snapshot(project), before)
                        self.assertEqual(layout(project), before_layout)

    def test_malformed_or_duplicate_policy_json_stops_before_any_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            (project / ".claude").mkdir(parents=True)
            (project / "app.py").write_text("# Existing application\n")
            external = Path(tmp) / "proposed adoption.json"
            policy = adopt(external)
            duplicate = external.read_text().replace('"profile": "code"',
                                                       '"profile": "code", "profile": "content"', 1)
            persisted = project / ".claude/project-init.json"
            for invalid, diagnostic in ((duplicate, "duplicate key"), ("{", "project-init.json")):
                for path, opts in ((external, policy), (persisted, [])):
                    path.write_text(invalid)
                    before = snapshot(project)
                    before_layout = layout(project)
                    for preview in ([], ["--dry-run"]):
                        with self.subTest(path=path, diagnostic=diagnostic, preview=preview):
                            refused = invoke(project, "--mode", "migrate", *opts, *preview)
                            self.assertEqual(refused.returncode, 2, refused.stdout + refused.stderr)
                            self.assertIn(diagnostic, refused.stdout + refused.stderr)
                            self.assertEqual(snapshot(project), before)
                            self.assertEqual(layout(project), before_layout)
                    path.unlink()

    def test_exact_v640_stock_rule_upgrades_only_when_selected(self):
        rule = ".claude/rules/context-management.md"
        stock = legacy_file(rule, V640_SOURCE)
        current = (PACKAGE / rule).read_bytes()
        self.assertNotEqual(stock, current)
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            (project / rule).parent.mkdir(parents=True)
            (project / rule).write_bytes(stock)
            before = snapshot(project)
            external = Path(tmp) / "proposed adoption.json"
            policy = adopt(external, documents={}, install=[])
            observed = invoke(project, "--mode", "migrate", *policy)
            self.assertEqual(observed.returncode, 0, observed.stdout + observed.stderr)
            self.assertEqual((project / rule).read_bytes(), stock)
            policy = adopt(external, documents={}, install=[rule])
            applied = invoke(project, "--mode", "migrate", *policy)
            self.assertEqual(applied.returncode, 0, applied.stdout + applied.stderr)
            self.assertEqual((project / rule).read_bytes(), current)
            rolled_back = invoke(project, "--rollback")
            self.assertEqual(rolled_back.returncode, 0, rolled_back.stdout + rolled_back.stderr)
            self.assertEqual((project / rule).read_bytes(), before[rule][0])

    def test_current_rollback_accepts_an_exact_v640_journal(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            project.mkdir()
            (project / "README.md").write_bytes(b"# Owner's document\n")
            before = snapshot(project)
            baseline = Path(tmp) / "v6.4.0 template"
            legacy_template(baseline)
            old = invoke(project, "--mode", "migrate", "--type", "code", package=baseline)
            self.assertEqual(old.returncode, 0, old.stdout + old.stderr)
            journal, = (project / ".claude").glob("backup-v6.4-*/journal.json")
            self.assertEqual(json.loads(journal.read_text())["version"], "6.4.0")
            rolled_back = invoke(project, "--rollback")
            self.assertEqual(rolled_back.returncode, 0, rolled_back.stdout + rolled_back.stderr)
            self.assertEqual(snapshot(project, include_journal=False), before)

    def test_current_rollback_accepts_v641_committed_and_prepared_journals(self):
        with tempfile.TemporaryDirectory() as tmp:
            baseline = Path(tmp) / "v6.4.1 template"
            legacy_template(baseline, V641_SOURCE)
            for phase in ("committed", "prepared"):
                with self.subTest(phase=phase):
                    project = Path(tmp) / phase
                    project.mkdir()
                    (project / "README.md").write_text("# Existing project\n")
                    before = snapshot(project)
                    policy = adopt(Path(tmp) / f"{phase} policy.json")
                    old = invoke(project, "--mode", "migrate", *policy, package=baseline)
                    self.assertEqual(old.returncode, 0, old.stdout + old.stderr)
                    journal, = (project / ".claude").glob("backup-v6.4-*/journal.json")
                    metadata = json.loads(journal.read_text())
                    self.assertEqual(metadata["version"], "6.4.1")
                    if phase == "prepared":
                        metadata["phase"] = phase
                        journal.write_text(json.dumps(metadata))
                        blocked = invoke(project)
                        self.assertEqual(blocked.returncode, 2, blocked.stdout + blocked.stderr)
                        self.assertIn("an older installation was interrupted", blocked.stderr)
                    installed = snapshot(project)
                    preview = invoke(project, "--rollback", "--dry-run")
                    self.assertEqual(preview.returncode, 0, preview.stdout + preview.stderr)
                    self.assertEqual(snapshot(project), installed)
                    rolled_back = invoke(project, "--rollback")
                    self.assertEqual(rolled_back.returncode, 0, rolled_back.stdout + rolled_back.stderr)
                    self.assertEqual(snapshot(project, include_journal=False), before)

    def test_allowlist_rejects_a_product_file_before_any_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            project.mkdir()
            (project / "app.py").write_text("print('product code')\n")
            for path in CANONICAL_DOCUMENTS.values():
                document = project / path
                document.parent.mkdir(exist_ok=True)
                document.write_text("# Existing project document\n")
            policy = adopt(Path(tmp) / "adoption.json",
                           install=[".claude/rules/autonomy.md", "app.py"])
            before = snapshot(project)
            before_layout = layout(project)
            for preview in ([], ["--dry-run"]):
                refused = invoke(project, "--mode", "migrate", *policy, *preview)
                self.assertEqual(refused.returncode, 2, refused.stdout + refused.stderr)
                self.assertIn("app.py", refused.stdout + refused.stderr)
                self.assertEqual(snapshot(project), before)
                self.assertEqual(layout(project), before_layout)

    def test_explicit_private_shared_keeps_framework_state_local(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            project.mkdir()
            original_ignore = b"# Project ignore settings\r\n*.tmp\r\n!docs/source.tmp\r\n"
            (project / ".gitignore").write_bytes(original_ignore)
            git = ["git", "-c", "core.hooksPath=/dev/null", "-C", str(project)]
            subprocess.run([*git, "init", "-q"], check=True, env=GIT_ENV)
            policy = adopt(Path(tmp) / "adoption.json", repo_access="private-shared")
            result = invoke(project, "--mode", "migrate", *policy)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("repo_access=private-shared", (project / "manifest.md").read_text())
            for path in (".claude/SNAPSHOT.md", "CLAUDE.md", "manifest.md", "AGENTS.md"):
                ignored = subprocess.run([*git, "check-ignore", "--quiet", "--", path], env=GIT_ENV)
                self.assertEqual(ignored.returncode, 0, path)
            for path in ("docs/source.tmp", "drafts/chapter.md"):
                included = subprocess.run([*git, "check-ignore", "--quiet", "--", path], env=GIT_ENV)
                self.assertEqual(included.returncode, 1, path)
            self.assertTrue((project / ".gitignore").read_bytes().startswith(original_ignore))
            rollback = invoke(project, "--rollback")
            self.assertEqual(rollback.returncode, 0, rollback.stdout + rollback.stderr)
            self.assertEqual((project / ".gitignore").read_bytes(), original_ignore)

    def test_framework_state_helper_blocks_public_crlf_and_invalid_repository_access(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            git = ["git", "-c", "core.hooksPath=/dev/null", "-C", str(project)]
            subprocess.run([*git, "init", "-q"], check=True, env=GIT_ENV)
            installed = invoke(project)
            self.assertEqual(installed.returncode, 0, installed.stdout + installed.stderr)
            tracked = ".claude/SNAPSHOT.md"
            subprocess.run([*git, "add", "-f", "--", tracked], check=True, env=GIT_ENV)
            index = (project / ".git/index").read_bytes()
            helper = project / "scripts/framework-state-mode.sh"
            for declaration in (b"repo_access=public\r\n", b"repo_access= public \t\r\n",
                                b"repo_access=unknown\n", b"repo_access=private-solo\n" * 2):
                with self.subTest(declaration=declaration):
                    (project / "manifest.md").write_bytes(declaration)
                    before = snapshot(project)
                    allowed = subprocess.run(
                        ["bash", str(helper), "should-commit-framework-state"],
                        cwd=project, env=GIT_ENV, capture_output=True, text=True, timeout=10,
                    )
                    self.assertEqual(allowed.stdout.strip(), "false", allowed.stdout + allowed.stderr)
                    safe = subprocess.run(
                        ["bash", str(helper), "check-safe-mode"],
                        cwd=project, env=GIT_ENV, capture_output=True, text=True, timeout=10,
                    )
                    self.assertEqual(safe.returncode, 2, safe.stdout + safe.stderr)
                    if b"public" in declaration:
                        self.assertEqual(allowed.returncode, 0, allowed.stdout + allowed.stderr)
                        self.assertIn(tracked, safe.stdout + safe.stderr)
                    self.assertEqual(snapshot(project), before)
                    self.assertEqual((project / ".git/index").read_bytes(), index)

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
            project = Path(tmp) / "project"
            (project / ".claude/SNAPSHOT.md").mkdir(parents=True)
            (project / "README.md").write_text("Project description")
            policy = adopt(Path(tmp) / "adoption.json")
            args = ["--mode", "migrate", *policy]
            before = snapshot(project)
            before_layout = layout(project)
            for extra in (["--dry-run"], []):
                invalid = invoke(project, *args, *extra)
                self.assertEqual(invalid.returncode, 2, invalid.stdout + invalid.stderr)
                self.assertIn("SNAPSHOT.md", invalid.stdout + invalid.stderr)
                self.assertEqual(snapshot(project), before)
                self.assertEqual(layout(project), before_layout)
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
