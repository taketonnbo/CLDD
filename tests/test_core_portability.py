#!/usr/bin/env python3
"""Portability, link integrity, and helper script tests for CLDD Core assets."""

from __future__ import annotations

import importlib.util
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "core" / "tools"))

import init_project as init_mod  # noqa: E402


EXPECTED_RULES = {
    "cldd_rules.md",
    "cldd_loop_rules.md",
    "cldd_branch_rules.md",
    "cldd_git_rules.md",
    "cldd_issue_pr_rules.md",
    "cldd_ui_spec_rules.md",
}

EXCLUDED_RULES = {
    "build_rules.md",
    "test_rules.md",
    "system_test_rules.md",
}

EXPECTED_SKILLS = {
    "collate-specs",
    "sync-specs",
    "distill-canon",
    "create-functional-spec",
    "create-detailed-design",
    "create-ui-spec",
    "generate-detailed-issue",
    "create-pr-from-issue",
    "review-pr",
    "address-pr-review",
    "run-dev-loop",
    "run-epic-loop",
    "run-project-loop",
    "close-completed-issues",
    "cleanup-branches",
    "audit-loop-infra",
}

EXCLUDED_SKILLS = {
    "run-system-test",
    "check-equivalence",
}

FORBIDDEN_TERMS: tuple[str, ...] = (
    "Audio Effector",
    "AudioEffector",
    "verify_loop.ps1",
    "worktree_manager.ps1",
    "sync_branch.ps1",
    "system_test_env.ps1",
    "check_equivalence.py",
    "check_ddd_architecture.py",
    "check_usecase_app_mapping.py",
    "check_license_sync.py",
    "check_test_traits.py",
    "test_powershell_encoding.py",
    ".csproj",
    ".sln",
    "WpfStaTestHelper",
    "NAudio",
    "StyleCop",
    "PowerShell 5.1",
    "THIRD-PARTY-NOTICES",
    "#371",
    "#880",
    "PublishSingleFile",
    "DarkTheme.xaml",
    "LightTheme.xaml",
    "CommonControlStyles.xaml",
    "MainViewModel",
    "DependencyInjection.cs",
    "DataDirectoryMigrationService",
    "ThemeResourceTests",
    "BindingErrorTraceListener",
    "NeonCyanBrush",
    "MultiDataTrigger",
    "MockupRenderer",
    "DocFX",
    "toc.yml",
)

FORBIDDEN_WORD_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("WPF", re.compile(r"\bWPF\b")),
    ("XAML", re.compile(r"\bXAML\b")),
    ("ViewModel", re.compile(r"\bViewModel\b")),
    ("xUnit", re.compile(r"\bxUnit\b")),
    ("Moq", re.compile(r"\bMoq\b")),
    ("dotnet", re.compile(r"\bdotnet\b", re.IGNORECASE)),
    ("WASAPI", re.compile(r"\bWASAPI\b")),
    ("TagLib", re.compile(r"\bTagLib\b")),
    ("NLog", re.compile(r"\bNLog\b")),
    (
        "legacy rule filename",
        re.compile(
            r"\b(?:branch_operation_rules|git_operation_rules|loop_engineering_rules|build_rules|test_rules|system_test_rules)\.md\b"
            r"|(?<!cldd_)\b(?:issue_pr_rules|ui_spec_rules)\.md\b"
        ),
    ),
    (
        "legacy tools/ path without .cldd/ prefix",
        re.compile(r"(?<!\.cldd/)(?<!core/)\btools/(?:verify_loop|worktree_manager|sync_branch|epic_tracker|project_tracker|check_)"),
    ),
)

MARKDOWN_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")


def _strip_fenced_and_inline_code(md_text: str) -> str:
    """Remove fenced code blocks and inline code spans so template examples are skipped."""
    out_lines: list[str] = []
    in_fence = False
    fence_marker = ""
    for line in md_text.splitlines():
        stripped = line.lstrip()
        m_fence = re.match(r"^(`{3,}|~{3,})", stripped)
        if m_fence:
            marker = m_fence.group(1)
            if not in_fence:
                in_fence = True
                fence_marker = marker[0] * len(marker)
            elif stripped.startswith(fence_marker[0] * len(fence_marker)):
                in_fence = False
                fence_marker = ""
            out_lines.append("")
            continue
        if in_fence:
            out_lines.append("")
            continue
        # Remove inline code spans (`...`) on the same line
        cleaned = re.sub(r"`[^`]*`", "", line)
        out_lines.append(cleaned)
    return "\n".join(out_lines)


