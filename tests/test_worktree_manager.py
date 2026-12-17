#!/usr/bin/env python3
"""Unit tests for core/tools/worktree_manager.py."""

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

import worktree_manager as wm  # noqa: E402


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )


class TestWorktreeManager(unittest.TestCase):
    """Tests for create, list, remove, prune, max_parallel, branch rules, and parent conflict guard."""

    def _create_repo_with_origin(self, tmp: Path, max_parallel: int = 2) -> Path:
        remote = tmp / "remote.git"
        _git(tmp, "init", "--bare", str(remote))
        repo = tmp / "repo"
        repo.mkdir()
        _git(repo, "init", "-b", "main")
        _git(repo, "config", "user.name", "CLDD Test")
        _git(repo, "config", "user.email", "test@example.com")
        (repo / "cldd.yml").write_text(
            f"""schema_version: 1
project:
  name: "wt-test"
  default_branch: "main"
git:
  branch_types: ["feat", "fix", "docs"]
  worktree_dir: ".agent_worktrees"
loop:
  max_parallel: {max_parallel}
""",
            encoding="utf-8",
        )
        (repo / "README.md").write_text("# Test\n", encoding="utf-8")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "chore: initial commit")
        _git(repo, "remote", "add", "origin", str(remote))
        _git(repo, "push", "-u", "origin", "main")
        return repo

    def test_create_list_remove_prune_and_max_parallel(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._create_repo_with_origin(Path(tmp), max_parallel=1)

            # Create issue-10
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = wm.main([
                    "create",
                    "--issue", "10",
                    "--branch", "feat/10-add-feature",
                    "--repo-root", str(repo),
                    "--json",
                ])
            self.assertEqual(rc, 0)
            created = json.loads(buf.getvalue())
            self.assertEqual(created["status"], "CREATED")
            self.assertEqual(created["active_count"], 1)
            self.assertEqual(created["available_slots"], 0)
            self.assertTrue(Path(created["worktree_path"]).is_dir())

            # List worktrees
            buf_list = io.StringIO()
            with redirect_stdout(buf_list):
                rc_list = wm.main(["list", "--repo-root", str(repo), "--json"])
            self.assertEqual(rc_list, 0)
            listed = json.loads(buf_list.getvalue())
            self.assertEqual(listed["active_count"], 1)
            self.assertEqual(listed["worktrees"][0]["issue_number"], 10)

            # Exceeding max_parallel=1 must fail
            buf_limit = io.StringIO()
            with redirect_stdout(buf_limit):
                rc_limit = wm.main([
                    "create",
                    "--issue", "11",
                    "--branch", "fix/11-bug",
                    "--repo-root", str(repo),
                    "--json",
                ])
            self.assertEqual(rc_limit, 1)
            self.assertEqual(json.loads(buf_limit.getvalue())["status"], "ERROR")

            # Create an orphan dir under .agent_worktrees and prune it
            orphan = repo / ".agent_worktrees" / "orphan-dir"
            orphan.mkdir(parents=True)
            (orphan / "dummy.txt").write_text("stale\n", encoding="utf-8")

            buf_prune = io.StringIO()
            with redirect_stdout(buf_prune):
                rc_prune = wm.main(["prune", "--repo-root", str(repo), "--json"])
            self.assertEqual(rc_prune, 0)
            pruned = json.loads(buf_prune.getvalue())
            self.assertEqual(pruned["status"], "PRUNED")
            self.assertEqual(len(pruned["removed_orphans"]), 1)
            self.assertFalse(orphan.exists())

            # Remove issue-10
            buf_rm = io.StringIO()
            with redirect_stdout(buf_rm):
                rc_rm = wm.main([
                    "remove",
                    "--issue", "10",
                    "--repo-root", str(repo),
                    "--json",
                ])
            self.assertEqual(rc_rm, 0)
            removed = json.loads(buf_rm.getvalue())
            self.assertEqual(removed["status"], "REMOVED")
            self.assertEqual(removed["active_count"], 0)

    def test_branch_naming_validation_uses_cldd_yml_branch_types(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._create_repo_with_origin(Path(tmp), max_parallel=2)

            # 'chore' is NOT in cldd.yml's branch_types ["feat", "fix", "docs"]
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = wm.main([
                    "create",
                    "--issue", "12",
                    "--branch", "chore/12-not-allowed",
                    "--repo-root", str(repo),
                    "--json",
                ])
            self.assertEqual(rc, 1)
            data = json.loads(buf.getvalue())
            self.assertEqual(data["status"], "ERROR")
            self.assertIn("feat, fix, docs", data["error"])

    def test_parent_repo_conflict_guard_blocks_create_on_merge_head(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._create_repo_with_origin(Path(tmp), max_parallel=2)

            # Simulate an in-progress merge in parent repo (.git/MERGE_HEAD)
            merge_head = repo / ".git" / "MERGE_HEAD"
            merge_head.write_text("0" * 40 + "\n", encoding="utf-8")

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = wm.main([
                    "create",
                    "--issue", "15",
                    "--branch", "feat/15-blocked",
                    "--repo-root", str(repo),
                    "--json",
                ])
            self.assertEqual(rc, 1)
            data = json.loads(buf.getvalue())
            self.assertEqual(data["status"], "PARENT_REPO_CONFLICT")
            self.assertIn("MERGE_HEAD", data["conflict_markers"])

            # Removing MERGE_HEAD unblocks creation
            merge_head.unlink()
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = wm.main([
                    "create",
                    "--epic", "1",
                    "--branch", "epic/1-foundation",
                    "--repo-root", str(repo),
                    "--json",
                ])
            self.assertEqual(rc2, 0)
            self.assertEqual(json.loads(buf2.getvalue())["status"], "CREATED")

    def test_rejects_unsafe_worktree_dir_boundaries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._create_repo_with_origin(Path(tmp), max_parallel=2)
            for unsafe_dir in (".", "..", "../outside_dir", ".git", ".git/worktrees"):
                (repo / "cldd.yml").write_text(
                    f"""schema_version: 1
project:
  name: "wt-test"
  default_branch: "main"
git:
  worktree_dir: "{unsafe_dir}"
""",
                    encoding="utf-8",
                )
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = wm.main(["prune", "--repo-root", str(repo), "--json"])
                self.assertEqual(rc, 1, f"Expected error for unsafe worktree_dir={unsafe_dir!r}")
                data = json.loads(buf.getvalue())
                self.assertEqual(data["status"], "ERROR")

    def test_prune_skips_symlinks_and_safe_child_guard_rejects_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo = self._create_repo_with_origin(tmp_path, max_parallel=2)
            external_dir = tmp_path / "external_keep"
            external_dir.mkdir()
            (external_dir / "precious.txt").write_text("do not delete\n", encoding="utf-8")

            wt_root = repo / ".agent_worktrees"
            wt_root.mkdir(parents=True, exist_ok=True)
            link_path = wt_root / "symlink_orphan"
            symlink_created = False
            try:
                link_path.symlink_to(external_dir, target_is_directory=True)
                symlink_created = True
            except OSError:
                # On unprivileged Windows environments where symlink creation is restricted,
                # verify _is_safe_worktree_child via mock below.
                pass

            if symlink_created:
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = wm.main(["prune", "--repo-root", str(repo), "--json"])
                self.assertEqual(rc, 0)
                data = json.loads(buf.getvalue())
                self.assertEqual(data["removed_orphans"], [])
                self.assertTrue((external_dir / "precious.txt").is_file())
                self.assertFalse(wm._is_safe_worktree_child(link_path, wt_root.resolve()))
            else:
                from unittest import mock

                fake_link = mock.MagicMock(spec=Path)
                fake_link.is_symlink.return_value = True
                self.assertFalse(wm._is_safe_worktree_child(fake_link, wt_root.resolve()))


if __name__ == "__main__":
    unittest.main()
