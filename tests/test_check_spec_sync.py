#!/usr/bin/env python3
"""Unit tests for core/tools/check_spec_sync.py."""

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

import check_spec_sync as ss  # noqa: E402


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )


class TestCheckSpecSync(unittest.TestCase):
    """Tests for spec sync across ja/en layouts, spec_map, links, and optional toc.yml."""

    def _setup_repo(self, root: Path, lang: str = "en") -> None:
        _git(root, "init", "-b", "main")
        _git(root, "config", "user.name", "CLDD Test")
        _git(root, "config", "user.email", "test@example.com")

        if lang == "en":
            spec_root = "docs/specs"
            primary_spec = "docs/specs/basic_design/auth.md"
            canon_spec = "docs/specs/canon/requirements/auth.md"
        else:
            spec_root = "設計"
            primary_spec = "設計/基本設計/auth.md"
            canon_spec = "設計/原典/機能要件/auth.md"

        (root / "cldd.yml").write_text(
            f"""schema_version: 1
project:
  name: "sample-{lang}"
  default_branch: "main"
spec:
  language: "{lang}"
""",
            encoding="utf-8",
        )
        (root / primary_spec).parent.mkdir(parents=True, exist_ok=True)
        (root / canon_spec).parent.mkdir(parents=True, exist_ok=True)
        (root / "src").mkdir(parents=True, exist_ok=True)

        (root / primary_spec).write_text("# Auth Spec\n", encoding="utf-8")
        (root / canon_spec).write_text("# Auth Canon\n- [CN-AUTH-001] Auth.\n", encoding="utf-8")
        (root / f"{spec_root}/index.md").write_text(
            "# Index\n- [Auth](basic_design/auth.md)\n"
            if lang == "en"
            else "# トップ\n- [認証](基本設計/auth.md)\n",
            encoding="utf-8",
        )
        (root / f"{spec_root}/spec_map.json").write_text(
            json.dumps(
                {
                    "$schema_version": "1.0",
                    "ignore_patterns": [f"{spec_root}/**", "*.md", "*.yml"],
                    "mappings": [
                        {
                            "id": "auth",
                            "name": "Authentication",
                            "code_patterns": ["src/auth/**"],
                            "primary_specs": [primary_spec, canon_spec],
                            "related_specs": [],
                        }
                    ],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        (root / "src" / "auth").mkdir(parents=True, exist_ok=True)
        (root / "src" / "auth" / "service.py").write_text("x = 1\n", encoding="utf-8")
        _git(root, "add", "-A")
        _git(root, "commit", "-m", "chore: initial commit")
        _git(root, "checkout", "-b", "feat/1-auth")

    def test_en_strict_sync_detects_missing_and_updated_primary_specs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo_en"
            root.mkdir()
            self._setup_repo(root, lang="en")

            # Change source without updating primary spec -> --strict fails
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = ss.main([
                    "--repo-root", str(root),
                    "--files", "src/auth/service.py",
                    "--strict",
                    "--json",
                ])
            self.assertEqual(rc, 1)
            data = json.loads(buf.getvalue())
            self.assertFalse(data["passed"])
            # Canon spec must be excluded from auto-sync primary_missing
            missing_specs = [m["spec"] for m in data["primary_missing"]]
            self.assertEqual(missing_specs, ["docs/specs/basic_design/auth.md"])

            # Update primary spec as well -> passes
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = ss.main([
                    "--repo-root", str(root),
                    "--files", "src/auth/service.py", "docs/specs/basic_design/auth.md",
                    "--strict",
                    "--json",
                ])
            self.assertEqual(rc2, 0)
            data2 = json.loads(buf2.getvalue())
            self.assertTrue(data2["passed"])
            self.assertEqual(len(data2["primary_updated"]), 1)

    def test_ja_layout_validate_and_broken_link_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo_ja"
            root.mkdir()
            self._setup_repo(root, lang="ja")

            # Clean validate passes without toc.yml
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = ss.main(["--repo-root", str(root), "--validate", "--json"])
            self.assertEqual(rc, 0)
            data = json.loads(buf.getvalue())
            self.assertTrue(data["valid"])
            self.assertFalse(data["toc_exists"])
            self.assertEqual(data["toc_error_count"], 0)
            self.assertEqual(data["broken_link_count"], 0)

            # Add broken Markdown link inside spec root
            (root / "設計" / "基本設計" / "auth.md").write_text(
                "# Auth\n- [Broken](missing_doc.md)\n", encoding="utf-8"
            )
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = ss.main(["--repo-root", str(root), "--validate", "--json"])
            self.assertEqual(rc2, 1)
            data2 = json.loads(buf2.getvalue())
            self.assertFalse(data2["valid"])
            self.assertEqual(data2["broken_link_count"], 1)

    def test_optional_toc_yml_checked_only_when_present(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo_toc"
            root.mkdir()
            self._setup_repo(root, lang="en")

            # Create toc.yml with a missing href and a duplicate href
            (root / "docs" / "specs" / "toc.yml").write_text(
                """- name: Home
  href: index.md
- name: Duplicate Home
  href: index.md
- name: Missing
  href: nonexistent.md
""",
                encoding="utf-8",
            )
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = ss.main(["--repo-root", str(root), "--validate", "--json"])
            self.assertEqual(rc, 1)
            data = json.loads(buf.getvalue())
            self.assertTrue(data["toc_exists"])
            self.assertEqual(len(data["toc_missing_hrefs"]), 1)
            self.assertEqual(len(data["toc_duplicate_hrefs"]), 1)

    def test_combined_strict_and_validate_with_git_diff(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo_combo"
            root.mkdir()
            self._setup_repo(root, lang="en")

            # Modify src/auth/service.py in working tree
            (root / "src" / "auth" / "service.py").write_text("x = 2\n", encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = ss.main([
                    "--repo-root", str(root),
                    "--base", "main",
                    "--strict",
                    "--validate",
                    "--json",
                ])
            self.assertEqual(rc, 1)
            data = json.loads(buf.getvalue())
            self.assertFalse(data["passed"])
            self.assertTrue(data["valid"])
            self.assertEqual(len(data["primary_missing"]), 1)

    def test_match_pattern_respects_slash_boundaries_and_multiple_double_stars(self) -> None:
        self.assertTrue(ss.match_pattern("src/a.py", "src/*.py"))
        self.assertFalse(ss.match_pattern("src/sub/deep/a.py", "src/*.py"))

        self.assertTrue(ss.match_pattern("src/test_a.py", "src/**/test_*.py"))
        self.assertTrue(ss.match_pattern("src/sub/test_a.py", "src/**/test_*.py"))
        self.assertFalse(ss.match_pattern("src/test_helpers/utils.py", "src/**/test_*.py"))

        self.assertTrue(ss.match_pattern("src/tests/a.py", "src/**/tests/**/*.py"))
        self.assertTrue(ss.match_pattern("src/pkg/tests/unit/a.py", "src/**/tests/**/*.py"))
        self.assertFalse(ss.match_pattern("src/pkg/tests/unit/a.txt", "src/**/tests/**/*.py"))

    def test_combined_strict_and_validate_exposes_outside_spec_links_at_top_level(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo_outside"
            root.mkdir()
            self._setup_repo(root, lang="en")
            (root / "README.md").write_text("# Root\n", encoding="utf-8")
            (root / "docs" / "specs" / "toc.yml").write_text(
                "- name: Index\n  href: index.md\n", encoding="utf-8"
            )
            (root / "docs" / "specs" / "basic_design" / "auth.md").write_text(
                "# Auth\n- [Readme](../../../README.md)\n", encoding="utf-8"
            )

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = ss.main([
                    "--repo-root", str(root),
                    "--base", "main",
                    "--strict",
                    "--validate",
                    "--json",
                ])
            self.assertEqual(rc, 1)
            data = json.loads(buf.getvalue())
            self.assertFalse(data["passed"])
            self.assertEqual(data["outside_spec_link_count"], 1)
            self.assertEqual(len(data["outside_spec_links"]), 1)


if __name__ == "__main__":
    unittest.main()
