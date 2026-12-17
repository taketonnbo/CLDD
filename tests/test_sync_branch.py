#!/usr/bin/env python3
"""Unit tests for core/tools/sync_branch.py."""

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

import sync_branch as sb  # noqa: E402


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )


class TestSyncBranch(unittest.TestCase):
    """Tests for UP_TO_DATE, DRY_RUN, MERGED, CONFLICT (exit 2), --abort, and DIRTY_WORKTREE."""

    def _setup_remote_and_clone(self, tmp: Path) -> tuple[Path, Path]:
        remote = tmp / "remote.git"
        _git(tmp, "init", "--bare", "-b", "main", str(remote))

        seed = tmp / "seed"
        seed.mkdir()
        _git(seed, "init", "-b", "main")
        _git(seed, "config", "user.name", "CLDD Test")
        _git(seed, "config", "user.email", "test@example.com")
        (seed / "cldd.yml").write_text(
            "schema_version: 1\nproject:\n  default_branch: main\n", encoding="utf-8"
        )
        (seed / "shared.txt").write_text("line1\n", encoding="utf-8")
        _git(seed, "add", "-A")
        _git(seed, "commit", "-m", "chore: initial")
        _git(seed, "remote", "add", "origin", str(remote))
        _git(seed, "push", "-u", "origin", "main")

        work = tmp / "work"
        _git(tmp, "clone", str(remote), str(work))
        _git(work, "config", "user.name", "CLDD Test")
        _git(work, "config", "user.email", "test@example.com")
        _git(work, "checkout", "-b", "feat/3-sync")
        return seed, work

    def test_up_to_date_and_dirty_worktree_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, work = self._setup_remote_and_clone(Path(tmp))

            # Clean and up-to-date (uses cldd.yml default_branch = main)
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = sb.main(["--work-dir", str(work), "--json"])
            self.assertEqual(rc, 0)
            data = json.loads(buf.getvalue())
            self.assertEqual(data["status"], "UP_TO_DATE")
            self.assertEqual(data["base_ref"], "origin/main")

            # Dirty worktree must exit 1 with DIRTY_WORKTREE
            (work / "dirty.txt").write_text("uncommitted\n", encoding="utf-8")
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = sb.main(["--work-dir", str(work), "--json"])
            self.assertEqual(rc2, 1)
            self.assertEqual(json.loads(buf2.getvalue())["status"], "DIRTY_WORKTREE")

    def test_dry_run_and_clean_merge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            seed, work = self._setup_remote_and_clone(Path(tmp))

            # Advance remote main with non-conflicting file
            (seed / "remote_only.txt").write_text("from remote\n", encoding="utf-8")
            _git(seed, "add", "remote_only.txt")
            _git(seed, "commit", "-m", "feat: #1 remote commit")
            _git(seed, "push", "origin", "main")

            # Local feature commit
            (work / "local_only.txt").write_text("from local\n", encoding="utf-8")
            _git(work, "add", "local_only.txt")
            _git(work, "commit", "-m", "feat: #3 local commit")

            # --dry-run reports behind=1, ahead=1, overlap=[]
            buf_dry = io.StringIO()
            with redirect_stdout(buf_dry):
                rc_dry = sb.main(["--work-dir", str(work), "--dry-run", "--json"])
            self.assertEqual(rc_dry, 0)
            dry_data = json.loads(buf_dry.getvalue())
            self.assertEqual(dry_data["status"], "DRY_RUN")
            self.assertEqual(dry_data["behind_count"], 1)
            self.assertEqual(dry_data["ahead_count"], 1)
            self.assertEqual(dry_data["overlap_files"], [])

            # Perform non-destructive merge
            buf_merge = io.StringIO()
            with redirect_stdout(buf_merge):
                rc_merge = sb.main(["--work-dir", str(work), "--json"])
            self.assertEqual(rc_merge, 0)
            merge_data = json.loads(buf_merge.getvalue())
            self.assertEqual(merge_data["status"], "MERGED")
            self.assertTrue(merge_data["merge_commit"])
            self.assertTrue((work / "remote_only.txt").is_file())

    def test_conflict_exits_2_and_abort_rolls_back(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            seed, work = self._setup_remote_and_clone(Path(tmp))

            # Conflicting edit on shared.txt on remote main
            (seed / "shared.txt").write_text("remote version\n", encoding="utf-8")
            _git(seed, "add", "shared.txt")
            _git(seed, "commit", "-m", "feat: #1 remote edit")
            _git(seed, "push", "origin", "main")

            # Conflicting edit on shared.txt on local feature branch
            (work / "shared.txt").write_text("local version\n", encoding="utf-8")
            _git(work, "add", "shared.txt")
            _git(work, "commit", "-m", "feat: #3 local edit")

            # Merge must exit 2 with CONFLICT and conflict_files=["shared.txt"]
            json_out = Path(tmp) / "sync_result.json"
            buf_cf = io.StringIO()
            with redirect_stdout(buf_cf):
                rc_cf = sb.main([
                    "--work-dir", str(work),
                    "--json",
                    "--json-out", str(json_out),
                ])
            self.assertEqual(rc_cf, 2)
            cf_data = json.loads(buf_cf.getvalue())
            self.assertEqual(cf_data["status"], "CONFLICT")
            self.assertEqual(cf_data["conflict_files"], ["shared.txt"])
            self.assertTrue(json_out.is_file())

            # --abort rolls back merge cleanly and returns ABORTED (exit 0)
            buf_ab = io.StringIO()
            with redirect_stdout(buf_ab):
                rc_ab = sb.main(["--work-dir", str(work), "--abort", "--json"])
            self.assertEqual(rc_ab, 0)
            ab_data = json.loads(buf_ab.getvalue())
            self.assertEqual(ab_data["status"], "ABORTED")
            self.assertEqual((work / "shared.txt").read_text(encoding="utf-8"), "local version\n")

    def test_abort_succeeds_even_when_cldd_yml_itself_has_merge_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            seed, work = self._setup_remote_and_clone(Path(tmp))

            # Conflicting edit on cldd.yml on remote main
            (seed / "cldd.yml").write_text(
                "schema_version: 1\nproject:\n  name: remote-app\n  default_branch: main\n",
                encoding="utf-8",
            )
            _git(seed, "add", "cldd.yml")
            _git(seed, "commit", "-m", "chore: #1 update cldd.yml on remote")
            _git(seed, "push", "origin", "main")

            # Conflicting edit on cldd.yml on local branch
            local_yml = "schema_version: 1\nproject:\n  name: local-app\n  default_branch: main\n"
            (work / "cldd.yml").write_text(local_yml, encoding="utf-8")
            _git(work, "add", "cldd.yml")
            _git(work, "commit", "-m", "chore: #3 update cldd.yml on local")

            # Trigger conflict in cldd.yml (exit 2)
            buf_cf = io.StringIO()
            with redirect_stdout(buf_cf):
                rc_cf = sb.main(["--work-dir", str(work), "--json"])
            self.assertEqual(rc_cf, 2)
            cf_data = json.loads(buf_cf.getvalue())
            self.assertEqual(cf_data["status"], "CONFLICT")
            self.assertIn("cldd.yml", cf_data["conflict_files"])
            self.assertIn("<<<<<<<", (work / "cldd.yml").read_text(encoding="utf-8"))

            # --abort without --base MUST still succeed even though cldd.yml is conflicted YAML
            buf_ab = io.StringIO()
            with redirect_stdout(buf_ab):
                rc_ab = sb.main(["--work-dir", str(work), "--abort", "--json"])
            self.assertEqual(rc_ab, 0)
            ab_data = json.loads(buf_ab.getvalue())
            self.assertEqual(ab_data["status"], "ABORTED")
            self.assertEqual((work / "cldd.yml").read_text(encoding="utf-8"), local_yml)


if __name__ == "__main__":
    unittest.main()
