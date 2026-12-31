#!/usr/bin/env python3
"""Unit tests for core/tools/cldd_config.py."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "core" / "tools"))

import cldd_config  # noqa: E402
from cldd_config import (  # noqa: E402
    ClddConfigError,
    load_cldd_config,
    parse_yaml_fallback,
    validate_and_resolve_config,
)


class TestYamlFallbackParser(unittest.TestCase):
    """Tests for the built-in standard-library YAML subset parser."""

    def test_parses_nested_mappings_lists_and_scalars(self) -> None:
        sample = """\ufeff# Leading comment
---
schema_version: 1
project:
  name: "My App: v1 # not comment"
  description: 'Single''s quote'
  default_branch: develop # inline comment
  tech_stack: ""
spec:
  language: en
  canon_subdirs: ["common", "requirements"]
  link_check_targets:
    - "docs/specs"
    - ".agents"
gates:
  core:
    canon_guard:
      enabled: true
      options: []
    spec_sync: false
  custom:
    - id: "unit-test"
      name: "Pytest"
      command: ["python", "-m", "pytest"]
      timeout_sec: 120
      when_changed:
        - "src/**"
        - "tests/**"
      skip_in_fast: false
      required: true
    - id: "lint"
      command: "ruff check ."
      required: false
"""
        parsed = parse_yaml_fallback(sample)
        self.assertEqual(parsed["schema_version"], 1)
        self.assertEqual(parsed["project"]["name"], "My App: v1 # not comment")
        self.assertEqual(parsed["project"]["description"], "Single's quote")
        self.assertEqual(parsed["project"]["default_branch"], "develop")
        self.assertEqual(parsed["spec"]["canon_subdirs"], ["common", "requirements"])
        self.assertEqual(parsed["spec"]["link_check_targets"], ["docs/specs", ".agents"])
        self.assertIs(parsed["gates"]["core"]["canon_guard"]["enabled"], True)
        self.assertEqual(parsed["gates"]["core"]["canon_guard"]["options"], [])
        self.assertIs(parsed["gates"]["core"]["spec_sync"], False)
        self.assertEqual(len(parsed["gates"]["custom"]), 2)
        self.assertEqual(parsed["gates"]["custom"][0]["id"], "unit-test")
        self.assertEqual(
            parsed["gates"]["custom"][0]["command"], ["python", "-m", "pytest"]
        )
        self.assertEqual(
            parsed["gates"]["custom"][0]["when_changed"], ["src/**", "tests/**"]
        )
        self.assertEqual(parsed["gates"]["custom"][1]["command"], "ruff check .")
        self.assertIs(parsed["gates"]["custom"][1]["required"], False)

    def test_rejects_tab_indentation(self) -> None:
        with self.assertRaises(ClddConfigError):
            parse_yaml_fallback("project:\n\tname: bad\n")

    def test_rejects_unclosed_flow_bracket(self) -> None:
        with self.assertRaises(ClddConfigError):
            parse_yaml_fallback('spec:\n  canon_subdirs: ["a", "b"\n')

    def test_parses_list_mapping_same_indent_sequence_and_quoted_first_key(self) -> None:
        sample = """gates:
  custom:
    - when_changed:
      - "*.py"
      - "docs/**"
      id: "lint"
      command: "ruff check ."
    - "id": "quoted-key"
      command: "echo ok"
"""
        parsed = parse_yaml_fallback(sample)
        self.assertEqual(len(parsed["gates"]["custom"]), 2)
        self.assertEqual(
            parsed["gates"]["custom"][0]["when_changed"], ["*.py", "docs/**"]
        )
        self.assertEqual(parsed["gates"]["custom"][0]["id"], "lint")
        self.assertEqual(parsed["gates"]["custom"][1]["id"], "quoted-key")

    def test_rejects_trailing_tokens_after_quotes_or_flow_collections(self) -> None:
        for invalid in (
            "project:\n  name: 'foo' 'bar'\n",
            'project:\n  name: "foo" "bar"\n',
            "spec:\n  canon_subdirs: [1][2]\n",
            'gates:\n  core: {"a": 1}{"b": 2}\n',
        ):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ClddConfigError):
                    parse_yaml_fallback(invalid)


class TestClddConfigLoadingAndValidation(unittest.TestCase):
    """Tests for load_cldd_config and schema validation."""

    def test_missing_cldd_yml_falls_back_to_ja_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg = load_cldd_config(tmp_path)
            self.assertFalse(cfg["_meta"]["loaded_from_file"])
            self.assertEqual(cfg["schema_version"], 1)
            self.assertEqual(cfg["project"]["name"], tmp_path.name)
            self.assertEqual(cfg["project"]["default_branch"], "main")
            self.assertEqual(cfg["spec"]["language"], "ja")
            self.assertEqual(cfg["spec"]["root"], "設計")
            self.assertEqual(cfg["spec"]["canon_dir"], "設計/原典")
            self.assertEqual(cfg["spec"]["canon_subdirs"], ["共通", "機能要件"])
            self.assertEqual(cfg["spec"]["spec_map"], "設計/spec_map.json")
            self.assertEqual(
                cfg["spec"]["link_check_targets"],
                ["設計", ".agents", "README.md", "AGENTS.md"],
            )

    def test_en_language_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_file = Path(tmp) / "cldd.yml"
            cfg_file.write_text(
                "schema_version: 1\nspec:\n  language: en\n",
                encoding="utf-8",
            )
            cfg = load_cldd_config(tmp)
            self.assertTrue(cfg["_meta"]["loaded_from_file"])
            self.assertEqual(cfg["spec"]["language"], "en")
            self.assertEqual(cfg["spec"]["root"], "docs/specs")
            self.assertEqual(cfg["spec"]["canon_dir"], "docs/specs/canon")
            self.assertEqual(cfg["spec"]["canon_draft_dir"], "docs/specs/canon_draft")
            self.assertEqual(cfg["spec"]["canon_subdirs"], ["common", "requirements"])
            self.assertEqual(cfg["spec"]["basic_design_dir"], "docs/specs/basic_design")
            self.assertEqual(
                cfg["spec"]["detailed_design_dir"], "docs/specs/detailed_design"
            )
            self.assertEqual(cfg["spec"]["spec_map"], "docs/specs/spec_map.json")
            self.assertEqual(
                cfg["spec"]["link_check_targets"],
                ["docs/specs", ".agents", "README.md", "AGENTS.md"],
            )

    def test_custom_overrides_and_dynamic_link_check_targets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_file = Path(tmp) / "cldd.yml"
            cfg_file.write_text(
                """schema_version: 1
