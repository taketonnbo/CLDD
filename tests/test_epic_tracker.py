#!/usr/bin/env python3
"""Unit tests for core/tools/epic_tracker.py."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "core" / "tools"))

import epic_tracker as et  # noqa: E402


class TestEpicTracker(unittest.TestCase):
    """Tests for Epic body parsing, worktree tracking, slot calculation, and cldd.yml integration."""

    def test_parse_epic_body_tables_and_checklists(self) -> None:
        body = """## 子 Issue 一覧

| 順序 | 子 Issue | スコープ | 依存 |
| :--- | :--- | :--- | :--- |
| 1 | #2 | cldd.yml loader | なし |
| 2 | #3 | verify_loop.py | #2 |
| 2 | #4 | rules and skills | #2 |
| 3 | #5 | templates | #3, #4 |

## 関連 Issue
- [ ] #999 should be ignored under related issues heading
"""
        specs, warnings = et.parse_epic_body(body, epic_number=1)
        self.assertEqual(warnings, [])
        self.assertEqual([s.number for s in specs], [2, 3, 4, 5])
        by_num = {s.number: s for s in specs}
        self.assertEqual(by_num[2].depends_on, [])
        self.assertEqual(by_num[3].depends_on, [2])
        self.assertEqual(by_num[4].depends_on, [2])
        self.assertEqual(by_num[5].depends_on, [3, 4])

    def test_parse_managed_worktrees_respects_custom_worktree_dir(self) -> None:
        porcelain = """worktree /repo
HEAD 1111111
branch refs/heads/main

worktree /repo/.custom_wts/issue-3
HEAD 2222222
branch refs/heads/feat/3-verifier

worktree /repo/.custom_wts/epic-1
HEAD 3333333
branch refs/heads/epic/1-foundation
"""
        managed = et.parse_managed_worktrees_porcelain(porcelain, worktree_dir=".custom_wts")
        self.assertEqual(len(managed), 2)
        self.assertEqual(managed[0]["issue_number"], 3)
        self.assertEqual(managed[1]["epic_number"], 1)

    def test_compute_next_actions_accounts_for_external_worktrees_and_default_branch(self) -> None:
        children = [
            {
                "number": 2,
                "order": 1,
                "parallel_group": 1,
                "title": "Config",
                "status": "merged",
                "status_reason": "merged",
                "blocked_reason": "",
                "depends_on": [],
                "unmet_depends": [],
                "pr": {"number": 10, "state": "MERGED", "base_branch": "epic/1-foundation"},
                "worktree": None,
            },
            {
                "number": 3,
                "order": 2,
                "parallel_group": 2,
                "title": "Verifier",
                "status": "pending",
                "status_reason": "ready",
                "blocked_reason": "",
                "depends_on": [2],
                "unmet_depends": [],
                "pr": None,
                "worktree": None,
            },
            {
                "number": 4,
                "order": 2,
                "parallel_group": 2,
                "title": "Rules",
                "status": "pending",
                "status_reason": "ready",
                "blocked_reason": "",
                "depends_on": [2],
                "unmet_depends": [],
                "pr": None,
                "worktree": None,
            },
        ]
        # External session holds 1 worktree, max_parallel=2 -> only 1 available slot
        managed_wts = [
            {
                "name": "issue-99",
                "path": "/repo/.agent_worktrees/issue-99",
                "branch": "fix/99-other",
                "issue_number": 99,
                "epic_number": None,
            }
        ]
        int_branch = {
            "name": "epic/1-foundation",
            "default_branch": "main",
            "exists_local": True,
            "exists_remote": True,
            "ahead_of_base": 1,
            "behind_base": 0,
        }
        nxt = et.compute_next_actions(
            children,
            epic_number=1,
            max_parallel=2,
            integration_branch=int_branch,
            integration_pr=None,
            managed_worktrees=managed_wts,
            default_branch="main",
            tools_prefix="core/tools",
        )
        slots = nxt["parallel_slots"]
        self.assertEqual(slots["max_parallel"], 2)
        self.assertEqual(slots["active_slots"], 1)
        self.assertEqual(slots["available_slots"], 1)
        self.assertEqual(slots["external_worktree_count"], 1)
        self.assertEqual(nxt["primary_action"]["action"], "start_issue")
        self.assertEqual(nxt["primary_action"]["issues"], [3])

    def test_offline_mode_reads_cldd_yml_log_dir_and_max_parallel(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            (root / "cldd.yml").write_text(
                """schema_version: 1
