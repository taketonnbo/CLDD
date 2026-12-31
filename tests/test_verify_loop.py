#!/usr/bin/env python3
"""Unit tests for core/tools/verify_loop.py."""

from __future__ import annotations

import ctypes
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

if os.name == "nt":
    from ctypes import wintypes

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


def _wait_for_pid_file(path: Path, timeout_sec: float = 10.0) -> int | None:
    """Poll until a valid positive integer PID can be read from `path`."""
    deadline = time.monotonic() + max(0.0, timeout_sec)
    while True:
        if path.is_file():
            try:
                raw = path.read_text(encoding="utf-8").strip()
                if raw:
                    pid = int(raw)
                    if pid > 0:
                        return pid
            except (OSError, ValueError):
                pass
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.025)


def _is_pid_alive(pid: int) -> bool:
    """Cross-platform check for whether a process with `pid` is still running."""
    if pid <= 0:
        return False

    if os.name == "nt":
        process_query_limited_information = 0x1000
        synchronize = 0x00100000
        wait_timeout = 0x00000102
        still_active = 259
        error_access_denied = 5

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        handle = kernel32.OpenProcess(process_query_limited_information | synchronize, False, pid)
        if not handle:
            # Retry without SYNCHRONIZE in case caller only has query rights.
            handle = kernel32.OpenProcess(process_query_limited_information, False, pid)
            if not handle:
                return ctypes.get_last_error() == error_access_denied
            try:
                exit_code = wintypes.DWORD()
                if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    return False
                return exit_code.value == still_active
            finally:
                kernel32.CloseHandle(handle)
        try:
            # WaitForSingleObject avoids false positives when an exited process returned 259.
            return kernel32.WaitForSingleObject(handle, 0) == wait_timeout
        finally:
            kernel32.CloseHandle(handle)

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True

    # On Linux, treat zombie processes ('Z') as exited.
    stat_path = Path(f"/proc/{pid}/stat")
    if stat_path.is_file():
        try:
            stat_text = stat_path.read_text(encoding="utf-8", errors="ignore")
            rparen = stat_text.rfind(")")
            if rparen != -1:
                fields = stat_text[rparen + 2 :].split()
                if fields and fields[0] == "Z":
                    return False
        except OSError:
            pass
    return True


def _wait_for_pid_exit(pid: int, timeout_sec: float = 3.0) -> bool:
    """Wait briefly for OS process table cleanup and return True once `pid` exits."""
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        if not _is_pid_alive(pid):
            return True
        time.sleep(0.05)
    return not _is_pid_alive(pid)