project:
  name: "custom-app"
  default_branch: "develop"
  tech_stack: "Go 1.23"
spec:
  language: "en"
  root: "specifications"
git:
  require_issue_number: false
  max_subject_length: 80
loop:
  max_parallel: 2
  autonomous_mode: "full_auto"
gates:
  core:
    spec_sync:
      enabled: true
      options: ["--strict"]
  custom:
    - id: "go-test"
      name: "Go Unit Tests"
      command: "go test ./..."
      timeout_sec: 180
      filter_arg: "-run {filter}"
      when_changed: ["**/*.go"]
      skip_in_fast: false
      required: true
github:
  merge_strategy: "squash"
  labels:
    areas: ["area:api", "area:cli"]
""",
                encoding="utf-8",
            )
            cfg = load_cldd_config(tmp)
            self.assertEqual(cfg["project"]["name"], "custom-app")
            self.assertEqual(cfg["project"]["default_branch"], "develop")
            self.assertEqual(cfg["spec"]["root"], "specifications")
            self.assertEqual(
                cfg["spec"]["link_check_targets"],
                ["specifications", ".agents", "README.md", "AGENTS.md"],
            )
            self.assertFalse(cfg["git"]["require_issue_number"])
            self.assertEqual(cfg["git"]["max_subject_length"], 80)
            self.assertEqual(cfg["loop"]["max_parallel"], 2)
            self.assertEqual(cfg["loop"]["autonomous_mode"], "full_auto")
            self.assertEqual(
                cfg["gates"]["core"]["spec_sync"]["options"], ["--strict"]
            )
            self.assertEqual(len(cfg["gates"]["custom"]), 1)
            self.assertEqual(cfg["gates"]["custom"][0]["id"], "go-test")
            self.assertEqual(cfg["gates"]["custom"][0]["env"], {})
            self.assertEqual(cfg["github"]["merge_strategy"], "squash")
            self.assertEqual(
                cfg["github"]["labels"]["areas"], ["area:api", "area:cli"]
            )

    def test_validation_errors(self) -> None:
        # Missing schema_version
        with self.assertRaises(ClddConfigError) as ctx:
            validate_and_resolve_config({"project": {"name": "demo"}})
        self.assertIn("schema_version", str(ctx.exception))

        # Unsupported schema_version (int and float)
        with self.assertRaises(ClddConfigError):
            validate_and_resolve_config({"schema_version": 2})
        with self.assertRaises(ClddConfigError):
            validate_and_resolve_config({"schema_version": 1.0})

        # Blank items in string lists and command lists
        with self.assertRaises(ClddConfigError):
            validate_and_resolve_config(
                {"schema_version": 1, "spec": {"canon_subdirs": ["common", "   "]}}
            )
        with self.assertRaises(ClddConfigError):
            validate_and_resolve_config(
                {
                    "schema_version": 1,
                    "gates": {"custom": [{"id": "g1", "command": ["echo", "   "]}]},
                }
            )

        # Unknown top-level key
        with self.assertRaises(ClddConfigError) as ctx:
            validate_and_resolve_config({"schema_version": 1, "unknown_key": 123})
        self.assertIn("unknown_key", str(ctx.exception))

        # Invalid spec.language
        with self.assertRaises(ClddConfigError):
            validate_and_resolve_config(
                {"schema_version": 1, "spec": {"language": "fr"}}
            )

        # Invalid regex
        with self.assertRaises(ClddConfigError):
            validate_and_resolve_config(
                {"schema_version": 1, "spec": {"requirement_id_pattern": "[unclosed"}}
            )

        # Invalid autonomous_mode
        with self.assertRaises(ClddConfigError):
            validate_and_resolve_config(
                {"schema_version": 1, "loop": {"autonomous_mode": "yolo"}}
            )

        # Bool passed where int is required
        with self.assertRaises(ClddConfigError):
            validate_and_resolve_config(
                {"schema_version": 1, "loop": {"max_parallel": True}}
            )

        # Duplicate custom gate id and missing command
        with self.assertRaises(ClddConfigError) as ctx:
            validate_and_resolve_config(
                {
                    "schema_version": 1,
                    "gates": {
                        "custom": [
                            {"id": "dup", "command": "echo 1"},
                            {"id": "dup"},
                        ]
                    },
                }
            )
        self.assertIn("Duplicate custom gate id", str(ctx.exception))
        self.assertIn("command", str(ctx.exception))

    def test_custom_gate_env_valid_and_invalid(self) -> None:
        # Block mapping and flow mapping, empty dict, empty string value, omitted default
        with tempfile.TemporaryDirectory() as tmp:
            cfg_file = Path(tmp) / "cldd.yml"
            cfg_file.write_text(
                """schema_version: 1
