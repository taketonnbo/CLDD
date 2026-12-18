#!/usr/bin/env python3
"""Unit tests for core/tools/check_canon_guard.py."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "core" / "tools"))

import check_canon_guard as cg  # noqa: E402


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )


def _init_git_repo(repo: Path, default_branch: str = "main") -> None:
    _git(repo, "init", "-b", default_branch)
    _git(repo, "config", "user.name", "CLDD Test")
    _git(repo, "config", "user.email", "test@example.com")


class TestCheckCanonGuard(unittest.TestCase):
    """Tests for Canon Guard across ja/en layouts, diff protection, and --validate."""

    def _create_ja_repo(self, root: Path) -> None:
        _init_git_repo(root, "develop")
        (root / "cldd.yml").write_text(
            """schema_version: 1
project:
  name: "ja-sample"
  default_branch: "develop"
spec:
  language: "ja"
""",
            encoding="utf-8",
        )
        (root / "設計" / "原典" / "共通").mkdir(parents=True)
        (root / "設計" / "原典" / "機能要件").mkdir(parents=True)
        (root / "設計" / "原典_draft").mkdir(parents=True)
        (root / "設計" / "基本設計").mkdir(parents=True)
        (root / "設計" / "詳細設計").mkdir(parents=True)
        (root / "設計" / "原典" / "index.md").write_text(
            "# 原典トップ\n- [共通](共通/00_invariant.md)\n", encoding="utf-8"
        )
        (root / "設計" / "原典" / "共通" / "00_invariant.md").write_text(
            "# 不変条件\n- [CN-CORE-INV-001] 整合性を保つ。\n", encoding="utf-8"
        )
        (root / "設計" / "原典" / "機能要件" / "01_auth.md").write_text(
            "# 認証\n- [CN-AUTH-001] ユーザーを認証する。\n", encoding="utf-8"
        )
        (root / "設計" / "基本設計" / "auth.md").write_text("# 基本設計\n", encoding="utf-8")
        _git(root, "add", "-A")
        _git(root, "commit", "-m", "chore: initial commit")
        _git(root, "checkout", "-b", "feat/10-work")

    def _create_en_repo(self, root: Path) -> None:
        _init_git_repo(root, "main")
        (root / "cldd.yml").write_text(
            """schema_version: 1
project:
  name: "en-sample"
  default_branch: "main"
spec:
  language: "en"
