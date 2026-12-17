#!/usr/bin/env python3
"""Unit tests for core/tools/verify_loop.py."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "core" / "tools"))

import verify_loop as vl  # noqa: E402


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )


class TestVerifyLoop(unittest.TestCase):
    """Tests for verify_loop.py core gates, custom plugin gates, timeout kill, --fast/--full, JSON, and locking."""

    def _create_sample_repo(self, root: Path, custom_gates_yaml: str) -> None:
        _git(root, "init", "-b", "main")
        _git(root, "config", "user.name", "CLDD Test")
        _git(root, "config", "user.email", "test@example.com")

        (root / "docs" / "specs" / "canon" / "common").mkdir(parents=True)
        (root / "docs" / "specs" / "canon" / "requirements").mkdir(parents=True)
        (root / "docs" / "specs" / "canon_draft").mkdir(parents=True)
        (root / "docs" / "specs" / "basic_design").mkdir(parents=True)
        (root / "docs" / "specs" / "detailed_design").mkdir(parents=True)
        (root / "src").mkdir(parents=True)

        (root / "docs" / "specs" / "index.md").write_text(
            "# Specs\n- [Canon](canon/index.md)\n", encoding="utf-8"
        )
        (root / "docs" / "specs" / "canon" / "index.md").write_text(
            "# Canon\n- [Req](requirements/app.md)\n", encoding="utf-8"
        )
        (root / "docs" / "specs" / "canon" / "requirements" / "app.md").write_text(
            "# App\n- [CN-APP-001] App works.\n", encoding="utf-8"
        )
        (root / "docs" / "specs" / "basic_design" / "app.md").write_text(
            "# Basic Design\n", encoding="utf-8"
        )
        (root / "docs" / "specs" / "spec_map.json").write_text(
            json.dumps(
                {
                    "$schema_version": "1.0",
                    "ignore_patterns": ["docs/specs/**", "*.md", "*.yml"],
                    "mappings": [
                        {
                            "id": "app",
                            "name": "App",
                            "code_patterns": ["src/**"],
                            "primary_specs": ["docs/specs/basic_design/app.md"],
                            "related_specs": [],
                        }
                    ],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        (root / "cldd.yml").write_text(
            f"""schema_version: 1
project:
  name: "verifier-sample"
  default_branch: "main"
spec:
  language: "en"
git:
  require_issue_number: true
