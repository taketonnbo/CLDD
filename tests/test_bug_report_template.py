#!/usr/bin/env python3
"""Unit tests for `.github/ISSUE_TEMPLATE/bug_report.yml`.

Validates structure, required fields, unique IDs, 5-section heading alignment,
4-level severity options, and tech-stack agnosticism using Python stdlib only.
When PyYAML is installed (e.g. CI PyYAML pass), also runs `yaml.safe_load`.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_PATH = REPO_ROOT / ".github" / "ISSUE_TEMPLATE" / "bug_report.yml"

VALID_FIELD_TYPES = {"markdown", "input", "dropdown", "textarea", "checkboxes"}

FORBIDDEN_PROJECT_SPECIFIC_TERMS = (
    "Audio Effector",
    "AudioEffector",
    "Windows 11",
    "NLog",
    "XAML",
    "BindingError",
    "phase:",
    "設計/原典/",
    "設計/基本設計/",
    "設計/詳細設計/",
    "音声出力デバイス",
    "ST-PL-001",
    "CN-PL-001",
    "area:backend",
    "area:frontend",
    "area:ui-design",
)


def _strip_outer_quotes(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
        return value[1:-1]
    return value


def _parse_body_items(text: str) -> list[dict[str, str]]:
    """Minimal stdlib parser extracting `type`, `id`, and `label` under `body:`."""
    lines = text.splitlines()
    in_body = False
    items: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    in_block_scalar = False
    block_indent = 0

    for line in lines:
        stripped = line.strip()
        if not in_body:
            if line == "body:":
                in_body = True
            continue

        if not stripped:
            continue

        indent = len(line) - len(line.lstrip(" "))
        if in_block_scalar:
            if indent > block_indent:
                continue
            in_block_scalar = False

        type_match = re.match(r"^  - type:\s*(\S+)\s*$", line)
        if type_match:
            current = {"type": type_match.group(1)}
            items.append(current)
            continue

        if current is None:
            continue

        id_match = re.match(r"^    id:\s*(\S+)\s*$", line)
        if id_match:
            current["id"] = id_match.group(1)
            continue

        label_match = re.match(r"^      label:\s*(.+?)\s*$", line)
        if label_match:
            current["label"] = _strip_outer_quotes(label_match.group(1))
            continue

        if re.match(r"^\s+[a-z_]+:\s*\|\s*$", line):
            in_block_scalar = True
            block_indent = indent

    return items


class TestBugReportTemplate(unittest.TestCase):
    """Syntax, schema, 5-section alignment, and portability checks for bug_report.yml."""

    def test_valid_utf8_no_tabs_and_basic_yaml_structure(self) -> None:
        self.assertTrue(TEMPLATE_PATH.is_file(), f"Missing {TEMPLATE_PATH}")
        text = TEMPLATE_PATH.read_bytes().decode("utf-8")
        lines = text.splitlines()

        self.assertNotIn("\t", text, "Tabs are forbidden inside YAML templates.")
        for key in ("name:", "description:", "title:", "labels:", "body:"):
            self.assertTrue(
                any(line.startswith(key) for line in lines),
                f"Missing required top-level key: {key}",
            )
        self.assertRegex(text, r'(?m)^labels:\s*\["bug"\]\s*$')

        # Ensure unquoted plain scalars do not contain ": "
        in_block_scalar = False
        block_indent = 0
        for line_no, line in enumerate(lines, start=1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            indent = len(line) - len(line.lstrip(" "))
            if in_block_scalar:
                if indent > block_indent:
                    continue
                in_block_scalar = False
            if re.match(r"^\s+[a-z_]+:\s*\|\s*$", line):
                in_block_scalar = True
                block_indent = indent
                continue
            kv_match = re.match(r"^\s*(?:-\s+)?[a-z_]+:\s+(.+)$", line)
            if kv_match:
                val = kv_match.group(1).strip()
                if not (
                    (val.startswith('"') and val.endswith('"'))
                    or (val.startswith("'") and val.endswith("'"))
                    or (val.startswith("[") and val.endswith("]"))
                ):
                    self.assertNotIn(
                        ": ",
                        val,
                        f"L{line_no}: Unquoted YAML scalar contains ': ': {line}",
                    )

        try:
            import yaml  # type: ignore[import-not-found]
        except ModuleNotFoundError:
            yaml = None
        if yaml is not None:
            parsed = yaml.safe_load(text)
            self.assertIsInstance(parsed, dict)
            self.assertEqual(parsed.get("labels"), ["bug"])
            self.assertIsInstance(parsed.get("body"), list)
            self.assertGreater(len(parsed["body"]), 0)

    def test_field_types_are_valid_and_ids_are_unique(self) -> None:
        text = TEMPLATE_PATH.read_text(encoding="utf-8")
        items = _parse_body_items(text)

        self.assertGreaterEqual(len(items), 10)
        seen_ids: set[str] = set()
        for item in items:
            field_type = item["type"]
            self.assertIn(field_type, VALID_FIELD_TYPES, f"Invalid field type: {field_type}")
            if field_type != "markdown":
                field_id = item.get("id", "")
                self.assertTrue(field_id, f"Missing id for type={field_type}")
                self.assertNotIn(field_id, seen_ids, f"Duplicate id: {field_id}")
                seen_ids.add(field_id)
                self.assertTrue(item.get("label"), f"Missing attributes.label for id={field_id}")

    def test_covers_five_sections_and_required_bug_report_fields(self) -> None:
        text = TEMPLATE_PATH.read_text(encoding="utf-8")
        items = _parse_body_items(text)
        labels = [item.get("label", "") for item in items]
        ids = {item.get("id", "") for item in items}

        for expected_section in (
            "1. 概要 (Overview)",
            "2. 実装内容 (Implementation Details)",
            "3. 期待される動作 (Expected Behavior)",
            "4. 更新対象の仕様書 (Target Specs)",
            "5. 関連Issue (Related Issues)",
        ):
            self.assertIn(expected_section, labels)

        for expected_id in (
            "scenario_id",
            "canon_ids",
            "severity",
            "frequency",
            "overview",
            "implementation_details",
            "expected_behavior",
            "environment",
            "evidence",
            "target_specs",
            "related_issues",
            "pre_submission_checklist",
        ):
            self.assertIn(expected_id, ids)

        for keyword in (
            "Critical",
            "High",
            "Medium",
            "Low",
            "再現手順",
            "期待される動作",
            "実際の動作",
            "回帰確認条件",
            "コミット SHA",
            "spec.canon_dir",
            "spec.basic_design_dir",
            "spec.detailed_design_dir",
            "cldd_issue_pr_rules.md",
            "CN-",
        ):
            self.assertIn(keyword, text)

    def test_no_project_or_stack_specific_hardcodes(self) -> None:
        text = TEMPLATE_PATH.read_text(encoding="utf-8")
        found = [term for term in FORBIDDEN_PROJECT_SPECIFIC_TERMS if term in text]
        self.assertEqual(found, [], f"Project-specific hardcodes found: {found}")


if __name__ == "__main__":
    unittest.main()