def _terminate_pid_best_effort(pid: int) -> None:
    """Forcefully clean up a lingering test process if assertions fail."""
    if not _is_pid_alive(pid):
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
                timeout=15,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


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
        custom_section = f"  custom:\n{custom_gates_yaml}" if custom_gates_yaml.strip() else "  custom: []"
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
{custom_section}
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

            ev = report["canon_guard_evidence"]
            self.assertTrue(ev["executed"])
            self.assertTrue(ev["strict_mode"])
            self.assertFalse(ev["allow_canon_edit"])
            self.assertTrue(ev["diff_executed"])
            self.assertTrue(ev["validate_executed"])
            self.assertEqual(ev["changed_canon_count"], 0)
            self.assertFalse(ev["unauthorized_canon_edit"])
            self.assertTrue(ev["passed"])

    def test_custom_gate_env_isolated_to_gate_subprocess(self) -> None:
        py = sys.executable.replace("\\", "/")
        check_with_env = (
            "import os, sys; "
            "assert os.environ.get('CLDD_TEST_GATE_VAR') == 'gate-one', repr(os.environ.get('CLDD_TEST_GATE_VAR')); "
            "assert os.environ.get('CLDD_TEST_EMPTY_VAR') == '', repr(os.environ.get('CLDD_TEST_EMPTY_VAR')); "
            "assert os.environ.get('CLDD_TEST_OVERRIDE_VAR') == 'child-val', repr(os.environ.get('CLDD_TEST_OVERRIDE_VAR')); "
            "print('env-ok')"
        )
        check_without_env = (
            "import os, sys; "
            "assert 'CLDD_TEST_GATE_VAR' not in os.environ, 'leaked env'; "
            "assert 'CLDD_TEST_EMPTY_VAR' not in os.environ, 'leaked empty env'; "
            "assert os.environ.get('CLDD_TEST_OVERRIDE_VAR') == 'parent-val', repr(os.environ.get('CLDD_TEST_OVERRIDE_VAR')); "
            "print('clean-ok')"
        )
        custom_yaml = f"""    - id: "gate-with-env"
      name: "Gate With Env"
      command: ["{py}", "-c", "{check_with_env}"]
      env:
        CLDD_TEST_GATE_VAR: "gate-one"
        CLDD_TEST_EMPTY_VAR: ""
        CLDD_TEST_OVERRIDE_VAR: "child-val"
      required: true
    - id: "gate-without-env"
      name: "Gate Without Env"
      command: ["{py}", "-c", "{check_without_env}"]
      required: true"""

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            self._create_sample_repo(root, custom_yaml)

            with mock.patch.dict(os.environ, {"CLDD_TEST_OVERRIDE_VAR": "parent-val"}, clear=False):
                os.environ.pop("CLDD_TEST_GATE_VAR", None)
                os.environ.pop("CLDD_TEST_EMPTY_VAR", None)
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = vl.main(["--repo-root", str(root), "--full", "--no-lock", "--json"])
                self.assertEqual(os.environ.get("CLDD_TEST_OVERRIDE_VAR"), "parent-val")
                self.assertNotIn("CLDD_TEST_GATE_VAR", os.environ)
                self.assertNotIn("CLDD_TEST_EMPTY_VAR", os.environ)
            self.assertEqual(rc, 0)
            rep = json.loads(buf.getvalue())
            self.assertTrue(rep["overall_passed"])
            by_id = {g["id"]: g for g in rep["gates"]}
            self.assertEqual(by_id["gate-with-env"]["status"], "PASSED")
            self.assertEqual(by_id["gate-without-env"]["status"], "PASSED")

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

            # --full combined with --filter must also be rejected (exit 1)
            buf_reject_filter = io.StringIO()
            with redirect_stdout(buf_reject_filter):
                rc_rej_f = vl.main([
                    "--repo-root", str(root),
                    "--full",
                    "--filter", "OnlyFastTest",
                    "--json",
                ])
            self.assertEqual(rc_rej_f, 1)
            self.assertIn("--filter", json.loads(buf_reject_filter.getvalue())["error_message"])

            # Empty --only-gate tokens must be rejected (exit 1), not all SKIPPED
            for empty_val in (",", " ", " , "):
                buf_empty = io.StringIO()
                with redirect_stdout(buf_empty):
                    rc_empty = vl.main([
                        "--repo-root", str(root),
                        "--only-gate", empty_val,
                        "--json",
                    ])
                self.assertEqual(rc_empty, 1)
                self.assertFalse(json.loads(buf_empty.getvalue())["overall_passed"])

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

    def test_apply_filter_arg_prevents_injection_and_windows_quote_leak(self) -> None:
        # List command: quoted placeholder must not leave literal quotes on Windows or POSIX
        cmd_list = vl.apply_filter_arg(["pytest"], '-k "{filter}"', "MyTest")
        self.assertEqual(cmd_list, ["pytest", "-k", "MyTest"])

        # List command safely passes metacharacters as single argv token
        cmd_list_meta = vl.apply_filter_arg(["pytest"], "-k {filter}", 'foo" && whoami')
        self.assertEqual(cmd_list_meta, ["pytest", "-k", 'foo" && whoami'])

        # POSIX shell string: replaces outer quotes around {filter} and safely shlex-quotes
        cmd_posix = vl.apply_filter_arg(
            "pytest", '-k "{filter}"', 'foo" && whoami', platform_name="posix"
        )
        self.assertEqual(cmd_posix, "pytest -k 'foo\" && whoami'")
        cmd_posix_sq = vl.apply_filter_arg(
            "pytest", "-k '{filter}'", "a'b $(id)", platform_name="posix"
        )
        self.assertEqual(cmd_posix_sq, "pytest -k 'a'\"'\"'b $(id)'")

        # Windows shell string: wraps metacharacters like | and & safely inside double quotes
        cmd_win = vl.apply_filter_arg(
            "dotnet test", '--filter "{filter}"', "TestA|TestB&TestC", platform_name="nt"
        )
        self.assertEqual(cmd_win, 'dotnet test --filter "TestA|TestB&TestC"')

        # Windows shell string: rejects dangerous cmd.exe chars (", %, !, newline, trailing \)
        for dangerous in ('foo" && calc', "%COMSPEC%", "!VAR!", "a\nb", "trailing\\"):
            with self.assertRaises(ValueError):
                vl.apply_filter_arg(
                    "pytest", "-k {filter}", dangerous, platform_name="nt"
                )

        # Control characters rejected for list commands too
        with self.assertRaises(ValueError):
            vl.apply_filter_arg(["pytest"], "-k {filter}", "a\nb")

    def test_match_glob_respects_slash_boundaries_and_multiple_double_stars(self) -> None:
        # Single * must not cross '/'
        self.assertTrue(vl.match_glob("src/a.py", "src/*.py"))
        self.assertFalse(vl.match_glob("src/sub/deep/a.py", "src/*.py"))

        # src/**/test_*.py must NOT match src/test_helpers/utils.py
        self.assertTrue(vl.match_glob("src/test_a.py", "src/**/test_*.py"))
        self.assertTrue(vl.match_glob("src/sub/deep/test_a.py", "src/**/test_*.py"))
        self.assertFalse(vl.match_glob("src/test_helpers/utils.py", "src/**/test_*.py"))

        # Multiple ** segments
        self.assertTrue(vl.match_glob("src/tests/a.py", "src/**/tests/**/*.py"))
        self.assertTrue(vl.match_glob("src/pkg/tests/unit/sub/a.py", "src/**/tests/**/*.py"))
        self.assertFalse(vl.match_glob("src/pkg/tests/unit/a.txt", "src/**/tests/**/*.py"))

    def test_posix_terminate_process_tree_sends_sigkill_to_surviving_grandchildren(self) -> None:
        # Simulate POSIX where leader exits immediately on SIGTERM (proc.wait returns)
        # while a grandchild keeps the process group alive (killpg(pgid, 0) succeeds).
        fake_proc = mock.MagicMock()
        fake_proc.pid = 42424
        fake_proc.wait.return_value = 0

        calls: list[tuple[int, int]] = []

        def fake_killpg(pgid: int, sig: int) -> None:
            calls.append((pgid, sig))

        monotonic_vals = iter([0.0, 0.5, 2.5])
        with (
            mock.patch.object(vl.os, "name", "posix"),
            mock.patch.object(vl.os, "getpgid", return_value=42424, create=True),
            mock.patch.object(vl.os, "killpg", side_effect=fake_killpg, create=True),
            mock.patch.object(vl.signal, "SIGKILL", 9, create=True),
            mock.patch.object(vl.time, "monotonic", side_effect=lambda: next(monotonic_vals, 3.0)),
            mock.patch.object(vl.time, "sleep"),
        ):
            vl.terminate_process_tree(fake_proc)

        sent_sigs = [sig for _, sig in calls]
        self.assertIn(vl.signal.SIGTERM, sent_sigs)
        self.assertIn(0, sent_sigs)
        self.assertIn(9, sent_sigs)

    def test_spec_sync_outside_spec_links_propagated_to_verifier_error_count_and_details(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo_outside"
            root.mkdir()
            self._create_sample_repo(root, "")
            (root / "README.md").write_text("# Root Readme\n", encoding="utf-8")
            # Add toc.yml so outside-spec link check is automatically enabled
            (root / "docs" / "specs" / "toc.yml").write_text(
                "- name: Home\n  href: index.md\n", encoding="utf-8"
            )
            # Link from inside docs/specs/ to README.md outside docs/specs/
            (root / "docs" / "specs" / "basic_design" / "app.md").write_text(
                "# Basic Design\n- [Root](../../../README.md)\n", encoding="utf-8"
            )

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = vl.main([
                    "--repo-root", str(root),
                    "--full",
                    "--no-lock",
                    "--json",
                ])
            self.assertEqual(rc, 1)
            rep = json.loads(buf.getvalue())
            by_id = {g["id"]: g for g in rep["gates"]}
            spec_gate = by_id["spec-sync"]
            self.assertEqual(spec_gate["status"], "FAILED")
            self.assertGreaterEqual(spec_gate["error_count"], 1)
            self.assertTrue(any("仕様書外リンク" in d for d in spec_gate["details"]))
            self.assertIn("仕様書外リンク: 1", spec_gate["summary"])

    def test_timeout_kills_process_tree(self) -> None:
        py = sys.executable.replace("\\", "/")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            pid_file = tmp_path / "grandchild.pid"
            tmp_pid_file = tmp_path / "grandchild.pid.tmp"
            gate_script = tmp_path / "hang_gate.py"
            gate_script.write_text(
                "import os, subprocess, sys, time\n"
                "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                f"tmp_pid = {str(tmp_pid_file)!r}\n"
                f"pid_path = {str(pid_file)!r}\n"
                "with open(tmp_pid, 'w', encoding='utf-8') as f:\n"
                "    f.write(str(child.pid))\n"
                "    f.flush()\n"
                "    os.fsync(f.fileno())\n"
                "os.replace(tmp_pid, pid_path)\n"
                "time.sleep(60)\n",
                encoding="utf-8",
            )
            script_arg = str(gate_script).replace("\\", "/")
            custom_yaml = f"""    - id: "hang-gate"
      name: "Hanging Gate"
      command: ["{py}", "{script_arg}"]
      timeout_sec: 4
      required: true"""

            root = tmp_path / "repo"
            root.mkdir()
            self._create_sample_repo(root, custom_yaml)

            grandchild_pid: int | None = None
            grandchild_exited = False
            try:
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

                grandchild_pid = _wait_for_pid_file(pid_file, timeout_sec=2.0)
                self.assertIsNotNone(
                    grandchild_pid,
                    "Grandchild PID was not atomically written before timeout kill.",
                )
                assert grandchild_pid is not None
                grandchild_exited = _wait_for_pid_exit(grandchild_pid, timeout_sec=3.0)
                self.assertTrue(
                    grandchild_exited,
                    f"Grandchild process (PID={grandchild_pid}) survived timeout termination.",
                )
            finally:
                if grandchild_pid is None:
                    grandchild_pid = _wait_for_pid_file(pid_file, timeout_sec=0.1)
                if grandchild_pid is not None and not grandchild_exited:
                    _terminate_pid_best_effort(grandchild_pid)

    def test_full_mode_blocks_direct_canon_edits_in_working_tree_and_commits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo_canon_block"
            root.mkdir()
            self._create_sample_repo(root, "")

            # 1. Working-tree edit under canon_dir must be blocked even if human approval env var is set
            canon_file = root / "docs" / "specs" / "canon" / "requirements" / "app.md"
            canon_file.write_text("# App\n- [CN-APP-001] Modified directly.\n", encoding="utf-8")

            with mock.patch.dict(os.environ, {vl.HUMAN_CANON_APPROVAL_ENV: "1"}):
                buf1 = io.StringIO()
                with redirect_stdout(buf1):
                    rc1 = vl.main(["--repo-root", str(root), "--full", "--no-lock", "--json"])
            self.assertEqual(rc1, 1)
            rep1 = json.loads(buf1.getvalue())
            self.assertFalse(rep1["overall_passed"])
            by_id1 = {g["id"]: g for g in rep1["gates"]}
            self.assertEqual(by_id1["canon-guard"]["status"], "FAILED")
            ev1 = rep1["canon_guard_evidence"]
            self.assertTrue(ev1["executed"])
            self.assertTrue(ev1["strict_mode"])
            self.assertFalse(ev1["allow_canon_edit"])
            self.assertTrue(ev1["unauthorized_canon_edit"])
            self.assertEqual(ev1["changed_canon_count"], 1)
            self.assertFalse(ev1["passed"])

            # 2. Committed edit under canon_dir must also be blocked
            _git(root, "add", "docs/specs/canon/requirements/app.md")
            _git(root, "commit", "-m", "docs: #13 unauthorized canon edit")
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = vl.main(["--repo-root", str(root), "--full", "--no-lock", "--json"])
            self.assertEqual(rc2, 1)
            rep2 = json.loads(buf2.getvalue())
            self.assertFalse(rep2["overall_passed"])
            self.assertTrue(rep2["canon_guard_evidence"]["unauthorized_canon_edit"])
            self.assertEqual(rep2["canon_guard_evidence"]["changed_canon_count"], 1)

    def test_full_mode_allows_canon_draft_rfc_and_blocks_bypass_options_in_cldd_yml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo_canon_rfc"
            root.mkdir()
            self._create_sample_repo(root, "")

            # 1. RFC file under canon_draft_dir passes verify_loop --full with strict evidence
            rfc_file = root / "docs" / "specs" / "canon_draft" / "RFC_app.md"
            rfc_file.write_text("# RFC App\n- Proposed change.\n", encoding="utf-8")
            _git(root, "add", "docs/specs/canon_draft/RFC_app.md")
            _git(root, "commit", "-m", "docs: #13 add canon draft RFC")

            buf_ok = io.StringIO()
            with redirect_stdout(buf_ok):
                rc_ok = vl.main(["--repo-root", str(root), "--full", "--no-lock", "--json"])
            self.assertEqual(rc_ok, 0)
            rep_ok = json.loads(buf_ok.getvalue())
            self.assertTrue(rep_ok["overall_passed"])
            self.assertTrue(rep_ok["canon_guard_evidence"]["passed"])
            self.assertTrue(rep_ok["canon_guard_evidence"]["strict_mode"])

            # 2. Allowlisted option ["--validate"] passes with strict evidence
            (root / "cldd.yml").write_text(
                """schema_version: 1
project:
  name: "verifier-sample"
  default_branch: "main"
spec:
  language: "en"
gates:
  core:
    canon_guard:
      enabled: true
      options: ["--validate"]
    spec_sync:
      enabled: true
      options: []
    commit_messages:
      enabled: true
      options: []
  custom: []
""",
                encoding="utf-8",
            )
            buf_allow = io.StringIO()
            with redirect_stdout(buf_allow):
                rc_allow = vl.main(["--repo-root", str(root), "--full", "--no-lock", "--json"])
            self.assertEqual(rc_allow, 0)
            rep_allow = json.loads(buf_allow.getvalue())
            self.assertTrue(rep_allow["overall_passed"])
            self.assertTrue(rep_allow["canon_guard_evidence"]["strict_mode"])
            self.assertTrue(rep_allow["canon_guard_evidence"]["passed"])

            # 3. Any non-allowlisted option in cldd.yml (including --base HEAD, --config, --repo-root, etc.) MUST fail
            for disallowed_opts in (
                '["--allow-canon-edit"]',
                '["--allow-canon-edit", "--approval-reason=self"]',
                '["--base", "HEAD"]',
                '["--base=HEAD"]',
                '["--config", "alt.yml"]',
                '["--repo-root", "."]',
                '["--canon-dir=docs/specs/canon_draft"]',
                '["--canon-subdirs", "common"]',
                '["--id-pattern", ".*"]',
                '["--files", "README.md"]',
                '["--committed-only"]',
            ):
                with self.subTest(disallowed_opts=disallowed_opts):
                    (root / "cldd.yml").write_text(
                        f"""schema_version: 1
project:
  name: "verifier-sample"
  default_branch: "main"
spec:
  language: "en"
gates:
  core:
    canon_guard:
      enabled: true
      options: {disallowed_opts}
    spec_sync:
      enabled: true
      options: []
    commit_messages:
      enabled: true
      options: []
  custom: []
""",
                        encoding="utf-8",
                    )
                    buf_bad = io.StringIO()
                    with redirect_stdout(buf_bad):
                        rc_bad = vl.main(["--repo-root", str(root), "--full", "--no-lock", "--json"])
                    self.assertEqual(rc_bad, 1)
                    rep_bad = json.loads(buf_bad.getvalue())
                    self.assertFalse(rep_bad["overall_passed"])
                    by_id = {g["id"]: g for g in rep_bad["gates"]}
                    self.assertEqual(by_id["canon-guard"]["status"], "FAILED")
                    self.assertIn("Verifier 保護違反", by_id["canon-guard"]["summary"])
                    self.assertFalse(rep_bad["canon_guard_evidence"]["executed"])
                    self.assertFalse(rep_bad["canon_guard_evidence"]["strict_mode"])
                    self.assertFalse(rep_bad["canon_guard_evidence"]["passed"])

    def test_full_mode_rejects_disabled_canon_guard_and_validates_evidence_binding(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo_disabled_cg"
            root.mkdir()
            self._create_sample_repo(root, "")

            # Even with unauthorized canon edit + canon_guard disabled, --full MUST fail
            (root / "docs" / "specs" / "canon" / "requirements" / "app.md").write_text(
                "# App\n- [CN-APP-001] Tampered.\n", encoding="utf-8"
            )
            (root / "cldd.yml").write_text(
                """schema_version: 1
project:
  name: "verifier-sample"
  default_branch: "main"
spec:
  language: "en"
gates:
  core:
    canon_guard:
      enabled: false
      options: []
    spec_sync:
      enabled: true
      options: []
    commit_messages:
      enabled: true
      options: []
  custom: []
""",
                encoding="utf-8",
            )
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = vl.main(["--repo-root", str(root), "--full", "--no-lock", "--json"])
            self.assertEqual(rc, 1)
            rep = json.loads(buf.getvalue())
            self.assertFalse(rep["overall_passed"])
            by_id = {g["id"]: g for g in rep["gates"]}
            self.assertEqual(by_id["canon-guard"]["status"], "FAILED")
            self.assertIn("Verifier 保護違反", by_id["canon-guard"]["summary"])
            self.assertFalse(rep["canon_guard_evidence"]["executed"])
            self.assertFalse(rep["canon_guard_evidence"]["passed"])

        # Defense-in-depth: mismatched resolved_base_commit or canon_dir fails strict_mode in evidence
        fake_gate = {
            "id": "canon-guard",
            "status": "PASSED",
            "report": {
                "allow_canon_edit": False,
                "diff_executed": True,
                "validate_executed": True,
                "strict_guard_enforced": True,
                "changed_canon_count": 0,
                "unauthorized_canon_edit": False,
                "resolved_base_commit": "deadbeef",
                "canon_dir": "docs/specs/canon",
            },
        }
        ev_bad_base = vl._build_canon_guard_evidence(
            [fake_gate],
            full_mode=True,
            expected_base_commit="cafebabe",
            expected_canon_dir="docs/specs/canon",
        )
        self.assertFalse(ev_bad_base["strict_mode"])
        self.assertFalse(ev_bad_base["passed"])

        ev_bad_dir = vl._build_canon_guard_evidence(
            [fake_gate],
            full_mode=True,
            expected_base_commit="deadbeef",
            expected_canon_dir="設計/原典",
        )
        self.assertFalse(ev_bad_dir["strict_mode"])
        self.assertFalse(ev_bad_dir["passed"])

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