project:
  name: "tracker-test"
  default_branch: "main"
git:
  worktree_dir: ".wts"
  log_dir: ".logs"
loop:
  max_parallel: 2
  autonomous_mode: "full_auto"
github:
  merge_strategy: "squash"
""",
                encoding="utf-8",
            )
            state_dir = root / ".logs"
            state_dir.mkdir()
            state_file = state_dir / "epic_1_state.json"
            sample_state = {
                "schema_version": 1,
                "updated_at": "2026-01-01T00:00:00Z",
                "state_file": ".logs/epic_1_state.json",
                "epic": {"number": 1, "title": "Foundation", "state": "OPEN", "url": ""},
                "integration_branch": {
                    "name": "epic/1-foundation",
                    "default_branch": "main",
                    "exists_local": True,
                    "exists_remote": True,
                    "ahead_of_base": 3,
                    "behind_base": 0,
                },
                "integration_pr": {
                    "number": 50,
                    "title": "[Epic] Foundation",
                    "state": "OPEN",
                    "is_draft": False,
                    "head_branch": "epic/1-foundation",
                    "base_branch": "main",
                    "url": "",
                    "review_decision": "APPROVED",
                    "unresolved_review_threads": 0,
                    "ci_state": "PASS",
                    "mergeable": "MERGEABLE",
                    "merge_state_status": "CLEAN",
                    "has_conflict": False,
                    "needs_sync": False,
                },
                "summary": {
                    "total": 1,
                    "pending": 0,
                    "waiting_deps": 0,
                    "implementing": 0,
                    "in_review": 0,
                    "fixing_review": 0,
                    "merged": 1,
                    "blocked": 0,
                },
                "children": [
                    {
                        "number": 2,
                        "order": 1,
                        "parallel_group": 1,
                        "title": "Done",
                        "status": "merged",
                        "status_reason": "merged",
                        "blocked_reason": "",
                        "depends_on": [],
                        "unmet_depends": [],
                        "pr": None,
                        "worktree": None,
                    }
                ],
                "next": {},
                "blocked_overrides": {},
                "warnings": [],
            }
            state_file.write_text(json.dumps(sample_state), encoding="utf-8")

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = et.main([
                    "--epic", "1",
                    "--offline",
                    "--repo-root", str(root),
                    "--json",
                ])
            self.assertEqual(rc, 0)
            out = json.loads(buf.getvalue())
            self.assertEqual(out["next"]["parallel_slots"]["max_parallel"], 2)
            primary = out["next"]["primary_action"]
            self.assertEqual(primary["action"], "merge_integration_pr")
            self.assertIn("--squash", primary["command_hint"])

    def test_parse_checklist_parenthetical_issue_number_excludes_pr_and_depends(self) -> None:
        body = """## 子 Issue