gates:
  custom:
    - id: "with-env-block"
      command: "python -V"
      env:
        PYTHONUTF8: "1"
        MODE: "headless"
        CLEAR_VAR: ""
    - id: "with-env-flow"
      command: "python -V"
      env: { FOO: "bar", EMPTY: "" }
    - id: "with-env-empty"
      command: "python -V"
      env: {}
    - id: "with-env-null"
      command: "python -V"
      env: null
    - id: "without-env"
      command: "python -V"
""",
                encoding="utf-8",
            )
            cfg = load_cldd_config(tmp)
            by_id = {g["id"]: g for g in cfg["gates"]["custom"]}
            self.assertEqual(
                by_id["with-env-block"]["env"],
                {"PYTHONUTF8": "1", "MODE": "headless", "CLEAR_VAR": ""},
            )
            self.assertEqual(
                by_id["with-env-flow"]["env"],
                {"FOO": "bar", "EMPTY": ""},
            )
            self.assertEqual(by_id["with-env-empty"]["env"], {})
            self.assertEqual(by_id["with-env-null"]["env"], {})
            self.assertEqual(by_id["without-env"]["env"], {})

        # Non-string YAML keys via actual YAML loading must fail consistently in both PyYAML and stdlib paths
        for yaml_env_line in ("123: \"v\"", "true: \"v\"", "null: \"v\"", "1.5: \"v\""):
            with self.subTest(yaml_env_line=yaml_env_line), tempfile.TemporaryDirectory() as tmp:
                cfg_file = Path(tmp) / "cldd.yml"
                cfg_file.write_text(
                    f"""schema_version: 1
gates:
  custom:
    - id: "bad-yaml-key"
      command: "echo ok"
      env:
        {yaml_env_line}
""",
                    encoding="utf-8",
                )
                with self.assertRaises(ClddConfigError):
                    load_cldd_config(tmp)
                parsed_fb = parse_yaml_fallback(cfg_file.read_text(encoding="utf-8"))
                with self.assertRaises(ClddConfigError):
                    validate_and_resolve_config(parsed_fb)

        # Invalid env types / keys / values must raise ClddConfigError
        invalid_envs = (
            ["FOO=bar"],
            {"": "val"},
            {"   ": "val"},
            {"A=B": "val"},
            {"A\x00B": "val"},
            {123: "val"},
            {"PORT": 8080},
            {"FLAG": True},
            {"EMPTY_NONE": None},
            {"LIST_VAL": ["a"]},
            {"NUL_VAL": "a\x00b"},
        )
        for bad_env in invalid_envs:
            with self.subTest(bad_env=bad_env):
                with self.assertRaises(ClddConfigError):
                    validate_and_resolve_config(
                        {
                            "schema_version": 1,
                            "gates": {"custom": [{"id": "g1", "command": "echo ok", "env": bad_env}]},
                        }
                    )

    def test_explicit_missing_config_path_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ClddConfigError):
                load_cldd_config(tmp, config_path="nonexistent.yml")

    def test_cli_main_outputs_json_and_handles_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cldd_config.main(["--repo-root", tmp])
            self.assertEqual(rc, 0)
            data = json.loads(buf.getvalue())
            self.assertEqual(data["schema_version"], 1)

            bad_file = Path(tmp) / "cldd.yml"
            bad_file.write_text("schema_version: 99\n", encoding="utf-8")
            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                rc_err = cldd_config.main(["--repo-root", tmp])
            self.assertEqual(rc_err, 1)
            self.assertIn("schema_version", err_buf.getvalue())


if __name__ == "__main__":
    unittest.main()
