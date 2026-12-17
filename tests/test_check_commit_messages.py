#!/usr/bin/env python3
"""Unit tests for core/tools/check_commit_messages.py."""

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

import check_commit_messages as ccm  # noqa: E402


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )


class TestCheckCommitMessages(unittest.TestCase):
    """Tests for bilingual commit message validation and cldd.yml integration."""

    def test_accepts_both_japanese_and_english_subjects(self) -> None:
        ja_res = ccm.validate_commit_message(
            "feat: ✨ #3 汎用Verifierを追加する",
            require_issue=True,
        )
        self.assertEqual(ja_res["status"], "PASS")
        self.assertEqual(ja_res["issues"], ["#3"])

        en_res = ccm.validate_commit_message(
            "feat(verifier): #3 Add cross-platform generic verifier",
            require_issue=True,
        )
        self.assertEqual(en_res["status"], "PASS")
        self.assertEqual(en_res["scope"], "verifier")
        self.assertEqual(en_res["issues"], ["#3"])

    def test_exempts_merge_and_revert_commits(self) -> None:
        merge_res = ccm.validate_commit_message("Merge pull request #6 from taketonnbo/feat/2")
        self.assertEqual(merge_res["status"], "EXEMPT")
        self.assertTrue(merge_res["exempt"])

        revert_res = ccm.validate_commit_message('Revert "feat: #3 something"')
        self.assertEqual(revert_res["status"], "EXEMPT")

    def test_subject_lang_enforces_ja_or_en_when_requested(self) -> None:
        res_ja_fail = ccm.validate_commit_message(
            "feat: #3 Add english subject",
            subject_lang="ja",
        )
        self.assertEqual(res_ja_fail["status"], "FAIL")
        self.assertEqual(res_ja_fail["errors"][0]["code"], "NON_JAPANESE_SUBJECT")

        res_en_fail = ccm.validate_commit_message(
            "feat: #3 日本語のみ",
            subject_lang="en",
        )
        self.assertEqual(res_en_fail["status"], "FAIL")
        self.assertEqual(res_en_fail["errors"][0]["code"], "NON_ENGLISH_SUBJECT")

    def test_reads_commit_types_require_issue_and_max_length_from_cldd_yml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            (root / "cldd.yml").write_text(
                """schema_version: 1
project:
  name: "commit-test"
  default_branch: "main"
git:
  commit_types: ["feat", "fix", "perf"]
  require_issue_number: false
  max_subject_length: 25
""",
                encoding="utf-8",
            )

            # Custom type 'perf' without issue number passes with WARN (since require_issue_number: false)
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = ccm.main([
                    "--repo-root", str(root),
                    "--message", "perf: Improve cache",
                    "--json",
                ])
            self.assertEqual(rc, 0)
            report = json.loads(buf.getvalue())
            self.assertTrue(report["passed"])
            self.assertFalse(report["require_issue"])
            self.assertEqual(report["warning_count"], 1)

            # Disallowed type 'chore' fails
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = ccm.main([
                    "--repo-root", str(root),
                    "--message", "chore: #1 Update deps",
                    "--json",
                ])
            self.assertEqual(rc2, 1)
            report2 = json.loads(buf2.getvalue())
            self.assertEqual(report2["results"][0]["errors"][0]["code"], "INVALID_TYPE")

            # Subject > 25 chars triggers SUBJECT_TOO_LONG, failing under --strict
            buf3 = io.StringIO()
            with redirect_stdout(buf3):
                rc3 = ccm.main([
                    "--repo-root", str(root),
                    "--message", "feat: #1 This subject is definitely longer than twenty five characters",
                    "--strict",
                    "--json",
                ])
            self.assertEqual(rc3, 1)
            report3 = json.loads(buf3.getvalue())
            self.assertEqual(report3["results"][0]["errors"][0]["code"], "SUBJECT_TOO_LONG")

    def test_base_range_checks_git_commits_using_default_branch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "git_repo"
            root.mkdir()
            _git(root, "init", "-b", "develop")
            _git(root, "config", "user.name", "CLDD Test")
            _git(root, "config", "user.email", "test@example.com")
            (root / "cldd.yml").write_text(
                """schema_version: 1
project:
  default_branch: "develop"
git:
  require_issue_number: true
""",
                encoding="utf-8",
            )
            _git(root, "add", "-A")
            _git(root, "commit", "-m", "chore: #1 initial")
            _git(root, "checkout", "-b", "feat/3-demo")
            (root / "a.txt").write_text("hello\n", encoding="utf-8")
            _git(root, "add", "a.txt")
            _git(root, "commit", "-m", "feat: ✨ #3 Add feature file")

            # Omitting --base uses project.default_branch ("develop") from cldd.yml
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = ccm.main(["--repo-root", str(root), "--json"])
            self.assertEqual(rc, 0)
            report = json.loads(buf.getvalue())
            self.assertTrue(report["passed"])
            self.assertEqual(report["checked_count"], 1)
            self.assertEqual(report["resolved_base_ref"], "develop")

            # Add invalid commit -> fails
            (root / "b.txt").write_text("world\n", encoding="utf-8")
            _git(root, "add", "b.txt")
            _git(root, "commit", "-m", "bad commit without type")

            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = ccm.main(["--repo-root", str(root), "--json"])
            self.assertEqual(rc2, 1)
            report2 = json.loads(buf2.getvalue())
            self.assertEqual(report2["failed_count"], 1)


if __name__ == "__main__":
    unittest.main()
