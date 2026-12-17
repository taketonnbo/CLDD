#!/usr/bin/env python3
"""Unit tests for init_project.py."""

from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "core" / "tools"))

import init_project as init_mod  # noqa: E402
from cldd_config import load_cldd_config  # noqa: E402


class TestInitProject(unittest.TestCase):
    """Tests for fresh initialization, non-destructive behavior, dry-run, and --update."""

    def test_fresh_init_ja_non_interactive(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "sample_ja"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = init_mod.main(
                    [
                        "--target",
                        str(target),
                        "--name",
                        "Sample JA App",
                        "--lang",
                        "ja",
                        "--base-branch",
                        "develop",
                        "--autonomous-mode",
                        "epic_manual_merge",
                        "--non-interactive",
                    ]
                )
            self.assertEqual(rc, 0)

            # Verify Core files & manifest
            self.assertTrue((target / ".cldd" / "tools" / "cldd_config.py").is_file())
            manifest_path = target / ".cldd" / "manifest.json"
            self.assertTrue(manifest_path.is_file())
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["schema_version"], 1)
            self.assertIn(".cldd/tools/cldd_config.py", manifest["managed_files"])

            # Verify project-specific & ja spec skeleton files
            for rel in (
                "cldd.yml",
                "AGENTS.md",
                ".agents/rules/project_rules.md",
                "設計/spec_map.json",
                "設計/index.md",
                "設計/原典/index.md",
                "設計/原典/共通/.gitkeep",
                "設計/原典/機能要件/.gitkeep",
                "設計/原典_draft/.gitkeep",
                "設計/基本設計/index.md",
                "設計/詳細設計/index.md",
            ):
                self.assertTrue((target / rel).is_file(), f"Missing generated file: {rel}")

            # Generated cldd.yml must load cleanly via cldd_config
            cfg = load_cldd_config(target)
            self.assertTrue(cfg["_meta"]["loaded_from_file"])
            self.assertEqual(cfg["project"]["name"], "Sample JA App")
            self.assertEqual(cfg["project"]["default_branch"], "develop")
            self.assertEqual(cfg["spec"]["language"], "ja")
            self.assertEqual(cfg["spec"]["canon_dir"], "設計/原典")
            self.assertEqual(cfg["loop"]["autonomous_mode"], "epic_manual_merge")

            # .gitignore updated
            gitignore_text = (target / ".gitignore").read_text(encoding="utf-8")
            self.assertIn(".agent_worktrees/", gitignore_text)
            self.assertIn(".agent_logs/", gitignore_text)

    def test_fresh_init_en_non_interactive(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "sample_en"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = init_mod.main(
                    [
                        "--target",
                        str(target),
                        "--name",
                        'App "Quoted"',
                        "--lang",
                        "en",
                        "--base-branch",
                        "main",
                        "--autonomous-mode",
                        "full_auto",
                        "--non-interactive",
                    ]
                )
            self.assertEqual(rc, 0)

            for rel in (
                "cldd.yml",
                "AGENTS.md",
                ".agents/rules/project_rules.md",
                "docs/specs/spec_map.json",
                "docs/specs/index.md",
                "docs/specs/canon/index.md",
                "docs/specs/canon/common/.gitkeep",
                "docs/specs/canon/requirements/.gitkeep",
                "docs/specs/canon_draft/.gitkeep",
                "docs/specs/basic_design/index.md",
                "docs/specs/detailed_design/index.md",
            ):
                self.assertTrue((target / rel).is_file(), f"Missing generated file: {rel}")

            cfg = load_cldd_config(target)
            self.assertEqual(cfg["project"]["name"], 'App "Quoted"')
            self.assertEqual(cfg["spec"]["language"], "en")
            self.assertEqual(cfg["spec"]["canon_dir"], "docs/specs/canon")
            self.assertEqual(cfg["spec"]["canon_subdirs"], ["common", "requirements"])
            self.assertEqual(cfg["loop"]["autonomous_mode"], "full_auto")

            spec_map = json.loads(
                (target / "docs/specs/spec_map.json").read_text(encoding="utf-8")
            )
            self.assertIn('App "Quoted"', spec_map["description"])

    def test_non_destructive_init_preserves_existing_files_and_gitignore(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "existing_repo"
            target.mkdir()
            (target / "AGENTS.md").write_text("# Custom Existing Guide\n", encoding="utf-8")
            (target / ".gitignore").write_text("node_modules/\n.agent_logs/\n", encoding="utf-8")

            report = init_mod.init_project(
                target=target,
                name="existing",
                lang="ja",
                base_branch="main",
                autonomous_mode="epic_manual_merge",
            )
            self.assertIn("AGENTS.md", report.skipped)
            self.assertEqual(
                (target / "AGENTS.md").read_text(encoding="utf-8"),
                "# Custom Existing Guide\n",
            )
            gitignore_lines = (target / ".gitignore").read_text(encoding="utf-8").splitlines()
            self.assertIn("node_modules/", gitignore_lines)
            self.assertEqual(gitignore_lines.count(".agent_logs/"), 1)
            self.assertEqual(gitignore_lines.count(".agent_worktrees/"), 1)

            # With force=True, existing project file is overwritten
            report_force = init_mod.init_project(
                target=target,
                name="existing",
                lang="ja",
                base_branch="main",
                autonomous_mode="epic_manual_merge",
                force=True,
            )
            self.assertIn("AGENTS.md", report_force.updated)
            self.assertIn("existing — AI Agent Guide", (target / "AGENTS.md").read_text(encoding="utf-8"))

    def test_dry_run_makes_no_filesystem_changes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "dry_run_repo"
            report = init_mod.init_project(
                target=target,
                name="dry",
                lang="en",
                base_branch="main",
                autonomous_mode="epic_manual_merge",
                dry_run=True,
            )
            self.assertTrue(report.dry_run)
            self.assertFalse(target.exists())
            self.assertIn("cldd.yml", report.created)

    def test_update_mode_updates_core_only_and_protects_project_and_local_edits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_cldd = tmp_path / "fake_cldd"
            shutil.copytree(REPO_ROOT / "core", fake_cldd / "core")

            # Seed extra core rule & skill files
            rules_dir = fake_cldd / "core" / "rules"
            rules_dir.mkdir(parents=True, exist_ok=True)
            (rules_dir / "cldd_rules.md").write_text("v1 rules\n", encoding="utf-8")
            (rules_dir / "cldd_obsolete.md").write_text("obsolete v1\n", encoding="utf-8")

            skills_dir = fake_cldd / "core" / "skills" / "sample-skill"
            skills_dir.mkdir(parents=True, exist_ok=True)
            (skills_dir / "SKILL.md").write_text("skill v1\n", encoding="utf-8")

            target = tmp_path / "consumer_repo"
            init_mod.init_project(
                target=target,
                name="consumer",
                lang="ja",
                base_branch="main",
                autonomous_mode="epic_manual_merge",
                cldd_root=fake_cldd,
            )

            # User customizes project-specific files
            (target / "cldd.yml").write_text(
                "schema_version: 1\nproject:\n  name: custom-user-edit\n",
                encoding="utf-8",
            )
            (target / "AGENTS.md").write_text("# User AGENTS\n", encoding="utf-8")
            (target / ".agents" / "rules" / "project_rules.md").write_text(
                "# User Project Rules\n", encoding="utf-8"
            )
            (target / "設計" / "index.md").write_text("# User Spec Index\n", encoding="utf-8")

            # User also modifies one Core file locally
            (target / ".agents" / "skills" / "sample-skill" / "SKILL.md").write_text(
                "user local skill tweak\n", encoding="utf-8"
            )

            # Upstream CLDD updates cldd_rules.md, removes cldd_obsolete.md, adds cldd_new.md, updates skill
            (rules_dir / "cldd_rules.md").write_text("v2 rules\n", encoding="utf-8")
            (rules_dir / "cldd_obsolete.md").unlink()
            (rules_dir / "cldd_new.md").write_text("new rule v2\n", encoding="utf-8")
            (skills_dir / "SKILL.md").write_text("skill v2\n", encoding="utf-8")

            # Run --update without --force
            report = init_mod.update_project(target=target, cldd_root=fake_cldd)
            self.assertIn(".agents/rules/cldd_rules.md", report.updated)
            self.assertIn(".agents/rules/cldd_new.md", report.created)
            self.assertIn(".agents/rules/cldd_obsolete.md", report.removed)
            self.assertIn(".agents/skills/sample-skill/SKILL.md", report.skipped)
            self.assertTrue(any("Local modification" in w for w in report.warnings))

            # Verify Core sync results
            self.assertEqual(
                (target / ".agents" / "rules" / "cldd_rules.md").read_text(encoding="utf-8"),
                "v2 rules\n",
            )
            self.assertTrue((target / ".agents" / "rules" / "cldd_new.md").is_file())
            self.assertFalse((target / ".agents" / "rules" / "cldd_obsolete.md").exists())
            # Locally modified Core file preserved without --force
            self.assertEqual(
                (target / ".agents" / "skills" / "sample-skill" / "SKILL.md").read_text(
                    encoding="utf-8"
                ),
                "user local skill tweak\n",
            )

            # Verify project-specific files were NOT touched
            self.assertIn("custom-user-edit", (target / "cldd.yml").read_text(encoding="utf-8"))
            self.assertEqual((target / "AGENTS.md").read_text(encoding="utf-8"), "# User AGENTS\n")
            self.assertEqual(
                (target / ".agents" / "rules" / "project_rules.md").read_text(encoding="utf-8"),
                "# User Project Rules\n",
            )
            self.assertEqual(
                (target / "設計" / "index.md").read_text(encoding="utf-8"),
                "# User Spec Index\n",
            )

            # Now run --update --force: Core file overwritten, project files STILL preserved
            report_force = init_mod.update_project(
                target=target, force=True, cldd_root=fake_cldd
            )
            self.assertIn(".agents/skills/sample-skill/SKILL.md", report_force.updated)
            self.assertEqual(
                (target / ".agents" / "skills" / "sample-skill" / "SKILL.md").read_text(
                    encoding="utf-8"
                ),
                "skill v2\n",
            )
            self.assertEqual((target / "AGENTS.md").read_text(encoding="utf-8"), "# User AGENTS\n")

    def test_update_without_manifest_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                rc = init_mod.main(["--target", tmp, "--update"])
            self.assertEqual(rc, 1)
            self.assertIn("Manifest not found", err_buf.getvalue())

    def test_interactive_prompts_use_input_and_retry_invalid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "interactive_app"
            answers = iter(["my-interactive", "invalid_lang", "en", "develop", ""])
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = init_mod.main(
                    ["--target", str(target)],
                    input_fn=lambda _prompt: next(answers),
                )
            self.assertEqual(rc, 0)
            cfg = load_cldd_config(target)
            self.assertEqual(cfg["project"]["name"], "my-interactive")
            self.assertEqual(cfg["spec"]["language"], "en")
            self.assertEqual(cfg["project"]["default_branch"], "develop")
            self.assertEqual(cfg["loop"]["autonomous_mode"], "epic_manual_merge")

    def test_update_blocks_manifest_path_traversal_and_non_core_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            outside_secret = tmp_path / "outside_secret.txt"
            outside_secret.write_text("do not delete\n", encoding="utf-8")

            target = tmp_path / "repo"
            init_mod.init_project(
                target=target,
                name="safe-app",
                lang="ja",
                base_branch="main",
                autonomous_mode="epic_manual_merge",
            )
            project_rules = target / ".agents" / "rules" / "project_rules.md"
            cldd_yml = target / "cldd.yml"

            # Tamper with manifest.json to inject unsafe/non-Core entries
            manifest_path = target / ".cldd" / "manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["managed_files"]["../outside_secret.txt"] = {
                "sha256": init_mod._sha256_file(outside_secret),
                "source": "fake",
            }
            manifest["managed_files"]["cldd.yml"] = {
                "sha256": init_mod._sha256_file(cldd_yml),
                "source": "fake",
            }
            manifest["managed_files"][".agents/rules/project_rules.md"] = {
                "sha256": init_mod._sha256_file(project_rules),
                "source": "fake",
            }
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

            # Even with --force, unsafe / non-Core paths MUST NOT be deleted
            report = init_mod.update_project(target=target, force=True)
            self.assertTrue(outside_secret.is_file())
            self.assertTrue(cldd_yml.is_file())
            self.assertTrue(project_rules.is_file())
            self.assertIn("../outside_secret.txt", report.skipped)
            self.assertIn("cldd.yml", report.skipped)
            self.assertIn(".agents/rules/project_rules.md", report.skipped)
            self.assertTrue(any("Unsafe or non-Core" in w for w in report.warnings))

    def test_update_rejects_non_dict_manifest_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "bad_manifest"
            (target / ".cldd").mkdir(parents=True)
            (target / ".cldd" / "manifest.json").write_text('["not", "dict"]', encoding="utf-8")
            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                rc = init_mod.main(["--target", str(target), "--update"])
            self.assertEqual(rc, 1)
            self.assertIn("Invalid manifest format", err_buf.getvalue())

    def test_reinit_preserves_installed_at_and_skipped_core_manifest_entry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "reinit_repo"
            init_mod.init_project(
                target=target,
                name="app",
                lang="ja",
                base_branch="main",
                autonomous_mode="epic_manual_merge",
            )
            manifest_path = target / ".cldd" / "manifest.json"
            first_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            first_manifest["installed_at"] = "2020-01-01T00:00:00Z"
            manifest_path.write_text(json.dumps(first_manifest), encoding="utf-8")

            # Locally tweak a Core file and re-run init without --force
            core_file = target / ".cldd" / "tools" / "cldd_config.py"
            core_file.write_text("# tweaked\n", encoding="utf-8")

            report = init_mod.init_project(
                target=target,
                name="app",
                lang="ja",
                base_branch="main",
                autonomous_mode="epic_manual_merge",
                force=False,
            )
            self.assertIn(".cldd/tools/cldd_config.py", report.skipped)
            second_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(second_manifest["installed_at"], "2020-01-01T00:00:00Z")
            self.assertIn(".cldd/tools/cldd_config.py", second_manifest["managed_files"])

    def test_rejects_whitespace_only_name_or_base_branch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "ws_test"
            for bad_args in (
                ["--target", str(target), "--name", "   ", "--non-interactive"],
                ["--target", str(target), "--base-branch", "  ", "--non-interactive"],
            ):
                err_buf = io.StringIO()
                with redirect_stderr(err_buf):
                    rc = init_mod.main(bad_args)
                self.assertEqual(rc, 1)
                self.assertIn("non-empty string", err_buf.getvalue())


if __name__ == "__main__":
    unittest.main()
