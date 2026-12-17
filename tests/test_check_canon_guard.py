#!/usr/bin/env python3
"""Unit tests for core/tools/check_canon_guard.py."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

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

            # Editing canon file must FAIL unless --allow-canon-edit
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
            self.assertEqual(report2["changed_canon_count"], 1)

            # With --allow-canon-edit it must PASS with warning
            buf3 = io.StringIO()
            with redirect_stdout(buf3):
                rc3 = cg.main(["--repo-root", str(root), "--allow-canon-edit", "--validate", "--json"])
            self.assertEqual(rc3, 0)
            report3 = json.loads(buf3.getvalue())
            self.assertTrue(report3["passed"])
            self.assertFalse(report3["unauthorized_canon_edit"])
            self.assertEqual(len(report3["warnings"]), 1)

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


if __name__ == "__main__":
    unittest.main()