- [x] Phase 0: 基盤構築（#201 / PR #209 マージ済み）
- [x] Phase 1: API 実装（PR #210 / #202 完了）
- [ ] Phase 203: 単体テスト (#203)
- [ ] PR #211 をレビューする
- [ ] 調査タスク（依存: #204）
- [ ] 複数依存（依存: #204, #205）
- [ ] 依存先表記（依存先: #206）
- [ ] 複数PR（PR #209, #210 待ち）
- [ ] 修正キーワード列挙（Fixes #207 / #208）
- [ ] クローズ列挙（Closes #212, #213）
"""
        specs, warnings = et.parse_epic_body(body, epic_number=200)
        self.assertEqual([s.number for s in specs], [201, 202, 203])
        self.assertEqual(warnings, [])
        by_num = {s.number: s for s in specs}
        self.assertIn("Phase 203", by_num[203].title_hint)

    def test_parse_table_with_group_column_preserves_parallel_groups_without_depends_col(self) -> None:
        body = """## サブ Issue 一覧

| グループ | Issue | 内容 |
| :--- | :--- | :--- |
| G0（前提） | #222 | 共通型定義 |
| G1（並列可） | #223 | コア A |
| G1（並列可） | #224 | コア B |
| G2（統合） | #225 | 結合テスト |
"""
        specs, warnings = et.parse_epic_body(body, epic_number=221)
        self.assertEqual(warnings, [])
        by_num = {s.number: s for s in specs}
        self.assertEqual(by_num[222].parallel_group, 0)
        self.assertEqual(by_num[222].depends_on, [])
        self.assertEqual(by_num[223].parallel_group, 1)
        self.assertEqual(by_num[223].depends_on, [222])
        self.assertEqual(by_num[224].parallel_group, 1)
        self.assertEqual(by_num[224].depends_on, [222])
        self.assertEqual(by_num[225].parallel_group, 2)
        self.assertEqual(by_num[225].depends_on, [223, 224])

    def test_parse_table_group_column_overrides_sequential_order_column(self) -> None:
        body = """| 順序 | グループ | Issue | スコープ |
| :--- | :--- | :--- | :--- |
| 1 | G0 | #10 | base |
| 2 | G1 | #11 | part A |
| 3 | G1 | #12 | part B |
| 4 | G2 | #13 | finish |
"""
        specs, warnings = et.parse_epic_body(body, epic_number=1)
        self.assertEqual(warnings, [])
        by_num = {s.number: s for s in specs}
        self.assertEqual(by_num[11].depends_on, [10])
        self.assertEqual(by_num[12].depends_on, [10])
        self.assertEqual(by_num[13].depends_on, [11, 12])

    def test_fetch_and_merge_sub_issues_handles_pagination_duplicates_and_body_priority(self) -> None:
        paginated_json = json.dumps([
            [
                {"number": 201, "title": "API title 201", "state": "closed", "html_url": "https://example/201", "labels": [{"name": "enhancement"}]},
                {"number": 202, "title": "API title 202", "state": "open", "html_url": "https://example/202", "labels": []},
                {"number": True, "title": "bool must be ignored", "state": "open"},
            ],
            [
                {"number": 202, "title": "Duplicate 202", "state": "open", "html_url": "https://example/202", "labels": []},
                {"number": 203, "title": "API title 203", "state": "closed", "html_url": "https://example/203", "labels": []},
            ],
        ])
        with (
            mock.patch.object(et, "detect_repo_slug", return_value="octo/demo"),
            mock.patch.object(et, "run_command", return_value=(0, paginated_json, "")),
        ):
            warnings: list[str] = []
            subs = et.fetch_epic_sub_issues(200, None, 30, warnings=warnings)
        self.assertEqual(warnings, [])
        self.assertEqual([s["number"] for s in subs], [201, 202, 203])
        self.assertEqual(subs[0]["state"], "CLOSED")
        self.assertEqual(subs[0]["labels"], ["enhancement"])

        # API error and invalid JSON fall back cleanly with warnings
        with (
            mock.patch.object(et, "detect_repo_slug", return_value="octo/demo"),
            mock.patch.object(et, "run_command", return_value=(1, "", "api error")),
        ):
            err_warnings: list[str] = []
            self.assertEqual(et.fetch_epic_sub_issues(200, None, 30, warnings=err_warnings), [])
            self.assertTrue(err_warnings)

        with (
            mock.patch.object(et, "detect_repo_slug", return_value="octo/demo"),
            mock.patch.object(et, "run_command", return_value=(0, "{bad-json", "")),
        ):
            json_warnings: list[str] = []
            self.assertEqual(et.fetch_epic_sub_issues(200, None, 30, warnings=json_warnings), [])
            self.assertTrue(json_warnings)

        # #201 already in body specs with custom order/deps -> body metadata preserved
        body_specs = [
            et.ChildIssueSpec(number=201, order=1, scope="body scope", depends_on=[], parallel_group=1),
        ]
        merged = et.merge_sub_issues_into_specs(body_specs, subs, epic_number=200)
        self.assertEqual([s.number for s in merged], [201, 202, 203])
        self.assertEqual(merged[0].scope, "body scope")
        self.assertEqual(merged[0].order, 1)
        self.assertTrue(merged[1].explicit_no_depends)
        self.assertTrue(merged[2].explicit_no_depends)
        # Newly appended sub-issues share one parallel group (no bogus serial deps)
        self.assertEqual(merged[1].parallel_group, merged[2].parallel_group)

        # build_state() seeds live_issues from sub_issue_live_map when GraphQL returns partial data
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_path = root / ".agent_logs" / "epic_200_state.json"
            with (
                mock.patch.object(et, "fetch_epic_issue", return_value={"number": 200, "title": "Epic", "body": "", "state": "OPEN", "url": ""}),
                mock.patch.object(et, "detect_repo_slug", return_value="octo/demo"),
                mock.patch.object(et, "fetch_epic_sub_issues", return_value=subs),
                mock.patch.object(et, "fetch_child_issues_live", return_value={201: {"number": 201, "title": "Live 201", "state": "CLOSED", "url": "", "labels": []}}),
                mock.patch.object(et, "fetch_pull_requests", return_value=[]),
                mock.patch.object(et, "fetch_local_branch_names", return_value=[]),
                mock.patch.object(et, "fetch_remote_branch_names", return_value=[]),
                mock.patch.object(et, "fetch_managed_worktrees", return_value=[]),
                mock.patch.object(et, "fetch_unresolved_review_threads", return_value={}),
            ):
                state = et.build_state(200, state_path, None, 30, None, None, "", repo_root=root)
            by_num = {c["number"]: c for c in state["children"]}
            self.assertEqual(state["summary"]["total"], 3)
            self.assertEqual(state["summary"]["merged"], 2)  # #201 (live CLOSED) + #203 (sub_issue_live_map CLOSED)
            self.assertEqual(by_num[201]["title"], "Live 201")
            self.assertEqual(by_num[203]["title"], "API title 203")

    def test_merged_integration_pr_never_suggests_create_integration_branch(self) -> None:
        children = [
            {
                "number": 201,
                "order": 1,
                "parallel_group": 1,
                "title": "Still open child",
                "status": "pending",
                "status_reason": "ready",
                "blocked_reason": "",
                "depends_on": [],
                "unmet_depends": [],
                "pr": None,
                "worktree": None,
            }
        ]
        int_branch = {
            "name": "epic/200-done",
            "default_branch": "main",
            "exists_local": False,
            "exists_remote": False,
            "ahead_of_base": None,
            "behind_base": None,
        }
        int_pr = {
            "number": 250,
            "state": "MERGED",
            "head_branch": "epic/200-done",
            "base_branch": "main",
        }
        nxt = et.compute_next_actions(
            children,
            epic_number=200,
            max_parallel=2,
            integration_branch=int_branch,
            integration_pr=int_pr,
            default_branch="main",
        )
        action_names = [a["action"] for a in nxt["recommended_actions"]]
        self.assertNotIn("create_integration_branch", action_names)
        self.assertNotIn("start_issue", action_names)
        self.assertIn("complete_epic", action_names)


if __name__ == "__main__":
    unittest.main()