def _find_broken_relative_links(md_files: list[Path], root_dir: Path) -> list[str]:
    broken: list[str] = []
    for md_path in md_files:
        text = md_path.read_text(encoding="utf-8")
        cleaned = _strip_fenced_and_inline_code(text)
        for line_no, line in enumerate(cleaned.splitlines(), start=1):
            for match in MARKDOWN_LINK_RE.finditer(line):
                raw_target = match.group(1).strip()
                if not raw_target:
                    continue
                # Strip optional title: path "title"
                if raw_target.startswith("<") and ">" in raw_target:
                    target = raw_target[1 : raw_target.index(">")]
                else:
                    target = raw_target.split()[0]
                if (
                    target.startswith(("http://", "https://", "mailto:", "file://", "#"))
                    or "{{" in target
                ):
                    continue
                path_part = target.split("#", 1)[0].split("?", 1)[0]
                if not path_part:
                    continue
                resolved = (md_path.parent / path_part).resolve()
                if not resolved.exists():
                    rel_src = md_path.relative_to(root_dir).as_posix()
                    broken.append(f"{rel_src}:{line_no} -> {target}")
    return broken


def _load_script_module(script_path: Path, module_name: str) -> Any:
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(repo),
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=True,
    )
    return proc.stdout.strip()


class TestCorePortability(unittest.TestCase):
    """Static checks guaranteeing tech-stack agnosticism and valid links."""

    def test_expected_rules_and_skills_inventory(self) -> None:
        rules_dir = REPO_ROOT / "core" / "rules"
        actual_rules = {p.name for p in rules_dir.glob("*.md")}
        self.assertEqual(actual_rules, EXPECTED_RULES)
        for excluded in EXCLUDED_RULES:
            self.assertFalse((rules_dir / excluded).exists(), f"Excluded rule found: {excluded}")

        skills_dir = REPO_ROOT / "core" / "skills"
        actual_skills = {p.name for p in skills_dir.iterdir() if p.is_dir()}
        self.assertEqual(actual_skills, EXPECTED_SKILLS)
        for skill in EXPECTED_SKILLS:
            self.assertTrue((skills_dir / skill / "SKILL.md").is_file(), f"Missing SKILL.md: {skill}")
        for excluded in EXCLUDED_SKILLS:
            self.assertFalse((skills_dir / excluded).exists(), f"Excluded skill found: {excluded}")

        # Verify auxiliary templates and scripts exist
        for tmpl in (
            "00_project_constitution.md",
            "01_domain_rules.md",
            "feature_requirement.md",
            "canon_rfc.md",
        ):
            self.assertTrue(
                (skills_dir / "distill-canon" / "templates" / tmpl).is_file(),
                f"Missing distill-canon template: {tmpl}",
            )
        self.assertTrue(
            (skills_dir / "close-completed-issues" / "scripts" / "audit_open_issues.py").is_file()
        )
        self.assertTrue(
            (skills_dir / "cleanup-branches" / "scripts" / "audit_branches.py").is_file()
        )

    def test_no_forbidden_product_or_tech_hardcodes(self) -> None:
        scan_dirs = [
            REPO_ROOT / "core" / "rules",
            REPO_ROOT / "core" / "skills",
            REPO_ROOT / "core" / "templates",
        ]
        violations: list[str] = []
        for scan_dir in scan_dirs:
            for path in sorted(scan_dir.rglob("*")):
                if not path.is_file() or "__pycache__" in path.parts or path.suffix in (".pyc", ".pyo"):
                    continue
                content = path.read_text(encoding="utf-8")
                rel = path.relative_to(REPO_ROOT).as_posix()
                for term in FORBIDDEN_TERMS:
                    if term in content:
                        violations.append(f"{rel}: forbidden term {term!r}")
                for label, pattern in FORBIDDEN_WORD_PATTERNS:
                    if pattern.search(content):
                        violations.append(f"{rel}: forbidden pattern {label!r}")

        self.assertEqual(violations, [], "Forbidden hardcodes found:\n" + "\n".join(violations))

    def test_no_broken_relative_markdown_links_in_core_and_readme(self) -> None:
        md_files = (
            sorted((REPO_ROOT / "core" / "rules").rglob("*.md"))
            + sorted((REPO_ROOT / "core" / "skills").rglob("*.md"))
            + [REPO_ROOT / "README.md"]
        )
        broken = _find_broken_relative_links(md_files, REPO_ROOT)
        self.assertEqual(broken, [], "Broken relative links in CLDD repo:\n" + "\n".join(broken))

    def test_installed_target_preserves_all_rules_skills_and_valid_links(self) -> None:
        for lang in ("ja", "en"):
            with self.subTest(lang=lang), tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp) / f"target_{lang}"
                report = init_mod.init_project(
                    target=target,
                    name=f"demo-{lang}",
                    lang=lang,
                    base_branch="main",
                    autonomous_mode="epic_manual_merge",
                )
                self.assertEqual(report.warnings, [])

                # Check all 6 rules, 16 skills, and 10 core tools were installed and recorded in manifest
                manifest = json.loads((target / ".cldd" / "manifest.json").read_text(encoding="utf-8"))
                managed = manifest["managed_files"]
                for rule in EXPECTED_RULES:
                    rel = f".agents/rules/{rule}"
                    self.assertTrue((target / rel).is_file(), f"Missing installed rule: {rel}")
                    self.assertIn(rel, managed)
                for skill in EXPECTED_SKILLS:
                    rel = f".agents/skills/{skill}/SKILL.md"
                    self.assertTrue((target / rel).is_file(), f"Missing installed skill: {rel}")
                    self.assertIn(rel, managed)
                for tool_rel in (
                    ".cldd/tools/check_pr_closes.py",
                ):
                    self.assertTrue((target / tool_rel).is_file(), f"Missing installed tool: {tool_rel}")
                    self.assertIn(tool_rel, managed)

                # Validate relative links inside installed .agents/rules, .agents/skills, AGENTS.md, and specs
                spec_dir = target / ("設計" if lang == "ja" else "docs/specs")
                installed_mds = (
                    sorted((target / ".agents" / "rules").rglob("*.md"))
                    + sorted((target / ".agents" / "skills").rglob("*.md"))
                    + sorted(spec_dir.rglob("*.md"))
                    + [target / "AGENTS.md"]
                )
                self.assertTrue(list(spec_dir.rglob("*.md")), f"Expected generated spec markdowns in {spec_dir}")
                broken = _find_broken_relative_links(installed_mds, target)
                self.assertEqual(
                    broken,
                    [],
                    f"Broken relative links in installed target ({lang}):\n" + "\n".join(broken),
                )