""",
            encoding="utf-8",
        )
        (root / "docs" / "specs" / "canon" / "common").mkdir(parents=True)
        (root / "docs" / "specs" / "canon" / "requirements").mkdir(parents=True)
        (root / "docs" / "specs" / "canon_draft").mkdir(parents=True)
        (root / "docs" / "specs" / "basic_design").mkdir(parents=True)
        (root / "docs" / "specs" / "detailed_design").mkdir(parents=True)
        (root / "docs" / "specs" / "canon" / "index.md").write_text(
            "# Canon Index\n- [Common](common/invariants.md)\n", encoding="utf-8"
        )
        (root / "docs" / "specs" / "canon" / "common" / "invariants.md").write_text(
            "# Invariants\n- [CN-APP-INV-001] Data must remain consistent.\n", encoding="utf-8"
        )
        (root / "docs" / "specs" / "canon" / "requirements" / "auth.md").write_text(
            "# Auth\n- [CN-AUTH-001] Users must authenticate.\n", encoding="utf-8"
        )
        (root / "docs" / "specs" / "basic_design" / "auth.md").write_text(
            "# Basic Design\n", encoding="utf-8"
        )
        _git(root, "add", "-A")
        _git(root, "commit", "-m", "chore: initial commit")
        _git(root, "checkout", "-b", "feat/20-work")

    def test_ja_layout_blocks_unauthorized_canon_edit_and_allows_draft(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo_ja"
            root.mkdir()
            self._create_ja_repo(root)

            # Editing canon_draft and basic_design must PASS
            (root / "設計" / "原典_draft" / "rfc_01.md").write_text("# RFC\n", encoding="utf-8")
            (root / "設計" / "基本設計" / "auth.md").write_text("# Updated\n", encoding="utf-8")

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cg.main(["--repo-root", str(root), "--validate", "--base", "develop", "--json"])
            self.assertEqual(rc, 0)
            report = json.loads(buf.getvalue())
            self.assertTrue(report["passed"])
            self.assertEqual(report["changed_canon_count"], 0)
            self.assertEqual(report["unique_requirement_ids"], 2)

            # Editing canon file must FAIL unless human-approved --allow-canon-edit
            (root / "設計" / "原典" / "機能要件" / "01_auth.md").write_text(
                "# 認証\n- [CN-AUTH-001] 改変。\n", encoding="utf-8"
            )
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = cg.main(["--repo-root", str(root), "--json"])
            self.assertEqual(rc2, 1)
            report2 = json.loads(buf2.getvalue())
            self.assertFalse(report2["passed"])
            self.assertTrue(report2["unauthorized_canon_edit"])
            self.assertTrue(report2["strict_guard_enforced"])
            self.assertFalse(report2["canon_edit_approved"])
            self.assertEqual(report2["changed_canon_count"], 1)
            self.assertIn("自己判断使用は禁止", report2["guidance"])

            # Bare --allow-canon-edit (without env var and --approval-reason) MUST FAIL
            clean_env = {k: v for k, v in os.environ.items() if k != cg.HUMAN_CANON_APPROVAL_ENV}
            with mock.patch.dict(os.environ, clean_env, clear=True):
                buf_bare = io.StringIO()
                with redirect_stdout(buf_bare):
                    rc_bare = cg.main(["--repo-root", str(root), "--allow-canon-edit", "--validate", "--json"])
                self.assertEqual(rc_bare, 1)
                report_bare = json.loads(buf_bare.getvalue())
                self.assertFalse(report_bare["passed"])
                self.assertTrue(report_bare["allow_canon_edit"])
                self.assertFalse(report_bare["canon_edit_approved"])
                self.assertFalse(report_bare["strict_guard_enforced"])
                self.assertIn("AI エージェント使用禁止", report_bare["error_message"])
                self.assertIn(cg.HUMAN_CANON_APPROVAL_ENV, report_bare["error_message"])
                self.assertIn("--approval-reason", report_bare["error_message"])

            # With BOTH human approval env var and --approval-reason, it PASSES with warning and evidence
            approved_env = dict(clean_env)
            approved_env[cg.HUMAN_CANON_APPROVAL_ENV] = "1"
            with mock.patch.dict(os.environ, approved_env, clear=True):
                buf3 = io.StringIO()
                with redirect_stdout(buf3):
                    rc3 = cg.main([
                        "--repo-root", str(root),
                        "--allow-canon-edit",
                        "--approval-reason", "人間承認済み: RFC_01_auth (#13)",
                        "--validate",
                        "--json",
                    ])
            self.assertEqual(rc3, 0)
            report3 = json.loads(buf3.getvalue())
            self.assertTrue(report3["passed"])
            self.assertFalse(report3["unauthorized_canon_edit"])
            self.assertTrue(report3["canon_edit_approved"])
            self.assertFalse(report3["strict_guard_enforced"])
            self.assertEqual(report3["approval_reason"], "人間承認済み: RFC_01_auth (#13)")
            self.assertEqual(len(report3["warnings"]), 1)
            self.assertIn("人間承認済み: RFC_01_auth (#13)", report3["warnings"][0])

    def test_en_layout_validates_and_detects_violations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo_en"
            root.mkdir()
            self._create_en_repo(root)

            # Clean validation passes
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cg.main(["--repo-root", str(root), "--validate", "--json"])
            self.assertEqual(rc, 0)
            report = json.loads(buf.getvalue())
            self.assertTrue(report["passed"])
            self.assertEqual(report["canon_dir"], "docs/specs/canon")
            self.assertEqual(report["unique_requirement_ids"], 2)

            # Introduce: bad subdir, duplicate ID, bad ID format, reverse link to basic_design
            (root / "docs" / "specs" / "canon" / "extra").mkdir()
            (root / "docs" / "specs" / "canon" / "extra" / "bad.md").write_text(
                "# Bad\n- [CN-AUTH-001] Duplicate\n- [CN-bad-1] Invalid\n- [Variant](../../basic_design/auth.md)\n",
                encoding="utf-8",
            )
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = cg.main(["--repo-root", str(root), "--validate", "--json"])
            self.assertEqual(rc2, 1)
            report2 = json.loads(buf2.getvalue())
            rule_ids = {err["rule_id"] for err in report2["validation_errors"]}
            self.assertIn("CANON_HIERARCHY_VIOLATION", rule_ids)
            self.assertIn("CANON_ID_DUPLICATE", rule_ids)
            self.assertIn("CANON_ID_FORMAT_VIOLATION", rule_ids)
            self.assertIn("CANON_REVERSE_LINK_VIOLATION", rule_ids)

    def test_code_blocks_are_ignored_and_custom_id_pattern_works(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo_custom"
            root.mkdir()
            (root / "cldd.yml").write_text(
                """schema_version: 1
spec:
  language: "en"
  requirement_id_pattern: "^REQ-[A-Z]{2,4}-[0-9]{3}$"
