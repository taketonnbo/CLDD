#!/usr/bin/env python3
"""Unit tests for core/tools/project_tracker.py."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "core" / "tools"))

import project_tracker as pt  # noqa: E402


def _write_file(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _create_ja_canon_repo(root: Path, *, autonomous_mode: str = "full_auto") -> None:
    _write_file(
        root / "cldd.yml",
        (
            "schema_version: 1\n"
            "project:\n"
            '  name: "sample-ja"\n'
            '  default_branch: "develop"\n'
            "spec:\n"
            '  language: "ja"\n'
            "loop:\n"
            f'  autonomous_mode: "{autonomous_mode}"\n'
        ),
    )
    _write_file(
        root / "設計/原典/index.md",
        (
            "# 原典インデックス\n\n"
            "参照一覧: [CN-AUTH-001] は機能要件配下に定義されています。\n"
        ),
    )
    _write_file(
        root / "設計/原典/共通/00_プロジェクト憲法.md",
        (
            "# 原典：プロジェクト憲法\n\n"
            "## 2. 非機能要件\n"
            "- **[CN-APP-001] 応答速度基準**\n"
            "  - 主要操作は 1 秒以内に応答すること。\n\n"
            "## 3. 不変条件\n"
            "- **[CN-APP-INV-001]** `UserData` を明示確認なく破壊しないこと。\n\n"
            "```markdown\n"
            "- **[CN-FAKE-001] コードブロック内のサンプル要件**\n"
            "```\n"
            "~~~text\n"
            "[CN-FAKE-002] チルダコードブロック内\n"
            "~~~\n"
            "説明中のインラインコード `[CN-FAKE-003]` は無視されること。\n"
        ),
    )
    _write_file(
        root / "設計/原典/機能要件/01_認証.md",
        (
            "# 原典：認証\n\n"
            "## 2. 要件\n"
            "- **[CN-AUTH-001] メールアドレスによるサインイン**\n"
            "  - 正しい資格情報でログインできること。\n"
            "- **[CN-AUTH-002] サインアウト処理**\n"
            "  - セッションを破棄できること。\n\n"
            "## 3. 不変条件\n"
            "- **[CN-AUTH-INV-001]** パスワードを平文保存しないこと。\n"
        ),
    )


def _create_en_canon_repo(
    root: Path,
    *,
    req_id_pattern: str | None = None,
) -> None:
    pattern_line = (
        f'  requirement_id_pattern: "{req_id_pattern}"\n' if req_id_pattern else ""
    )
    _write_file(
        root / "cldd.yml",
        (
            "schema_version: 1\n"
            "project:\n"
            '  name: "sample-en"\n'
            '  default_branch: "main"\n'
            "spec:\n"
            '  language: "en"\n'
            f"{pattern_line}"
        ),
    )
    prefix = "REQ" if req_id_pattern and "REQ-" in req_id_pattern else "CN"
    _write_file(
        root / "docs/specs/canon/index.md",
        f"# Canon Index\n\nIndex mention [{prefix}-ORD-001] should be ignored.\n",
    )
    _write_file(
        root / "docs/specs/canon/common/00_constitution.md",
        (
            "# Canon: Project Constitution\n\n"
            f"### [{prefix}-APP-001] Fast Startup\n"
            f"- **[{prefix}-APP-INV-001]** Never corrupt persisted files.\n"
        ),
    )
    _write_file(
        root / "docs/specs/canon/requirements/01_orders.md",
        (
            "# Canon: Orders\n\n"
            "| ID | Requirement | Notes |\n"
            "| :--- | :--- | :--- |\n"
            f"| {prefix}-ORD-001 | Create a new order | Standard flow |\n"
            f"| {prefix}-ORD-INV-001 | Order total must not be negative | Invariant |\n"
            "\n```bash\n"
            f"echo {prefix}-ORD-999\n"
            "```\n"
        ),
    )


class TestProjectTracker(unittest.TestCase):
    """Tests for Canon scanning, state persistence, GitHub sync, collation merge, and CLI."""

    def test_scan_canon_ja_layout_ignores_code_blocks_and_index(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo_ja"
            _create_ja_canon_repo(repo)

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = pt.main(
                    ["--repo-root", str(repo), "--scan-canon", "--offline", "--json"]
                )
            self.assertEqual(rc, 0)
            data = json.loads(buf.getvalue())

            req_ids = [r["id"] for r in data["requirements"]]
            self.assertEqual(
                req_ids,
                [
                    "CN-APP-001",
                    "CN-APP-INV-001",
                    "CN-AUTH-001",
                    "CN-AUTH-002",
                    "CN-AUTH-INV-001",
                ],
            )
            by_id = {r["id"]: r for r in data["requirements"]}
            self.assertEqual(by_id["CN-APP-001"]["area"], "APP")
            self.assertEqual(by_id["CN-APP-001"]["kind"], "requirement")
            self.assertEqual(by_id["CN-APP-001"]["title"], "応答速度基準")
            self.assertEqual(by_id["CN-APP-001"]["file"], "設計/原典/共通/00_プロジェクト憲法.md")
            self.assertEqual(by_id["CN-APP-001"]["subdir"], "共通")
            self.assertGreater(by_id["CN-APP-001"]["line"], 0)

            self.assertEqual(by_id["CN-APP-INV-001"]["kind"], "invariant")
            self.assertIn("UserData", by_id["CN-APP-INV-001"]["title"])
            self.assertEqual(by_id["CN-AUTH-001"]["area"], "AUTH")
            self.assertEqual(by_id["CN-AUTH-001"]["subdir"], "機能要件")
            self.assertEqual(by_id["CN-AUTH-INV-001"]["kind"], "invariant")
            self.assertEqual(data["summary"]["total"], 5)
            self.assertEqual(data["summary"]["unplanned"], 5)
            self.assertFalse(data["summary"]["project_completed"])

    def test_scan_canon_en_layout_and_custom_id_pattern(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_en = Path(tmp) / "repo_en"
            _create_en_canon_repo(repo_en)

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = pt.main(["--repo-root", str(repo_en), "--scan-canon", "--json"])
            self.assertEqual(rc, 0)
            data = json.loads(buf.getvalue())
            by_id = {r["id"]: r for r in data["requirements"]}
            self.assertEqual(
                set(by_id.keys()),
                {"CN-APP-001", "CN-APP-INV-001", "CN-ORD-001", "CN-ORD-INV-001"},
            )
            self.assertEqual(by_id["CN-APP-001"]["title"], "Fast Startup")
            self.assertEqual(by_id["CN-ORD-001"]["title"], "Create a new order")
            self.assertEqual(by_id["CN-ORD-INV-001"]["kind"], "invariant")
            self.assertEqual(by_id["CN-ORD-INV-001"]["area"], "ORD")

            # Custom requirement_id_pattern
            repo_custom = Path(tmp) / "repo_custom"
            _create_en_canon_repo(
                repo_custom,
                req_id_pattern=r"^REQ-[A-Z0-9]{2,6}-(?:INV-)?[0-9]{3}$",
            )
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = pt.main(["--repo-root", str(repo_custom), "--scan-canon", "--json"])
            self.assertEqual(rc2, 0)
            data2 = json.loads(buf2.getvalue())
            self.assertEqual(
                {r["id"] for r in data2["requirements"]},
                {"REQ-APP-001", "REQ-APP-INV-001", "REQ-ORD-001", "REQ-ORD-INV-001"},
            )

    def test_persistence_and_resume_across_sessions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo_persist"
            _create_ja_canon_repo(repo)
            state_path = repo / ".agent_logs" / "project_loop_state.json"

            # --no-save does not create state file
            buf0 = io.StringIO()
            with redirect_stdout(buf0):
                rc0 = pt.main(
                    ["--repo-root", str(repo), "--scan-canon", "--no-save", "--json"]
                )
            self.assertEqual(rc0, 0)
            self.assertFalse(state_path.exists())

            # Record collation & block -> persists state file
            col_file = repo / ".agent_logs" / "col_init.json"
            _write_file(
                col_file,
                json.dumps(
                    {
                        "source": "collate-specs:APP",
                        "results": [
                            {"id": "CN-APP-001", "verdict": "Matched", "detail": "OK"}
                        ],
                        "extra": [
                            {
                                "id": "UNDOC-01",
                                "area": "APP",
                                "title": "Undocumented shortcut",
                                "detail": "Needs RFC",
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
            )
            buf1 = io.StringIO()
            with redirect_stdout(buf1):
                rc1 = pt.main(
                    [
                        "--repo-root",
                        str(repo),
                        "--record-collation",
                        str(col_file),
                        "--mark-blocked",
                        "CN-AUTH-002",
                        "--reason",
                        "原典解釈確認待ち",
                        "--json",
                    ]
                )
            self.assertEqual(rc1, 0)
            self.assertTrue(state_path.is_file())

            # Resume in a fresh invocation without flags -> state preserved
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = pt.main(["--repo-root", str(repo), "--status", "--offline", "--json"])
            self.assertEqual(rc2, 0)
            resumed = json.loads(buf2.getvalue())
            by_id = {r["id"]: r for r in resumed["requirements"]}
            self.assertEqual(by_id["CN-APP-001"]["status"], "verified")
            self.assertEqual(by_id["CN-AUTH-002"]["status"], "blocked")
            self.assertEqual(by_id["CN-AUTH-002"]["blocked"]["reason"], "原典解釈確認待ち")
            self.assertEqual(len(resumed["extra_findings"]), 1)
            self.assertEqual(resumed["extra_findings"][0]["id"], "UNDOC-01")

    def test_github_sync_correlates_issues_epics_prs_and_offline_skips_gh(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo_gh"
            _create_ja_canon_repo(repo)

            fake_issues = [
                {
                    "number": 10,
                    "title": "[Epic] 認証機能構築",
                    "body": "対象要件: `CN-AUTH-001`, `CN-AUTH-002`, `CN-AUTH-INV-001`",
                    "state": "OPEN",
                    "url": "https://example.invalid/issues/10",
                    "labels": [{"name": "epic"}],
                },
                {
                    "number": 11,
                    "title": "[機能追加] サインイン実装",
                    "body": "担当要件: `CN-AUTH-001`",
                    "state": "OPEN",
                    "url": "https://example.invalid/issues/11",
                    "labels": [{"name": "enhancement"}],
                },
                {
                    "number": 12,
                    "title": "[機能追加] サインアウト実装",
                    "body": "担当要件: [CN-AUTH-002]",
                    "state": "OPEN",
                    "url": "https://example.invalid/issues/12",
                    "labels": [{"name": "enhancement"}],
                },
                {
                    "number": 13,
                    "title": "[機能追加] パスワードハッシュ化",
                    "body": "担当要件: CN-AUTH-INV-001",
                    "state": "CLOSED",
                    "url": "https://example.invalid/issues/13",
                    "labels": [{"name": "enhancement"}],
                },
            ]
            fake_prs = [
                {
                    "number": 21,
                    "title": "[機能追加] サインイン (#11)",
                    "body": "Closes #11",
                    "state": "OPEN",
                    "isDraft": False,
                    "headRefName": "feat/11-signin",
                    "baseRefName": "epic/10-auth",
                    "url": "https://example.invalid/pull/21",
                    "mergedAt": None,
                },
                {
                    "number": 23,
                    "title": "[機能追加] パスワードハッシュ化 (#13)",
                    "body": "Closes #13",
                    "state": "MERGED",
                    "isDraft": False,
                    "headRefName": "feat/13-hash",
                    "baseRefName": "epic/10-auth",
                    "url": "https://example.invalid/pull/23",
                    "mergedAt": "2026-01-01T00:00:00Z",
                },
            ]

            def fake_run_command(
                cmd: list[str], timeout: int = 30, cwd: Path | None = None
            ) -> tuple[int, str, str]:
                self.assertEqual(cmd[0], "gh")
                if cmd[1] == "issue":
                    return 0, json.dumps(fake_issues), ""
                if cmd[1] == "pr":
                    return 0, json.dumps(fake_prs), ""
                raise AssertionError(f"Unexpected gh command: {cmd}")

            buf = io.StringIO()
            with (
                mock.patch.object(pt, "run_command", side_effect=fake_run_command),
                redirect_stdout(buf),
            ):
                rc = pt.main(["--repo-root", str(repo), "--sync-github", "--json"])
            self.assertEqual(rc, 0)
            data = json.loads(buf.getvalue())
            by_id = {r["id"]: r for r in data["requirements"]}

            self.assertTrue(data["github"]["synced"])
            self.assertEqual(by_id["CN-APP-001"]["status"], "unplanned")
            # PR #21 links to #11 via Closes #11 -> inherits CN-AUTH-001 -> in_progress
            self.assertEqual(by_id["CN-AUTH-001"]["status"], "in_progress")
            self.assertEqual(by_id["CN-AUTH-001"]["open_prs"], [21])
            self.assertEqual(by_id["CN-AUTH-001"]["epics"], [10])
            # Issue #12 is open without PR -> planned
            self.assertEqual(by_id["CN-AUTH-002"]["status"], "planned")
            # PR #23 merged & #13 closed -> implemented (awaiting collation)
            self.assertEqual(by_id["CN-AUTH-INV-001"]["status"], "implemented")
            self.assertEqual(by_id["CN-AUTH-INV-001"]["merged_prs"], [23])

            # Offline mode must never call gh
            buf_off = io.StringIO()
            with (
                mock.patch.object(
                    pt, "run_command", side_effect=AssertionError("gh must not run offline")
                ),
                redirect_stdout(buf_off),
            ):
                rc_off = pt.main(
                    ["--repo-root", str(repo), "--sync-github", "--offline", "--json"]
                )
            self.assertEqual(rc_off, 0)
            data_off = json.loads(buf_off.getvalue())
            self.assertTrue(data_off["github"]["offline"])
            self.assertTrue(any("--offline" in w for w in data_off["warnings"]))

    def test_gh_missing_or_failure_degrades_safely_and_preserves_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo_gh_fail"
            _create_ja_canon_repo(repo)

            # Seed initial successful sync
            initial_issues = [
                {
                    "number": 5,
                    "title": "[機能追加] 応答速度",
                    "body": "要件: CN-APP-001",
                    "state": "OPEN",
                    "url": "https://example.invalid/issues/5",
                    "labels": [],
                }
            ]

            def ok_run(cmd: list[str], timeout: int = 30, cwd: Path | None = None) -> tuple[int, str, str]:
                if cmd[1] == "issue":
                    return 0, json.dumps(initial_issues), ""
                return 0, "[]", ""

            with (
                mock.patch.object(pt, "run_command", side_effect=ok_run),
                redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(pt.main(["--repo-root", str(repo), "--sync-github"]), 0)

            # Next run: gh missing (rc=127) -> must degrade safely and keep cached issue #5
            def missing_gh(
                cmd: list[str], timeout: int = 30, cwd: Path | None = None
            ) -> tuple[int, str, str]:
                return 127, "", "コマンドが見つかりません: gh"

            buf = io.StringIO()
            with (
                mock.patch.object(pt, "run_command", side_effect=missing_gh),
                redirect_stdout(buf),
            ):
                rc = pt.main(["--repo-root", str(repo), "--sync-github", "--json"])
            self.assertEqual(rc, 0)
            data = json.loads(buf.getvalue())
            self.assertFalse(data["github"]["synced"])
            self.assertIn("gh", data["github"]["error"])
            self.assertTrue(any("取得に失敗" in w for w in data["warnings"]))
            by_id = {r["id"]: r for r in data["requirements"]}
            self.assertEqual(by_id["CN-APP-001"]["status"], "planned")

    def test_record_collation_merges_all_verdicts_and_handles_diverged_regression(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo_col"
            _create_ja_canon_repo(repo)

            # First simulate CN-AUTH-001 as closed/merged (implemented)
            def sync_closed(
                cmd: list[str], timeout: int = 30, cwd: Path | None = None
            ) -> tuple[int, str, str]:
                if cmd[1] == "issue":
                    return (
                        0,
                        json.dumps(
                            [
                                {
                                    "number": 1,
                                    "title": "Auth",
                                    "body": "CN-AUTH-001 CN-AUTH-002",
                                    "state": "CLOSED",
                                    "url": "",
                                    "labels": [],
                                }
                            ]
                        ),
                        "",
                    )
                return 0, "[]", ""

            with (
                mock.patch.object(pt, "run_command", side_effect=sync_closed),
                redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(pt.main(["--repo-root", str(repo), "--sync-github"]), 0)

            # Record collation with Japanese/English aliases + Diverged + Missing + Extra
            col1 = repo / ".agent_logs" / "col1.json"
            _write_file(
                col1,
                json.dumps(
                    {
                        "source": "collate-specs:AUTH",
                        "results": [
                            {"id": "CN-AUTH-001", "verdict": "乖離 (Divergence)", "detail": "エラー文言不一致"},
                            {"id": "CN-AUTH-002", "verdict": "Missing", "detail": "未実装"},
                            {"id": "CN-AUTH-INV-001", "verdict": "一致 (Match)", "detail": "適合"},
                            {
                                "id": "UNDOC-01",
                                "area": "AUTH",
                                "verdict": "未定義挙動 (Undocumented in Canon)",
                                "title": "自動再ログイン",
                                "detail": "原典未記載",
                            },
                        ],
                    },
                    ensure_ascii=False,
                ),
            )
            buf1 = io.StringIO()
            with redirect_stdout(buf1):
                rc1 = pt.main(
                    ["--repo-root", str(repo), "--record-collation", str(col1), "--json"]
                )
            self.assertEqual(rc1, 0)
            d1 = json.loads(buf1.getvalue())
            by_id = {r["id"]: r for r in d1["requirements"]}
            # Even though issue #1 was closed, Diverged/Missing without open fix issue -> unplanned
            self.assertEqual(by_id["CN-AUTH-001"]["status"], "unplanned")
            self.assertEqual(by_id["CN-AUTH-001"]["collation"]["verdict"], "Diverged")
            self.assertEqual(by_id["CN-AUTH-002"]["status"], "unplanned")
            self.assertEqual(by_id["CN-AUTH-002"]["collation"]["verdict"], "Missing")
            self.assertEqual(by_id["CN-AUTH-INV-001"]["status"], "verified")
            self.assertEqual(d1["summary"]["collation_diverged"], 1)
            self.assertEqual(d1["summary"]["collation_missing"], 1)
            self.assertEqual(d1["summary"]["extra_findings_count"], 1)

            actions = [a["action"] for a in d1["next"]["recommended_actions"]]
            self.assertIn("resolve_extra_findings", actions)
            self.assertIn("create_fix_issues", actions)

            # Merge shorthand map for APP without losing AUTH records
            col2 = repo / ".agent_logs" / "col2.json"
            _write_file(
                col2,
                json.dumps(
                    {
                        "CN-APP-001": "Matched",
                        "CN-APP-INV-001": {"verdict": "Matched", "detail": "OK"},
                        "resolved_extra_ids": ["UNDOC-01"],
                    }
                ),
            )
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = pt.main(
                    ["--repo-root", str(repo), "--record-collation", str(col2), "--json"]
                )
            self.assertEqual(rc2, 0)
            d2 = json.loads(buf2.getvalue())
            by_id2 = {r["id"]: r for r in d2["requirements"]}
            self.assertEqual(by_id2["CN-APP-001"]["status"], "verified")
            self.assertEqual(by_id2["CN-APP-INV-001"]["status"], "verified")
            self.assertEqual(by_id2["CN-AUTH-INV-001"]["status"], "verified")
            self.assertEqual(d2["summary"]["extra_findings_count"], 0)

    def test_mark_blocked_clear_blocked_and_halt_threshold(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo_block"
            _create_ja_canon_repo(repo)

            # Block 1 requirement -> non-halting
            buf1 = io.StringIO()
            with redirect_stdout(buf1):
                rc1 = pt.main(
                    [
                        "--repo-root",
                        str(repo),
                        "--mark-blocked",
                        "CN-APP-001",
                        "--reason",
                        "性能目標確認",
                        "--json",
                    ]
                )
            self.assertEqual(rc1, 0)
            d1 = json.loads(buf1.getvalue())
            self.assertEqual(d1["summary"]["blocked"], 1)
            self.assertFalse(d1["next"]["halt_recommended"])

            # Block 2nd requirement -> halt_recommended True
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = pt.main(
                    [
                        "--repo-root",
                        str(repo),
                        "--mark-blocked",
                        "CN-AUTH-001",
                        "--reason",
                        "外部認証キー待ち",
                        "--json",
                    ]
                )
            self.assertEqual(rc2, 0)
            d2 = json.loads(buf2.getvalue())
            self.assertEqual(d2["summary"]["blocked"], 2)
            self.assertTrue(d2["next"]["halt_recommended"])
            self.assertEqual(d2["next"]["primary_action"]["action"], "halt_and_escalate")

            # Clear one block -> halt cleared
            buf3 = io.StringIO()
            with redirect_stdout(buf3):
                rc3 = pt.main(
                    ["--repo-root", str(repo), "--clear-blocked", "CN-AUTH-001", "--json"]
                )
            self.assertEqual(rc3, 0)
            d3 = json.loads(buf3.getvalue())
            self.assertEqual(d3["summary"]["blocked"], 1)
            self.assertFalse(d3["next"]["halt_recommended"])

            # Same ID for mark and clear -> error
            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                rc_err = pt.main(
                    [
                        "--repo-root",
                        str(repo),
                        "--mark-blocked",
                        "CN-APP-001",
                        "--clear-blocked",
                        "CN-APP-001",
                    ]
                )
            self.assertEqual(rc_err, 1)
            self.assertIn("同時指定", err_buf.getvalue())

            # Unknown requirement ID -> error
            err_buf2 = io.StringIO()
            with redirect_stderr(err_buf2):
                rc_err2 = pt.main(
                    ["--repo-root", str(repo), "--mark-blocked", "CN-NONE-999"]
                )
            self.assertEqual(rc_err2, 1)
            self.assertIn("存在しません", err_buf2.getvalue())

    def test_completion_criteria_and_next_action_progression(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo_complete"
            _create_ja_canon_repo(repo)

            # Step 1: Unplanned -> plan_next_epic
            buf_next = io.StringIO()
            with redirect_stdout(buf_next):
                self.assertEqual(
                    pt.main(["--repo-root", str(repo), "--next", "--json"]), 0
                )
            next_data = json.loads(buf_next.getvalue())
            self.assertFalse(next_data["project_completed"])
            self.assertEqual(next_data["primary_action"]["action"], "plan_next_epic")

            # Step 2: All requirements matched via collation, but one required open issue exists
            col_all = repo / ".agent_logs" / "col_all.json"
            _write_file(
                col_all,
                json.dumps(
                    {
                        "CN-APP-001": "Matched",
                        "CN-APP-INV-001": "Matched",
                        "CN-AUTH-001": "Matched",
                        "CN-AUTH-002": "Matched",
                        "CN-AUTH-INV-001": "Matched",
                    }
                ),
            )

            def sync_with_open_issue(
                cmd: list[str], timeout: int = 30, cwd: Path | None = None
            ) -> tuple[int, str, str]:
                if cmd[1] == "issue":
                    return (
                        0,
                        json.dumps(
                            [
                                {
                                    "number": 99,
                                    "title": "[Epic] Final Epic",
                                    "body": "CN-AUTH-001",
                                    "state": "OPEN",
                                    "url": "",
                                    "labels": [{"name": "epic"}],
                                }
                            ]
                        ),
                        "",
                    )
                return 0, "[]", ""

            buf_open = io.StringIO()
            with (
                mock.patch.object(pt, "run_command", side_effect=sync_with_open_issue),
                redirect_stdout(buf_open),
            ):
                rc = pt.main(
                    [
                        "--repo-root",
                        str(repo),
                        "--record-collation",
                        str(col_all),
                        "--sync-github",
                        "--json",
                    ]
                )
            self.assertEqual(rc, 0)
            d_open = json.loads(buf_open.getvalue())
            self.assertEqual(d_open["summary"]["verified"], 5)
            self.assertFalse(d_open["summary"]["project_completed"])
            self.assertEqual(d_open["next"]["primary_action"]["action"], "close_open_issues")

            # Step 3: All required issues closed (optional '要確認' issue allowed) -> COMPLETED
            def sync_all_closed(
                cmd: list[str], timeout: int = 30, cwd: Path | None = None
            ) -> tuple[int, str, str]:
                if cmd[1] == "issue":
                    return (
                        0,
                        json.dumps(
                            [
                                {
                                    "number": 99,
                                    "title": "[Epic] Final Epic",
                                    "body": "CN-AUTH-001",
                                    "state": "CLOSED",
                                    "url": "",
                                    "labels": [{"name": "epic"}],
                                },
                                {
                                    "number": 100,
                                    "title": "[改善候補] 任意の振り返り提案",
                                    "body": "",
                                    "state": "OPEN",
                                    "url": "",
                                    "labels": [{"name": "要確認"}],
                                },
                            ]
                        ),
                        "",
                    )
                return 0, "[]", ""

            buf_done = io.StringIO()
            with (
                mock.patch.object(pt, "run_command", side_effect=sync_all_closed),
                redirect_stdout(buf_done),
            ):
                rc_done = pt.main(
                    ["--repo-root", str(repo), "--sync-github", "--status", "--json"]
                )
            self.assertEqual(rc_done, 0)
            d_done = json.loads(buf_done.getvalue())
            self.assertTrue(d_done["summary"]["project_completed"])
            self.assertEqual(d_done["summary"]["completion_percent"], 100.0)
            self.assertEqual(d_done["next"]["primary_action"]["action"], "project_complete")

            # Human-readable text outputs for --status, --scan-canon, --next
            for flag in ("--status", "--scan-canon", "--next"):
                txt_buf = io.StringIO()
                with redirect_stdout(txt_buf):
                    self.assertEqual(
                        pt.main(["--repo-root", str(repo), "--offline", flag]), 0
                    )
                self.assertIn("COMPLETED", txt_buf.getvalue())

    def test_error_handling_corrupt_state_invalid_collation_and_path_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo_err"
            _create_ja_canon_repo(repo)
            state_path = repo / ".agent_logs" / "project_loop_state.json"

            # 1. Non-dict existing state file -> error and untouched
            _write_file(state_path, '["not", "a", "dict"]\n')
            err1 = io.StringIO()
            with redirect_stderr(err1):
                rc1 = pt.main(["--repo-root", str(repo), "--status"])
            self.assertEqual(rc1, 1)
            self.assertIn("JSON オブジェクト", err1.getvalue())
            self.assertEqual(state_path.read_text(encoding="utf-8"), '["not", "a", "dict"]\n')

            # 2. Corrupt JSON state file -> error
            _write_file(state_path, "{invalid json")
            err2 = io.StringIO()
            with redirect_stderr(err2):
                rc2 = pt.main(["--repo-root", str(repo), "--status"])
            self.assertEqual(rc2, 1)
            self.assertIn("破損", err2.getvalue())
            state_path.unlink()

            # 3. Invalid collation files (missing, non-dict, bad verdict, bad results type)
            for name, content in (
                ("non_dict.json", '["bad"]'),
                ("bad_verdict.json", '{"CN-APP-001": "UNKNOWN_STATE"}'),
                ("bad_results.json", '{"results": "not-a-list"}'),
            ):
                bad_col = repo / ".agent_logs" / name
                _write_file(bad_col, content)
                err_c = io.StringIO()
                with redirect_stderr(err_c):
                    rc_c = pt.main(
                        ["--repo-root", str(repo), "--record-collation", str(bad_col)]
                    )
                self.assertEqual(rc_c, 1, f"Expected failure for {name}")
                self.assertIn("[ERROR]", err_c.getvalue())

            err_missing = io.StringIO()
            with redirect_stderr(err_missing):
                rc_m = pt.main(
                    ["--repo-root", str(repo), "--record-collation", "does_not_exist.json"]
                )
            self.assertEqual(rc_m, 1)
            self.assertIn("見つかりません", err_missing.getvalue())

            # 4. Path traversal via --state-file
            outside = Path(tmp) / "outside_escape.json"
            err_pt = io.StringIO()
            with redirect_stderr(err_pt):
                rc_pt = pt.main(
                    [
                        "--repo-root",
                        str(repo),
                        "--state-file",
                        "../outside_escape.json",
                    ]
                )
            self.assertEqual(rc_pt, 1)
            self.assertIn("パストラバーサル", err_pt.getvalue())
            self.assertFalse(outside.exists())

            # 5. Path traversal via cldd.yml git.log_dir
            _write_file(
                repo / "cldd.yml",
                'schema_version: 1\ngit:\n  log_dir: "../escape_logs"\n',
            )
            err_ld = io.StringIO()
            with redirect_stderr(err_ld):
                rc_ld = pt.main(["--repo-root", str(repo), "--status"])
            self.assertEqual(rc_ld, 1)
            self.assertIn("パストラバーサル", err_ld.getvalue())

            # 6. Invalid cldd.yml schema
            _write_file(repo / "cldd.yml", "schema_version: 999\n")
            err_cfg = io.StringIO()
            with redirect_stderr(err_cfg):
                rc_cfg = pt.main(["--repo-root", str(repo), "--status"])
            self.assertEqual(rc_cfg, 1)
            self.assertIn("[ERROR]", err_cfg.getvalue())

            # 7. Path traversal via spec.canon_dir
            _write_file(
                repo / "cldd.yml",
                'schema_version: 1\nspec:\n  canon_dir: "../outside_canon"\n',
            )
            err_cd = io.StringIO()
            with redirect_stderr(err_cd):
                rc_cd = pt.main(["--repo-root", str(repo), "--scan-canon"])
            self.assertEqual(rc_cd, 1)
            self.assertIn("パストラバーサル", err_cd.getvalue())

    def test_empty_or_missing_canon_recommends_halt_and_rejects_mark_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo_empty_canon"
            _write_file(
                repo / "cldd.yml",
                'schema_version: 1\nproject:\n  name: "empty"\nspec:\n  language: "en"\n',
            )
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = pt.main(["--repo-root", str(repo), "--status", "--offline", "--json"])
            self.assertEqual(rc, 0)
            data = json.loads(buf.getvalue())
            self.assertEqual(data["summary"]["total"], 0)
            self.assertFalse(data["summary"]["project_completed"])
            self.assertTrue(data["next"]["halt_recommended"])
            self.assertEqual(data["next"]["primary_action"]["action"], "halt_and_escalate")

            err = io.StringIO()
            with redirect_stderr(err):
                rc_blk = pt.main(
                    ["--repo-root", str(repo), "--mark-blocked", "CN-APP-001"]
                )
            self.assertEqual(rc_blk, 1)
            self.assertIn("存在しません", err.getvalue())


if __name__ == "__main__":
    unittest.main()
