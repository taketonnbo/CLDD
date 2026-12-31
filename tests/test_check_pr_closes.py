#!/usr/bin/env python3
"""Unit tests for core/tools/check_pr_closes.py and pr-body-check.yml."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "core" / "tools"))

import check_pr_closes  # noqa: E402

PR_BODY_WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "pr-body-check.yml"


class TestCheckPrCloses(unittest.TestCase):
    """Tests for `validate_pr_body`, `strip_markdown_non_prose`, and CLI entry point."""

    def test_single_closes_line_passes(self) -> None:
        result = check_pr_closes.validate_pr_body("Closes #15\n\n## 概要\nテスト変更")
        self.assertEqual(result["status"], "PASS")
        self.assertFalse(result["exempt"])
        self.assertEqual(result["issues"], [15])
        self.assertEqual(result["warnings"], [])
        self.assertEqual(result["errors"], [])

    def test_multiple_closes_lines_deduplicate_and_preserve_order(self) -> None:
        body = (
            "Closes #15\n"
            "Closes #16\n"
            "Closes #15\n\n"
            "- 関連親Epic: #1（参照のみ）\n"
        )
        result = check_pr_closes.validate_pr_body(body)
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["issues"], [15, 16])
        self.assertEqual(result["warnings"], [])

    def test_zero_to_three_leading_spaces_and_mixed_case_pass(self) -> None:
        result = check_pr_closes.validate_pr_body("   closes #42\nCLOSES #99\n")
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["issues"], [42, 99])

    def test_four_spaces_or_tab_indented_lines_fail(self) -> None:
        for body in (
            "    Closes #12\n",
            "\tCLOSES #99\n",
            "    No-Issue: インデントコードブロック内の免除\n",
            "\tNo-Issue: タブインデント内の免除\n",
        ):
            with self.subTest(body=body):
                self.assertEqual(check_pr_closes.validate_pr_body(body)["status"], "FAIL")

    def test_closes_immediately_after_html_comment_passes(self) -> None:
        result = check_pr_closes.validate_pr_body("<!-- 必須: 1行1件 --> Closes #77\n")
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["issues"], [77])

    def test_multiple_issue_refs_on_same_line_pass_with_warning(self) -> None:
        res_omit = check_pr_closes.validate_pr_body("Closes #10, #11\n")
        self.assertEqual(res_omit["status"], "PASS")
        self.assertEqual(res_omit["issues"], [10])
        self.assertEqual(len(res_omit["warnings"]), 1)
        self.assertIn("#11", res_omit["warnings"][0])

        res_repeat = check_pr_closes.validate_pr_body("Closes #10, Closes #11\n")
        self.assertEqual(res_repeat["status"], "PASS")
        self.assertEqual(len(res_repeat["warnings"]), 1)
        self.assertIn("1 行 1 件", res_repeat["warnings"][0])

    def test_valid_no_issue_exemption_passes(self) -> None:
        body = "No-Issue: 緊急リリースホットフィックス（後続で事後記録予定）\n\n## 概要\n障害復旧"
        result = check_pr_closes.validate_pr_body(body)
        self.assertEqual(result["status"], "PASS")
        self.assertTrue(result["exempt"])
        self.assertEqual(result["issues"], [])
        self.assertIn("緊急リリースホットフィックス", result["exempt_reason"])

    def test_empty_or_none_body_fails(self) -> None:
        for empty in ("", "   \n\t\n", None):
            with self.subTest(empty=empty):
                result = check_pr_closes.validate_pr_body(empty)
                self.assertEqual(result["status"], "FAIL")
                self.assertTrue(result["errors"])

    def test_missing_closes_and_placeholder_closes_fail(self) -> None:
        for body in (
            "## 概要\n#15 を参照しただけの PR 本文\n",
            "Closes #<Issue番号>\n\n## 概要\n未編集テンプレート",
            "`Closes #123` の形式で記載してください。\n",
            "Closes #0\n",
            "Closes #12abc\n",
        ):
            with self.subTest(body=body):
                result = check_pr_closes.validate_pr_body(body)
                self.assertEqual(result["status"], "FAIL")
                self.assertEqual(result["issues"], [])

    def test_closes_and_no_issue_inside_html_comment_or_fenced_code_fail(self) -> None:
        for body in (
            "<!--\nCloses #123\nNo-Issue: コメント内の免除\n-->\n## 概要\n本文のみ\n",
            "```markdown\nCloses #123\n```\n",
            "~~~\nCloses #456\n~~~\n",
        ):
            with self.subTest(body=body):
                self.assertEqual(check_pr_closes.validate_pr_body(body)["status"], "FAIL")

    def test_unclosed_comment_in_code_block_and_fence_in_comment_do_not_hide_closes(self) -> None:
        res_code = check_pr_closes.validate_pr_body(
            "```html\n<!-- unclosed comment inside code block\n```\nCloses #88\n"
        )
        self.assertEqual(res_code["status"], "PASS")
        self.assertEqual(res_code["issues"], [88])

        res_comment = check_pr_closes.validate_pr_body(
            "<!--\n```markdown\nexample\n-->\nCloses #55\n"
        )
        self.assertEqual(res_comment["status"], "PASS")
        self.assertEqual(res_comment["issues"], [55])

        res_inline = check_pr_closes.validate_pr_body(
            "説明: `<!--` はコメント開始です。\nCloses #61\n"
        )
        self.assertEqual(res_inline["status"], "PASS")
        self.assertEqual(res_inline["issues"], [61])

        res_indented = check_pr_closes.validate_pr_body(
            "    <!-- example\nCloses #62\n"
        )
        self.assertEqual(res_indented["status"], "PASS")
        self.assertEqual(res_indented["issues"], [62])

    def test_bom_only_fullwidth_space_and_halfwidth_katakana_edge_cases(self) -> None:
        res_bom = check_pr_closes.validate_pr_body("\ufeff   \n")
        self.assertEqual(res_bom["status"], "FAIL")
        self.assertTrue(any("空です" in err for err in res_bom["errors"]))

        res_fw = check_pr_closes.validate_pr_body("Closes\u3000#15\n")
        self.assertEqual(res_fw["status"], "FAIL")

        res_hw_kana = check_pr_closes.validate_pr_body("No-Issue: ｷﾝｷｭｳﾀｲｵｳ\n")
        self.assertEqual(res_hw_kana["status"], "PASS")
        self.assertTrue(res_hw_kana["exempt"])

    def test_empty_or_placeholder_no_issue_fails(self) -> None:
        for body in (
            "No-Issue:\n",
            "No-Issue:   \n",
            "No-Issue: <理由>\n",
            "No-Issue: <reason>\n",
            "No-Issue: ＜理由＞\n",
            "No-Issue: ---\n",
        ):
            with self.subTest(body=body):
                result = check_pr_closes.validate_pr_body(body)
                self.assertEqual(result["status"], "FAIL")
                self.assertTrue(any("No-Issue:" in err for err in result["errors"]))

    def test_alternative_keywords_warn_when_mixed_and_fail_when_alone(self) -> None:
        res_closes_mix = check_pr_closes.validate_pr_body("Closes #12\nResolves #34\n")
        self.assertEqual(res_closes_mix["status"], "PASS")
        self.assertEqual(res_closes_mix["issues"], [12])
        self.assertEqual(len(res_closes_mix["warnings"]), 1)
        self.assertIn("Resolves #34", res_closes_mix["warnings"][0])

        res_exempt_mix = check_pr_closes.validate_pr_body("No-Issue: 緊急復旧\nFixes #56\n")
        self.assertEqual(res_exempt_mix["status"], "PASS")
        self.assertTrue(res_exempt_mix["exempt"])
        self.assertEqual(len(res_exempt_mix["warnings"]), 1)
        self.assertIn("Fixes #56", res_exempt_mix["warnings"][0])

        res_only_alt = check_pr_closes.validate_pr_body("Resolves #15\n")
        self.assertEqual(res_only_alt["status"], "FAIL")
        self.assertTrue(any("Resolves #15" in err for err in res_only_alt["errors"]))

    def test_cli_supports_env_file_stdin_body_and_json(self) -> None:
        stdout_env = io.StringIO()
        with mock.patch.dict(os.environ, {"TEST_PR_BODY": "Closes #15\n"}, clear=False):
            with redirect_stdout(stdout_env):
                code_env = check_pr_closes.main(["--env", "TEST_PR_BODY", "--json"])
        self.assertEqual(code_env, 0)
        self.assertEqual(json.loads(stdout_env.getvalue())["issues"], [15])

        with tempfile.TemporaryDirectory() as tmpdir:
            body_file = Path(tmpdir) / "pr.md"
            body_file.write_text("\ufeff## 概要\n本文のみ\n", encoding="utf-8")
            stderr_file = io.StringIO()
            with redirect_stderr(stderr_file):
                code_file = check_pr_closes.main(["--file", str(body_file)])
            self.assertEqual(code_file, 1)
            self.assertIn("[FAIL]", stderr_file.getvalue())

        stdout_body = io.StringIO()
        with redirect_stdout(stdout_body):
            code_body = check_pr_closes.main(["--body", "No-Issue: テスト免除"])
        self.assertEqual(code_body, 0)
        self.assertIn("[PASS]", stdout_body.getvalue())

        stdout_stdin = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO("Closes #21\n")):
            with redirect_stdout(stdout_stdin):
                code_stdin = check_pr_closes.main(["--file", "-"])
        self.assertEqual(code_stdin, 0)
        self.assertIn("#21", stdout_stdin.getvalue())

    def test_cli_returns_exit_1_for_missing_file_unset_env_and_invalid_utf8(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            missing_file = Path(tmpdir) / "missing.md"
            stderr_missing = io.StringIO()
            with redirect_stderr(stderr_missing):
                code_missing = check_pr_closes.main(["--file", str(missing_file)])
            self.assertEqual(code_missing, 1)
            self.assertIn("[FAIL]", stderr_missing.getvalue())

            invalid_utf8 = Path(tmpdir) / "invalid.md"
            invalid_utf8.write_bytes(b"\xff\xfe\x80")
            stdout_invalid = io.StringIO()
            with redirect_stdout(stdout_invalid):
                code_invalid = check_pr_closes.main(["--file", str(invalid_utf8), "--json"])
            self.assertEqual(code_invalid, 1)
            parsed = json.loads(stdout_invalid.getvalue())
            self.assertEqual(parsed["status"], "FAIL")
            self.assertTrue(parsed["errors"])

        env_key = "CHECK_PR_CLOSES_UNSET_TEST_VAR"
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(env_key, None)
            stderr_env = io.StringIO()
            with redirect_stderr(stderr_env):
                code_env = check_pr_closes.main(["--env", env_key])
            self.assertEqual(code_env, 1)
            self.assertIn("[FAIL]", stderr_env.getvalue())


class TestPrBodyCheckWorkflow(unittest.TestCase):
    """Basic integrity tests for `.github/workflows/pr-body-check.yml`."""

    def test_workflow_passes_pr_body_safely_via_env(self) -> None:
        self.assertTrue(PR_BODY_WORKFLOW_PATH.is_file(), f"Missing {PR_BODY_WORKFLOW_PATH}")
        text = PR_BODY_WORKFLOW_PATH.read_text(encoding="utf-8")

        self.assertNotIn("\t", text)
        self.assertIn("pull_request:", text)
        for event_type in ("opened", "edited", "reopened", "synchronize"):
            self.assertIn(event_type, text)
        self.assertIn("PR_BODY: ${{ github.event.pull_request.body }}", text)
        self.assertIn("core/tools/check_pr_closes.py --env PR_BODY", text)

        run_lines = [line for line in text.splitlines() if "python" in line]
        for line in run_lines:
            self.assertNotIn("github.event.pull_request.body", line)

        self.assertIn('name: "Require Closes #<Issue>"', text)
        self.assertIn('- name: "Verify Closes #<Issue> in PR body"', text)

        try:
            import yaml  # type: ignore[import-not-found]
        except ModuleNotFoundError:
            yaml = None
        if yaml is not None:
            parsed = yaml.safe_load(text)
            self.assertIsInstance(parsed, dict)
            job = parsed["jobs"]["check-closes-issue"]
            self.assertEqual(job["name"], "Require Closes #<Issue>")
            self.assertEqual(job["steps"][-1]["name"], "Verify Closes #<Issue> in PR body")


if __name__ == "__main__":
    unittest.main()
