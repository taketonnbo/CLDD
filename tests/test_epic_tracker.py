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


if __name__ == "__main__":
    unittest.main()