class TestAuditBranchesScript(unittest.TestCase):
    """Unit tests for cleanup-branches/scripts/audit_branches.py."""

    @classmethod
    def setUpClass(cls) -> None:
        script_path = (
            REPO_ROOT / "core" / "skills" / "cleanup-branches" / "scripts" / "audit_branches.py"
        )
        cls.mod = _load_script_module(script_path, "cldd_audit_branches")

    def _init_temp_git_repo(self, root: Path, default_branch: str) -> None:
        root.mkdir(parents=True, exist_ok=True)
        _git(root, "init", "-b", default_branch)
        _git(root, "config", "user.email", "tester@example.com")
        _git(root, "config", "user.name", "CLDD Tester")
        (root / "cldd.yml").write_text(
            f'schema_version: 1\nproject:\n  name: "sample"\n  default_branch: "{default_branch}"\n',
            encoding="utf-8",
        )
        (root / "README.md").write_text("# Sample\n", encoding="utf-8")
        _git(root, "add", ".")
        _git(root, "commit", "-m", "chore: initial commit")

    def test_load_default_branch_reads_cldd_yml_and_falls_back(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "custom_repo"
            repo.mkdir()
            # No cldd.yml -> fallback to "main"
            self.assertEqual(self.mod.load_default_branch(repo), "main")

            (repo / "cldd.yml").write_text(
                'schema_version: 1\nproject:\n  name: "app"\n  default_branch: "develop"\n',
                encoding="utf-8",
            )
            self.assertEqual(self.mod.load_default_branch(repo), "develop")

    def test_build_report_classifies_branches_using_cldd_default_branch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "git_repo"
            self._init_temp_git_repo(repo, default_branch="trunk")

            # Create a merged feature branch
            _git(repo, "checkout", "-b", "feat/10-merged")
            (repo / "merged.txt").write_text("done\n", encoding="utf-8")
            _git(repo, "add", "merged.txt")
            _git(repo, "commit", "-m", "feat: #10 add merged feature")
            _git(repo, "checkout", "trunk")
            _git(repo, "merge", "--no-ff", "feat/10-merged", "-m", "Merge feat/10-merged")

            # Create an unmerged feature branch
            _git(repo, "checkout", "-b", "feat/11-wip")
            (repo / "wip.txt").write_text("wip\n", encoding="utf-8")
            _git(repo, "add", "wip.txt")
            _git(repo, "commit", "-m", "feat: #11 work in progress")
            _git(repo, "checkout", "trunk")

            report = self.mod.build_report(base_ref=None, remote="origin", skip_gh=True, repo_root=repo)
            self.assertEqual(report["defaultBranch"], "trunk")
            self.assertEqual(report["baseRef"], "trunk")
            self.assertEqual(report["defaultBranchSync"]["branch"], "trunk")
            self.assertTrue(report["defaultBranchSync"]["exists"])
            self.assertEqual(report["defaultBranchSync"]["ahead"], 0)
            self.assertEqual(report["defaultBranchSync"]["behind"], 0)

            protected_names = {b["name"] for b in report["protectedLocal"]}
            merged_names = {b["name"] for b in report["mergedLocal"]}
            unmerged_names = {b["name"] for b in report["unmergedLocal"]}

            self.assertIn("trunk", protected_names)
            self.assertEqual(merged_names, {"feat/10-merged"})
            self.assertEqual(unmerged_names, {"feat/11-wip"})

            # Verify CLI --repo-root + --skip-gh + --json-out (including nested dir creation)
            out_json = Path(tmp) / "nested" / "logs" / "branches_report.json"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = self.mod.main(
                    ["--repo-root", str(repo), "--skip-gh", "--json-out", str(out_json)]
                )
            self.assertEqual(rc, 0)
            self.assertIn("Local trunk", buf.getvalue())
            loaded = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(loaded["defaultBranch"], "trunk")
            self.assertEqual(loaded["summary"]["mergedLocalCount"], 1)

    def test_resolve_base_ref_rejects_missing_explicit_base_and_never_falls_back_to_head(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "strict_base_repo"
            self._init_temp_git_repo(repo, default_branch="develop")

            # Explicit nonexistent --base must raise RuntimeError (no fallback)
            with self.assertRaises(RuntimeError):
                self.mod.resolve_base_ref("origin/does-not-exist", default_branch="develop", cwd=repo)

            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                rc = self.mod.main(
                    ["--repo-root", str(repo), "--base", "origin/does-not-exist", "--skip-gh"]
                )
            self.assertEqual(rc, 1)
            self.assertIn("origin/does-not-exist", err_buf.getvalue())

            # Switch to another branch and point cldd.yml to a non-existent default_branch:
            # must NOT fall back to HEAD!
            _git(repo, "checkout", "-b", "feat/99-only-branch")
            (repo / "cldd.yml").write_text(
                'schema_version: 1\nproject:\n  name: "sample"\n  default_branch: "missing-base"\n',
                encoding="utf-8",
            )
            with self.assertRaises(RuntimeError):
                self.mod.build_report(base_ref=None, remote="origin", skip_gh=True, repo_root=repo)

    def test_gh_cli_missing_degrades_with_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "no_gh_repo"
            self._init_temp_git_repo(repo, default_branch="main")

            real_run_cmd = self.mod.run_cmd

            def fake_run_cmd(cmd: list[str], *, check: bool = True, cwd: Path | None = None) -> Any:
                if cmd[0] == "gh":
                    raise FileNotFoundError("gh not found")
                return real_run_cmd(cmd, check=check, cwd=cwd)

            with mock.patch.object(self.mod, "run_cmd", side_effect=fake_run_cmd):
                report = self.mod.build_report(
                    base_ref=None, remote="origin", skip_gh=False, repo_root=repo
                )
                self.assertIsNotNone(report["ghWarning"])
                self.assertIn("gh CLI", report["ghWarning"])
                self.assertEqual(self.mod.get_prs_for_head("feat/1-test", cwd=repo), [])

    def test_invalid_cldd_yml_fails_explicitly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "bad_cldd_repo"
            self._init_temp_git_repo(repo, default_branch="main")
            (repo / "cldd.yml").write_text(
                "schema_version: 999\nunknown_key: true\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                self.mod.load_default_branch(repo)

            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                rc = self.mod.main(["--repo-root", str(repo), "--skip-gh"])
            self.assertEqual(rc, 1)
            self.assertIn("Error:", err_buf.getvalue())

    def test_unambiguous_ref_when_directory_shares_branch_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "same_name_dir_repo"
            self._init_temp_git_repo(repo, default_branch="main")

            # Create a directory named "docs" and also a merged branch named "docs"
            _git(repo, "checkout", "-b", "docs")
            (repo / "docs").mkdir()
            (repo / "docs" / "guide.md").write_text("# Guide\n", encoding="utf-8")
            _git(repo, "add", "docs/guide.md")
            _git(repo, "commit", "-m", "docs: #20 add guide")
            _git(repo, "checkout", "main")
            _git(repo, "merge", "--no-ff", "docs", "-m", "Merge docs")

            report = self.mod.build_report(base_ref=None, remote="origin", skip_gh=True, repo_root=repo)
            merged_names = {b["name"] for b in report["mergedLocal"]}
            self.assertIn("docs", merged_names)


class TestAuditOpenIssuesScript(unittest.TestCase):
    """Unit tests for close-completed-issues/scripts/audit_open_issues.py."""

    @classmethod
    def setUpClass(cls) -> None:
        script_path = (
            REPO_ROOT / "core" / "skills" / "close-completed-issues" / "scripts" / "audit_open_issues.py"
        )
        cls.mod = _load_script_module(script_path, "cldd_audit_open_issues")

    def test_load_cldd_settings_reads_default_branch_and_epic_label(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "settings_repo"
            repo.mkdir()
            self.assertEqual(
                self.mod.load_cldd_settings(repo),
                {"default_branch": "main", "epic_label": "epic"},
            )
            (repo / "cldd.yml").write_text(
                (
                    "schema_version: 1\n"
                    "project:\n"
                    '  name: "app"\n'
                    '  default_branch: "develop"\n'
                    "github:\n"
                    "  labels:\n"
                    '    epic: "type:epic"\n'
                ),
                encoding="utf-8",
            )
            self.assertEqual(
                self.mod.load_cldd_settings(repo),
                {"default_branch": "develop", "epic_label": "type:epic"},
            )

    def test_is_epic_issue_detects_custom_and_standard_markers(self) -> None:
        self.assertTrue(self.mod.is_epic_issue({"title": "Parent", "labels": [{"name": "type:epic"}]}, epic_label="type:epic"))
        self.assertTrue(self.mod.is_epic_issue({"title": "[Epic] Foundation", "labels": []}))
        self.assertFalse(self.mod.is_epic_issue({"title": "[機能追加] Feature", "labels": [{"name": "enhancement"}]}))

    def test_audit_issues_uses_cldd_default_branch_and_detects_stale_epic_progress(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "audit_repo"
            repo.mkdir()
            _git(repo, "init", "-b", "develop")
            _git(repo, "config", "user.email", "tester@example.com")
            _git(repo, "config", "user.name", "CLDD Tester")
            (repo / "cldd.yml").write_text(
                'schema_version: 1\nproject:\n  name: "app"\n  default_branch: "develop"\n',
                encoding="utf-8",
            )
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "feat: #2 implement config")

            open_issues = [
                {
                    "number": 1,
                    "title": "[Epic] Foundation",
                    "labels": [{"name": "epic"}],
                    "body": (
                        "- [ ] #2 Config\n"
                        "- [ ] #3 Tools\n"
                        "| #2 | Config | 未着手 |\n"
                        "| #3 | Tools | 進行中 |\n"
                    ),
                    "comments": [],
                    "url": "https://example.invalid/issues/1",
                },
                {
                    "number": 3,
                    "title": "[機能追加] Tools",
                    "labels": [{"name": "enhancement"}],
                    "body": "Implement tools",
                    "comments": [],
                    "url": "https://example.invalid/issues/3",
                },
            ]
            closed_issues = [
                {"number": 2, "title": "[機能追加] Config", "closedAt": "2026-01-01T00:00:00Z"}
            ]
            merged_prs = [
                {
                    "number": 10,
                    "title": "[機能追加] Config (#2)",
                    "headRefName": "feat/2-config",
                    "baseRefName": "develop",
                    "mergedAt": "2026-01-01T00:00:00Z",
                    "body": "Closes #2",
                }
            ]
            open_prs = [
                {
                    "number": 11,
                    "title": "[機能追加] Tools (#3)",
                    "headRefName": "feat/3-tools",
                    "baseRefName": "epic/1-foundation",
                    "body": "Closes #3",
                }
            ]

            real_run_cmd = self.mod.run_cmd

            def fake_run_cmd(cmd: list[str], cwd: Path | None = None) -> str:
                if cmd[0] == "gh":
                    if cmd[1:4] == ["issue", "list", "--state"] and cmd[4] == "open":
                        return json.dumps(open_issues)
                    if cmd[1:4] == ["issue", "list", "--state"] and cmd[4] == "closed":
                        return json.dumps(closed_issues)
                    if cmd[1:4] == ["pr", "list", "--state"] and cmd[4] == "merged":
                        return json.dumps(merged_prs)
                    if cmd[1:4] == ["pr", "list", "--state"] and cmd[4] == "open":
                        return json.dumps(open_prs)
                return real_run_cmd(cmd, cwd=cwd)

            with mock.patch.object(self.mod, "run_cmd", side_effect=fake_run_cmd):
                data = self.mod.audit_issues(
                    base_ref=None,
                    issue_limit=100,
                    pr_limit=100,
                    git_limit=50,
                    repo_root=repo,
                )

            self.assertEqual(data["defaultBranch"], "develop")
            self.assertEqual(data["gitRef"], "develop")
            self.assertEqual(data["summary"]["epicOpenIssues"], 1)
            self.assertEqual(data["summary"]["nonEpicOpenIssues"], 1)
            epic = data["epics"][0]
            self.assertEqual(epic["uncheckedClosedChildren"], [2])
            self.assertEqual(epic["staleTableClosedChildren"], [2])
            self.assertEqual(len(epic["inProgressChildren"]), 1)
            self.assertEqual(epic["inProgressChildren"][0]["issue"], 3)
            non_epic = data["nonEpics"][0]
            self.assertEqual(non_epic["number"], 3)
            self.assertEqual(len(non_epic["matchedOpenPrs"]), 1)

            # Verify CLI --json-out creates nested parent directories automatically
            out_json = Path(tmp) / "nested" / "logs" / "issues_report.json"
            with mock.patch.object(self.mod, "run_cmd", side_effect=fake_run_cmd):
                rc = self.mod.main(["--repo-root", str(repo), "--json-out", str(out_json)])
            self.assertEqual(rc, 0)
            written = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(written["defaultBranch"], "develop")

    def test_invalid_cldd_yml_fails_explicitly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "bad_cldd_issues_repo"
            repo.mkdir()
            (repo / "cldd.yml").write_text(
                "schema_version: 999\nproject:\n  default_branch: 123\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                self.mod.load_cldd_settings(repo)

            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                rc = self.mod.main(["--repo-root", str(repo)])
            self.assertEqual(rc, 1)
            self.assertIn("Error:", err_buf.getvalue())


if __name__ == "__main__":
    unittest.main()