gates:
  core:
    canon_guard:
      enabled: true
      options: []
    spec_sync:
      enabled: true
      options: []
    commit_messages:
      enabled: true
      options: []
  custom:
{custom_gates_yaml}
""",
            encoding="utf-8",
        )
        (root / "src" / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
        _git(root, "add", "-A")
        _git(root, "commit", "-m", "chore: #1 initial setup")
        _git(root, "checkout", "-b", "feat/3-test")

    def test_full_mode_passes_with_core_and_custom_gates_and_writes_json(self) -> None:
        py = sys.executable.replace("\\", "/")
        custom_yaml = f"""    - id: "dummy-ok"
      name: "Dummy OK"
      command: ["{py}", "-c", "print('ok')"]
      timeout_sec: 30
      skip_in_fast: false
      required: true
    - id: "optional-warn"
      name: "Optional Warn"
      command: ["{py}", "-c", "import sys; sys.exit(2)"]
      timeout_sec: 30
      required: false"""

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            self._create_sample_repo(root, custom_yaml)

            # Valid commit updating both src and primary spec
            (root / "src" / "app.py").write_text("VALUE = 2\n", encoding="utf-8")
            (root / "docs" / "specs" / "basic_design" / "app.md").write_text(
                "# Basic Design v2\n", encoding="utf-8"
            )
            _git(root, "add", "-A")
            _git(root, "commit", "-m", "feat: ✨ #3 Update app and spec")

            json_out = Path(tmp) / "report.json"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = vl.main([
                    "--repo-root", str(root),
                    "--full",
                    "--json-out", str(json_out),
                ])
            self.assertEqual(rc, 0)
            self.assertTrue(json_out.is_file())
            report = json.loads(json_out.read_text(encoding="utf-8"))
            self.assertTrue(report["overall_passed"])
            self.assertEqual(report["exit_code"], 0)
            self.assertEqual(report["mode"], "full")

            by_id = {g["id"]: g for g in report["gates"]}
            self.assertEqual(by_id["canon-guard"]["status"], "PASSED")
            self.assertEqual(by_id["spec-sync"]["status"], "PASSED")
            self.assertEqual(by_id["commit-messages"]["status"], "PASSED")
            self.assertEqual(by_id["dummy-ok"]["status"], "PASSED")
            self.assertEqual(by_id["optional-warn"]["status"], "WARN")

    def test_required_custom_gate_failure_returns_exit_1(self) -> None:
        py = sys.executable.replace("\\", "/")
        custom_yaml = f"""    - id: "fail-gate"
      name: "Failing Gate"
      command: ["{py}", "-c", "import sys; print('boom', file=sys.stderr); sys.exit(1)"]
      timeout_sec: 30
      required: true"""

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            self._create_sample_repo(root, custom_yaml)

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = vl.main(["--repo-root", str(root), "--full", "--json"])
            self.assertEqual(rc, 1)
            report = json.loads(buf.getvalue())
            self.assertFalse(report["overall_passed"])
            by_id = {g["id"]: g for g in report["gates"]}
            self.assertEqual(by_id["fail-gate"]["status"], "FAILED")

    def test_fast_mode_skips_skip_in_fast_and_unmatched_when_changed_while_full_runs_all(self) -> None:
        py = sys.executable.replace("\\", "/")
        custom_yaml = f"""    - id: "slow-lint"
      name: "Slow Lint"
      command: ["{py}", "-c", "print('lint')"]
      skip_in_fast: true
      required: true
    - id: "docs-only"
      name: "Docs Only"
      command: ["{py}", "-c", "print('docs')"]
      when_changed: ["other_dir/**"]
      skip_in_fast: false
      required: true"""

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            self._create_sample_repo(root, custom_yaml)

            # In --fast mode, both slow-lint (skip_in_fast) and docs-only (when_changed) are SKIPPED
            buf_fast = io.StringIO()
            with redirect_stdout(buf_fast):
                rc_fast = vl.main(["--repo-root", str(root), "--fast", "--json"])
            self.assertEqual(rc_fast, 0)
            fast_rep = json.loads(buf_fast.getvalue())
            fast_by_id = {g["id"]: g for g in fast_rep["gates"]}
            self.assertEqual(fast_by_id["slow-lint"]["status"], "SKIPPED")
            self.assertEqual(fast_by_id["docs-only"]["status"], "SKIPPED")

            # In --full mode, neither is skipped
            buf_full = io.StringIO()
            with redirect_stdout(buf_full):
                rc_full = vl.main(["--repo-root", str(root), "--full", "--json"])
            self.assertEqual(rc_full, 0)
            full_rep = json.loads(buf_full.getvalue())
            full_by_id = {g["id"]: g for g in full_rep["gates"]}
            self.assertEqual(full_by_id["slow-lint"]["status"], "PASSED")
            self.assertEqual(full_by_id["docs-only"]["status"], "PASSED")

            # --full combined with --only-gate must be rejected (exit 1)
            buf_reject = io.StringIO()
            with redirect_stdout(buf_reject):
                rc_rej = vl.main([
                    "--repo-root", str(root),
                    "--full",
                    "--only-gate", "slow-lint",
                    "--json",
                ])
            self.assertEqual(rc_rej, 1)

    def test_filter_arg_and_only_gate_work_properly(self) -> None:
        py = sys.executable.replace("\\", "/")
        check_script = (
            "import sys; assert '--match' in sys.argv and 'MyTest' in sys.argv, sys.argv"
        )
        custom_yaml = f"""    - id: "unit-test"
      name: "Unit Test"
      command: ["{py}", "-c", "{check_script}"]
      filter_arg: "--match {{filter}}"
      required: true"""

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            self._create_sample_repo(root, custom_yaml)

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = vl.main([
                    "--repo-root", str(root),
                    "--only-gate", "unit-test",
                    "--filter", "MyTest",
                    "--json",
                ])
            self.assertEqual(rc, 0)
            rep = json.loads(buf.getvalue())
            by_id = {g["id"]: g for g in rep["gates"]}
            self.assertEqual(by_id["unit-test"]["status"], "PASSED")
            self.assertEqual(by_id["canon-guard"]["status"], "SKIPPED")

    def test_string_command_working_dir_filter_and_fetch_base(self) -> None:
        py = sys.executable.replace("\\", "/")
        custom_yaml = f"""    - id: "sub-shell"
      name: "Subdir Shell Command"
      command: "{py} check_arg.py"
      working_dir: "subpkg"
      filter_arg: "--tag {{filter}}"
      required: true"""

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            remote = tmp_path / "remote.git"
            _git(tmp_path, "init", "--bare", "-b", "main", str(remote))
            root = tmp_path / "repo"
            root.mkdir()
            self._create_sample_repo(root, custom_yaml)
            subpkg = root / "subpkg"
            subpkg.mkdir()
            (subpkg / "check_arg.py").write_text(
                "import sys\nassert '--tag' in sys.argv and 'smoke' in sys.argv, sys.argv\nprint('ok')\n",
                encoding="utf-8",
            )
            _git(root, "add", "-A")
            _git(root, "commit", "-m", "feat: #3 Add subpkg script")
            _git(root, "remote", "add", "origin", str(remote))
            _git(root, "push", "-u", "origin", "main")

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = vl.main([
                    "--repo-root", str(root),
                    "--base", "main",
                    "--fetch-base",
                    "--prefer-origin-base",
                    "--only-gate", "sub-shell",
                    "--filter", "smoke",
                    "--json",
                ])
            self.assertEqual(rc, 0)
            rep = json.loads(buf.getvalue())
            self.assertTrue(rep["overall_passed"])
            self.assertEqual(rep["resolved_base_ref"], "origin/main")
            by_id = {g["id"]: g for g in rep["gates"]}
            self.assertEqual(by_id["sub-shell"]["status"], "PASSED")

    def test_timeout_kills_process_tree(self) -> None:
        py = sys.executable.replace("\\", "/")
        # Spawn a child process that also sleeps, and verify timeout kills the whole tree promptly
        sleep_code = (
            "import subprocess, sys, time; "
            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
            "time.sleep(60)"
        )
        custom_yaml = f"""    - id: "hang-gate"
      name: "Hanging Gate"
      command: ["{py}", "-c", "{sleep_code}"]
      timeout_sec: 1
      required: true"""

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            self._create_sample_repo(root, custom_yaml)

            t0 = time.monotonic()
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = vl.main([
                    "--repo-root", str(root),
                    "--only-gate", "hang-gate",
                    "--no-lock",
                    "--json",
                ])
            elapsed = time.monotonic() - t0
            self.assertEqual(rc, 1)
            self.assertLess(elapsed, 15.0)
            rep = json.loads(buf.getvalue())
            by_id = {g["id"]: g for g in rep["gates"]}
            self.assertEqual(by_id["hang-gate"]["status"], "FAILED")
            self.assertTrue(by_id["hang-gate"]["timed_out"])

    def test_cross_platform_file_lock_contention_and_release(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "verify.lock"
            lock1 = vl.CrossPlatformFileLock(lock_path, timeout_sec=2.0)
            lock2 = vl.CrossPlatformFileLock(lock_path, timeout_sec=0.25, poll_interval=0.05)

            lock1.acquire()
            try:
                with self.assertRaises(vl.LockTimeoutError):
                    lock2.acquire()
            finally:
                lock1.release()

            # Once released, lock2 must acquire cleanly
            wait_sec = lock2.acquire()
            try:
                self.assertGreaterEqual(wait_sec, 0.0)
            finally:
                lock2.release()

            # Contention wait succeeds when holder releases in background thread
            lock1.acquire()

            def _release_later() -> None:
                time.sleep(0.15)
                lock1.release()

            t = threading.Thread(target=_release_later)
            t.start()
            lock3 = vl.CrossPlatformFileLock(lock_path, timeout_sec=3.0, poll_interval=0.03)
            wait3 = lock3.acquire()
            lock3.release()
            t.join(timeout=5.0)
            self.assertGreaterEqual(wait3, 0.05)

    def test_no_project_specific_hardcodes_or_excluded_tools_in_core_tools(self) -> None:
        tools_dir = REPO_ROOT / "core" / "tools"
        excluded_files = {
            "check_equivalence.py",
            "check_ddd_architecture.py",
            "check_usecase_app_mapping.py",
            "check_license_sync.py",
            "check_test_traits.py",
            "system_test_env.ps1",
            "verify_loop.ps1",
            "worktree_manager.ps1",
            "sync_branch.ps1",
        }
        forbidden_tokens = (
            "Audio" + " Effector",
            "Audio" + "Effector",
            "verify_loop" + ".ps1",
            "worktree_manager" + ".ps1",
            "sync_branch" + ".ps1",
            "." + "csproj",
            "WpfSta" + "TestHelper",
        )
        for path in tools_dir.rglob("*"):
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            self.assertNotIn(path.name, excluded_files, f"Excluded tool found: {path}")
            if path.suffix == ".py":
                content = path.read_text(encoding="utf-8")
                for token in forbidden_tokens:
                    self.assertNotIn(
                        token,
                        content,
                        f"Forbidden token {token!r} found in {path.name}",
                    )


if __name__ == "__main__":
    unittest.main()