""",
                encoding="utf-8",
            )
            (root / "docs" / "specs" / "canon" / "requirements").mkdir(parents=True)
            (root / "docs" / "specs" / "canon" / "requirements" / "api.md").write_text(
                "# API\n- [REQ-API-001] Valid custom ID.\n```md\n[REQ-BAD-1] ignored in fence\n[link](../../basic_design/x.md)\n```\nInline `[REQ-BAD-2]` ignored.\n",
                encoding="utf-8",
            )
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cg.main(["--repo-root", str(root), "--validate", "--json"])
            self.assertEqual(rc, 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(report["unique_requirement_ids"], 1)
            self.assertEqual(report["validation_error_count"], 0)

    def test_prefer_origin_base_resolves_origin_ref(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            remote = Path(tmp) / "remote.git"
            _git(Path(tmp), "init", "--bare", str(remote))
            root = Path(tmp) / "work"
            root.mkdir()
            self._create_en_repo(root)
            _git(root, "remote", "add", "origin", str(remote))
            _git(root, "push", "-u", "origin", "main")

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cg.main(["--repo-root", str(root), "--prefer-origin-base", "--json"])
            self.assertEqual(rc, 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(report["resolved_base_ref"], "origin/main")

    def test_allow_canon_edit_requires_both_human_env_and_nonempty_reason(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo_guard"
            root.mkdir()
            self._create_en_repo(root)
            (root / "docs" / "specs" / "canon" / "requirements" / "auth.md").write_text(
                "# Auth\n- [CN-AUTH-001] Edited.\n", encoding="utf-8"
            )
            clean_env = {k: v for k, v in os.environ.items() if k != cg.HUMAN_CANON_APPROVAL_ENV}

            # 1. Reason only (env missing) -> FAIL
            with mock.patch.dict(os.environ, clean_env, clear=True):
                buf1 = io.StringIO()
                with redirect_stdout(buf1):
                    rc1 = cg.main([
                        "--repo-root", str(root),
                        "--allow-canon-edit",
                        "--approval-reason", "Human reviewed PR #99",
                        "--json",
                    ])
            self.assertEqual(rc1, 1)
            rep1 = json.loads(buf1.getvalue())
            self.assertFalse(rep1["passed"])
            self.assertFalse(rep1["canon_edit_approved"])
            self.assertIn(cg.HUMAN_CANON_APPROVAL_ENV, rep1["error_message"])
            self.assertNotIn("--approval-reason", rep1["error_message"])

            # 2. Env set, whitespace-only reason -> FAIL
            env_set = dict(clean_env)
            env_set[cg.HUMAN_CANON_APPROVAL_ENV] = "true"
            with mock.patch.dict(os.environ, env_set, clear=True):
                buf2 = io.StringIO()
                with redirect_stdout(buf2):
                    rc2 = cg.main([
                        "--repo-root", str(root),
                        "--allow-canon-edit",
                        "--approval-reason", "   ",
                        "--json",
                    ])
            self.assertEqual(rc2, 1)
            rep2 = json.loads(buf2.getvalue())
            self.assertFalse(rep2["passed"])
            self.assertFalse(rep2["canon_edit_approved"])
            self.assertIn("--approval-reason", rep2["error_message"])

            # 3. Falsey env value -> FAIL
            env_false = dict(clean_env)
            env_false[cg.HUMAN_CANON_APPROVAL_ENV] = "0"
            with mock.patch.dict(os.environ, env_false, clear=True):
                buf3 = io.StringIO()
                with redirect_stdout(buf3):
                    rc3 = cg.main([
                        "--repo-root", str(root),
                        "--allow-canon-edit",
                        "--approval-reason", "Human reviewed PR #99",
                        "--json",
                    ])
            self.assertEqual(rc3, 1)
            self.assertFalse(json.loads(buf3.getvalue())["passed"])

            # 4. Abbreviated CLI option (--allow-canon) must be rejected by allow_abbrev=False
            err_buf = io.StringIO()
            with redirect_stderr(err_buf), self.assertRaises(SystemExit) as cm:
                cg.main(["--repo-root", str(root), "--allow-canon", "--json"])
            self.assertEqual(cm.exception.code, 2)
            self.assertIn("unrecognized arguments", err_buf.getvalue())

    def test_strict_guard_enforced_is_false_for_scoped_overrides_and_config_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo_strict"
            root.mkdir()
            self._create_en_repo(root)
            (root / "docs" / "specs" / "canon" / "requirements" / "auth.md").write_text(
                "# Auth\n- [CN-AUTH-001] Edited.\n", encoding="utf-8"
            )

            relaxed_arg_sets = (
                ["--files", "README.md"],
                ["--committed-only"],
                ["--canon-dir", "docs/specs/canon_draft"],
                ["--canon-subdirs", "common", "requirements"],
                ["--id-pattern", "^CN-.*$"],
            )
            for extra_args in relaxed_arg_sets:
                with self.subTest(extra_args=extra_args):
                    buf = io.StringIO()
                    with redirect_stdout(buf):
                        cg.main(["--repo-root", str(root), *extra_args, "--json"])
                    rep = json.loads(buf.getvalue())
                    self.assertFalse(rep["strict_guard_enforced"])

            # ClddConfigError path must report diff_executed=False, validate_executed=False, approval_reason=""
            (root / "cldd.yml").write_text("schema_version: 999\n", encoding="utf-8")
            buf_err = io.StringIO()
            with redirect_stdout(buf_err):
                rc_err = cg.main([
                    "--repo-root", str(root),
                    "--base", "main",
                    "--validate",
                    "--approval-reason", "should-not-leak",
                    "--json",
                ])
            self.assertEqual(rc_err, 1)
            rep_err = json.loads(buf_err.getvalue())
            self.assertFalse(rep_err["passed"])
            self.assertFalse(rep_err["diff_executed"])
            self.assertFalse(rep_err["validate_executed"])
            self.assertFalse(rep_err["strict_guard_enforced"])
            self.assertEqual(rep_err["approval_reason"], "")


if __name__ == "__main__":
    unittest.main()
