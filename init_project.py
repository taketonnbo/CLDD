#!/usr/bin/env python3
"""Initialize or update a repository with the CLDD development foundation.

Usage:
  # Fresh initialization (non-interactive)
  python init_project.py --target /path/to/repo --name my-app --lang ja --non-interactive

  # Update Core-managed files only (preserves project-specific files)
  python init_project.py --target /path/to/repo --update
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

CLDD_REPO_ROOT = Path(__file__).resolve().parent
CORE_TOOLS_DIR = CLDD_REPO_ROOT / "core" / "tools"
if str(CORE_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_TOOLS_DIR))

from cldd_config import (  # noqa: E402
    SPEC_LANGUAGE_DEFAULTS,
    SUPPORTED_AUTONOMOUS_MODES,
    SUPPORTED_LANGUAGES,
)

CLDD_VERSION = "0.1.0"
MANIFEST_SCHEMA_VERSION = 1
MANIFEST_REL_PATH = ".cldd/manifest.json"

REQUIRED_GITIGNORE_ENTRIES = [
    ".agent_worktrees/",
    ".agent_logs/",
]

IGNORED_COPY_NAMES = {"__pycache__", ".DS_Store", "Thumbs.db"}
IGNORED_COPY_SUFFIXES = {".pyc", ".pyo"}


@dataclass
class SyncReport:
    """Structured record of planned or executed actions."""

    mode: str
    target: str
    dry_run: bool
    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    gitignore_added: list[str] = field(default_factory=list)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _detect_source_commit(cldd_root: Path) -> str:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(cldd_root),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return "unknown"


def _detect_target_default_branch(target: Path) -> str:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=str(target),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        branch = proc.stdout.strip()
        if proc.returncode == 0 and branch and branch != "HEAD":
            return branch
    except (OSError, subprocess.SubprocessError):
        pass
    return "main"


def _should_ignore_file(path: Path) -> bool:
    if any(part in IGNORED_COPY_NAMES for part in path.parts):
        return True
    if path.suffix in IGNORED_COPY_SUFFIXES:
        return True
    return False


def _collect_core_files(cldd_root: Path) -> dict[str, Path]:
    """Collect mapping of target relative POSIX path -> source Path for Core files.

    Core-managed areas:
      - core/tools/** -> .cldd/tools/**
      - core/skills/** -> .agents/skills/**
      - core/rules/cldd_*.md -> .agents/rules/cldd_*.md
    """
    core_dir = cldd_root / "core"
    mapping: dict[str, Path] = {}

    tools_src = core_dir / "tools"
    if tools_src.is_dir():
        for src in sorted(tools_src.rglob("*")):
            if not src.is_file() or _should_ignore_file(src.relative_to(tools_src)):
                continue
            rel = src.relative_to(tools_src).as_posix()
            mapping[f".cldd/tools/{rel}"] = src

    skills_src = core_dir / "skills"
    if skills_src.is_dir():
        for src in sorted(skills_src.rglob("*")):
            if not src.is_file() or _should_ignore_file(src.relative_to(skills_src)):
                continue
            rel = src.relative_to(skills_src).as_posix()
            mapping[f".agents/skills/{rel}"] = src

    rules_src = core_dir / "rules"
    if rules_src.is_dir():
        for src in sorted(rules_src.glob("cldd_*.md")):
            if not src.is_file() or _should_ignore_file(src.relative_to(rules_src)):
                continue
            mapping[f".agents/rules/{src.name}"] = src

    return mapping


def _escape_double_quoted(value: str) -> str:
    """Escape a string for safe inclusion inside double quotes (YAML/JSON)."""
    return json.dumps(value, ensure_ascii=False)[1:-1]


def _build_template_context(
    *,
    project_name: str,
    language: str,
    base_branch: str,
    autonomous_mode: str,
    description: str = "",
    tech_stack: str = "",
) -> dict[str, str]:
    lang_defaults = SPEC_LANGUAGE_DEFAULTS[language]
    canon_subdirs_yaml = json.dumps(lang_defaults["canon_subdirs"], ensure_ascii=False)
    return {
        "PROJECT_NAME": _escape_double_quoted(project_name),
        "PROJECT_NAME_RAW": project_name,
        "PROJECT_DESCRIPTION": _escape_double_quoted(description),
        "TECH_STACK": _escape_double_quoted(tech_stack),
        "DEFAULT_BRANCH": _escape_double_quoted(base_branch),
        "SPEC_LANGUAGE": language,
        "SPEC_ROOT": lang_defaults["root"],
        "CANON_DIR": lang_defaults["canon_dir"],
        "CANON_DRAFT_DIR": lang_defaults["canon_draft_dir"],
        "CANON_SUBDIRS_YAML": canon_subdirs_yaml,
        "BASIC_DESIGN_DIR": lang_defaults["basic_design_dir"],
        "DETAILED_DESIGN_DIR": lang_defaults["detailed_design_dir"],
        "SPEC_MAP": lang_defaults["spec_map"],
        "AUTONOMOUS_MODE": autonomous_mode,
    }


def _render_template(template_text: str, context: dict[str, str], *, raw_name: bool = False) -> str:
    rendered = template_text
    effective = dict(context)
    if raw_name:
        effective["PROJECT_NAME"] = context["PROJECT_NAME_RAW"]
    for key, val in effective.items():
        rendered = rendered.replace(f"{{{{{key}}}}}", val)
    return rendered


def _write_bytes(path: Path, data: bytes, *, dry_run: bool) -> None:
    if dry_run:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _update_gitignore(target: Path, report: SyncReport, *, dry_run: bool) -> None:
    gitignore_path = target / ".gitignore"
    existing_text = ""
    existing_lines: set[str] = set()
    if gitignore_path.is_file():
        existing_text = gitignore_path.read_text(encoding="utf-8")
        existing_lines = {line.strip() for line in existing_text.splitlines()}

    missing = [
        entry
        for entry in REQUIRED_GITIGNORE_ENTRIES
        if entry not in existing_lines and entry.rstrip("/") not in existing_lines
    ]
    if not missing:
        return

    report.gitignore_added.extend(missing)
    if dry_run:
        return

    parts: list[str] = []
    if existing_text:
        parts.append(existing_text.rstrip("\r\n"))
        parts.append("")
    parts.append("# CLDD agent worktrees and logs")
    parts.extend(missing)
    new_text = "\n".join(parts) + "\n"
    gitignore_path.write_text(new_text, encoding="utf-8")


def _is_valid_core_managed_relpath(rel_posix: str) -> bool:
    """Return True only if rel_posix is a safe relative path inside Core-managed areas."""
    if not isinstance(rel_posix, str) or not rel_posix:
        return False
    if "\\" in rel_posix or rel_posix.startswith("/") or rel_posix.endswith("/"):
        return False
    parts = rel_posix.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return False
    if len(parts) >= 3 and parts[0] == ".cldd" and parts[1] == "tools":
        return True
    if len(parts) >= 3 and parts[0] == ".agents" and parts[1] == "skills":
        return True
    if (
        len(parts) == 3
        and parts[0] == ".agents"
        and parts[1] == "rules"
        and parts[2].startswith("cldd_")
        and parts[2].endswith(".md")
    ):
        return True
    return False


def _resolve_safe_core_path(target_root: Path, rel_posix: str) -> Path | None:
    """Resolve a Core-managed path safely inside target_root, or return None if invalid."""
    if not _is_valid_core_managed_relpath(rel_posix):
        return None
    root_resolved = target_root.resolve()
    candidate = (root_resolved / rel_posix).resolve()
    try:
        candidate.relative_to(root_resolved)
    except ValueError:
        return None
    if candidate == root_resolved:
        return None
    return candidate


def _cleanup_empty_parents(path: Path, stop_at: Path) -> None:
    curr = path.parent
    stop_resolved = stop_at.resolve()
    while True:
        curr_resolved = curr.resolve()
        if curr_resolved == stop_resolved:
            break
        try:
            curr_resolved.relative_to(stop_resolved)
        except ValueError:
            break
        try:
            curr.rmdir()
        except OSError:
            break
        curr = curr.parent


def init_project(
    *,
    target: Path,
    name: str,
    lang: str,
    base_branch: str,
    autonomous_mode: str,
    dry_run: bool = False,
    force: bool = False,
    cldd_root: Path | None = None,
) -> SyncReport:
    """Initialize a target repository with CLDD Core and project templates."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Project name must be a non-empty string.")
    if not isinstance(base_branch, str) or not base_branch.strip():
        raise ValueError("Default base branch must be a non-empty string.")
    if lang not in SUPPORTED_LANGUAGES:
        raise ValueError(f"Unsupported language: {lang!r}")
    if autonomous_mode not in SUPPORTED_AUTONOMOUS_MODES:
        raise ValueError(f"Unsupported autonomous_mode: {autonomous_mode!r}")

    name = name.strip()
    base_branch = base_branch.strip()

    source_root = (cldd_root or CLDD_REPO_ROOT).resolve()
    target_root = target.resolve()
    report = SyncReport(mode="init", target=str(target_root), dry_run=dry_run)

    # Load existing manifest if present to preserve installed_at and skipped Core entries
    manifest_path = target_root / MANIFEST_REL_PATH
    prev_manifest: dict[str, Any] = {}
    prev_managed: dict[str, Any] = {}
    if manifest_path.is_file():
        try:
            loaded_prev = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(loaded_prev, dict):
                prev_manifest = loaded_prev
                if isinstance(loaded_prev.get("managed_files"), dict):
                    prev_managed = loaded_prev["managed_files"]
        except (OSError, json.JSONDecodeError):
            pass

    if not dry_run:
        target_root.mkdir(parents=True, exist_ok=True)

    # 1. Copy Core-managed files and build manifest entries
    core_files = _collect_core_files(source_root)
    managed_manifest: dict[str, dict[str, str]] = {}

    for rel_posix, src_path in core_files.items():
        dst_path = target_root / rel_posix
        src_bytes = src_path.read_bytes()
        src_hash = _sha256_bytes(src_bytes)
        src_rel = src_path.relative_to(source_root).as_posix()

        if dst_path.is_file():
            dst_hash = _sha256_file(dst_path)
            if dst_hash == src_hash:
                report.unchanged.append(rel_posix)
                managed_manifest[rel_posix] = {"sha256": src_hash, "source": src_rel}
            elif force:
                _write_bytes(dst_path, src_bytes, dry_run=dry_run)
                report.updated.append(rel_posix)
                managed_manifest[rel_posix] = {"sha256": src_hash, "source": src_rel}
            else:
                report.skipped.append(rel_posix)
                report.warnings.append(
                    f"Existing Core file preserved (use --force to overwrite): {rel_posix}"
                )
                prev_entry = prev_managed.get(rel_posix)
                if isinstance(prev_entry, dict) and isinstance(prev_entry.get("sha256"), str):
                    managed_manifest[rel_posix] = {
                        "sha256": prev_entry["sha256"],
                        "source": str(prev_entry.get("source", src_rel)),
                    }
        else:
            _write_bytes(dst_path, src_bytes, dry_run=dry_run)
            report.created.append(rel_posix)
            managed_manifest[rel_posix] = {"sha256": src_hash, "source": src_rel}

    # 2. Render and write project-specific templates
    templates_root = source_root / "core" / "templates"
    context = _build_template_context(
        project_name=name,
        language=lang,
        base_branch=base_branch,
        autonomous_mode=autonomous_mode,
    )

    project_template_targets: list[tuple[str, Path, bool]] = [
        ("cldd.yml", templates_root / "common" / "cldd.yml.tmpl", False),
        ("AGENTS.md", templates_root / "common" / "AGENTS.md.tmpl", True),
        (
            ".agents/rules/project_rules.md",
            templates_root / "common" / "project_rules.md.tmpl",
            True,
        ),
        (
            context["SPEC_MAP"],
            templates_root / "common" / "spec_map.json.tmpl",
            False,
        ),
    ]

    lang_tmpl_dir = templates_root / lang
    if lang_tmpl_dir.is_dir():
        for src in sorted(lang_tmpl_dir.rglob("*")):
            if not src.is_file() or _should_ignore_file(src.relative_to(lang_tmpl_dir)):
                continue
            rel = src.relative_to(lang_tmpl_dir).as_posix()
            project_template_targets.append((rel, src, True))

    for rel_posix, tmpl_path, use_raw_name in project_template_targets:
        if not tmpl_path.is_file():
            report.warnings.append(f"Template not found, skipped: {tmpl_path}")
            continue
        dst_path = target_root / rel_posix
        raw_text = tmpl_path.read_text(encoding="utf-8")
        rendered_bytes = _render_template(raw_text, context, raw_name=use_raw_name).encode(
            "utf-8"
        )
        if dst_path.is_file():
            if force:
                _write_bytes(dst_path, rendered_bytes, dry_run=dry_run)
                report.updated.append(rel_posix)
            else:
                report.skipped.append(rel_posix)
                report.warnings.append(
                    f"Existing project file preserved (use --force to overwrite): {rel_posix}"
                )
        else:
            _write_bytes(dst_path, rendered_bytes, dry_run=dry_run)
            report.created.append(rel_posix)

    # 3. Non-destructively update .gitignore
    _update_gitignore(target_root, report, dry_run=dry_run)

    # 4. Write .cldd/manifest.json
    now = _utc_now_iso()
    installed_at = prev_manifest.get("installed_at")
    if not isinstance(installed_at, str) or not installed_at:
        installed_at = now
    manifest_data = {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "cldd_version": CLDD_VERSION,
        "source_commit": _detect_source_commit(source_root),
        "installed_at": installed_at,
        "updated_at": now,
        "managed_files": managed_manifest,
    }
    manifest_bytes = (json.dumps(manifest_data, ensure_ascii=False, indent=2) + "\n").encode(
        "utf-8"
    )
    if manifest_path.is_file():
        report.updated.append(MANIFEST_REL_PATH)
    else:
        report.created.append(MANIFEST_REL_PATH)
    _write_bytes(manifest_path, manifest_bytes, dry_run=dry_run)

    return report


def update_project(
    *,
    target: Path,
    dry_run: bool = False,
    force: bool = False,
    cldd_root: Path | None = None,
) -> SyncReport:
    """Update only Core-managed files in a target repository using .cldd/manifest.json.

    Project-specific files (cldd.yml, AGENTS.md, project_rules.md, spec files, etc.)
    are NEVER overwritten in update mode, even when --force is specified.
    """
    source_root = (cldd_root or CLDD_REPO_ROOT).resolve()
    target_root = target.resolve()
    manifest_path = target_root / MANIFEST_REL_PATH

    if not manifest_path.is_file():
        raise FileNotFoundError(
            f"Manifest not found at {manifest_path}. "
            "Run init_project.py without --update first to initialize this repository."
        )

    try:
        old_manifest_raw: Any = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Failed to read manifest {manifest_path}: {exc}") from exc

    if not isinstance(old_manifest_raw, dict):
        raise ValueError(
            f"Invalid manifest format in {manifest_path}: expected JSON object."
        )
    old_manifest: dict[str, Any] = old_manifest_raw

    old_managed: dict[str, Any] = old_manifest.get("managed_files", {})
    if not isinstance(old_managed, dict):
        raise ValueError(f"Invalid 'managed_files' in {manifest_path}.")

    report = SyncReport(mode="update", target=str(target_root), dry_run=dry_run)
    core_files = _collect_core_files(source_root)
    new_managed: dict[str, dict[str, str]] = {}

    # 1. Sync current Core files (create / update / protect local edits)
    for rel_posix, src_path in core_files.items():
        dst_path = target_root / rel_posix
        src_bytes = src_path.read_bytes()
        src_hash = _sha256_bytes(src_bytes)
        src_rel = src_path.relative_to(source_root).as_posix()
        prev_entry = old_managed.get(rel_posix)
        prev_hash = prev_entry.get("sha256") if isinstance(prev_entry, dict) else None

        if not dst_path.is_file():
            _write_bytes(dst_path, src_bytes, dry_run=dry_run)
            report.created.append(rel_posix)
            new_managed[rel_posix] = {"sha256": src_hash, "source": src_rel}
            continue

        cur_hash = _sha256_file(dst_path)
        if cur_hash == src_hash:
            report.unchanged.append(rel_posix)
            new_managed[rel_posix] = {"sha256": src_hash, "source": src_rel}
            continue

        # File differs from latest Core
        locally_modified = prev_hash is None or cur_hash != prev_hash
        if locally_modified and not force:
            report.skipped.append(rel_posix)
            report.warnings.append(
                f"Local modification detected in Core file; preserved (use --force to overwrite): {rel_posix}"
            )
            if isinstance(prev_entry, dict) and prev_hash:
                new_managed[rel_posix] = {"sha256": prev_hash, "source": src_rel}
            continue

        _write_bytes(dst_path, src_bytes, dry_run=dry_run)
        report.updated.append(rel_posix)
        new_managed[rel_posix] = {"sha256": src_hash, "source": src_rel}

    # 2. Clean up obsolete Core files removed upstream
    for old_rel in sorted(set(old_managed.keys()) - set(core_files.keys())):
        dst_path = _resolve_safe_core_path(target_root, old_rel)
        if dst_path is None:
            report.skipped.append(old_rel)
            report.warnings.append(
                f"Unsafe or non-Core manifest path ignored during cleanup: {old_rel}"
            )
            continue

        prev_entry = old_managed.get(old_rel)
        prev_hash = prev_entry.get("sha256") if isinstance(prev_entry, dict) else None

        if not dst_path.is_file():
            continue

        cur_hash = _sha256_file(dst_path)
        locally_modified = prev_hash is None or cur_hash != prev_hash
        if locally_modified and not force:
            report.skipped.append(old_rel)
            report.warnings.append(
                f"Obsolete Core file has local modifications; preserved (use --force to remove): {old_rel}"
            )
            if isinstance(prev_entry, dict) and prev_hash:
                new_managed[old_rel] = prev_entry
            continue

        report.removed.append(old_rel)
        if not dry_run:
            dst_path.unlink()
            _cleanup_empty_parents(dst_path, target_root)

    # 3. Update .cldd/manifest.json
    updated_manifest = {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "cldd_version": CLDD_VERSION,
        "source_commit": _detect_source_commit(source_root),
        "installed_at": old_manifest.get("installed_at", _utc_now_iso()),
        "updated_at": _utc_now_iso(),
        "managed_files": new_managed,
    }
    manifest_bytes = (json.dumps(updated_manifest, ensure_ascii=False, indent=2) + "\n").encode(
        "utf-8"
    )
    report.updated.append(MANIFEST_REL_PATH)
    _write_bytes(manifest_path, manifest_bytes, dry_run=dry_run)

    return report


def _prompt_with_default(
    prompt_text: str,
    default: str,
    *,
    choices: tuple[str, ...] | None = None,
    input_fn: Callable[[str], str] = input,
) -> str:
    suffix = f" [{'/'.join(choices)}] (default: {default})" if choices else f" (default: {default})"
    while True:
        answer = input_fn(f"{prompt_text}{suffix}: ").strip()
        if not answer:
            return default
        if choices is None or answer in choices:
            return answer
        print(f"Invalid value {answer!r}. Choose from: {', '.join(choices)}")


def _print_report(report: SyncReport) -> None:
    prefix = "[DRY-RUN] " if report.dry_run else ""
    print(f"{prefix}CLDD {report.mode} completed for: {report.target}")
    print(
        f"  created={len(report.created)} updated={len(report.updated)} "
        f"removed={len(report.removed)} unchanged={len(report.unchanged)} "
        f"skipped={len(report.skipped)}"
    )
    for label, items in (
        ("Created", report.created),
        ("Updated", report.updated),
        ("Removed", report.removed),
        ("Skipped", report.skipped),
        (".gitignore added", report.gitignore_added),
    ):
        if items:
            print(f"  {label}:")
            for item in items:
                print(f"    - {item}")
    if report.warnings:
        print("  Warnings:")
        for w in report.warnings:
            print(f"    ! {w}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Initialize or update a project repository with CLDD."
    )
    parser.add_argument(
        "--target",
        required=True,
        help="Path to the target project repository.",
    )
    parser.add_argument(
        "--name",
        default=None,
        help="Project name (default: target directory name).",
    )
    parser.add_argument(
        "--lang",
        choices=SUPPORTED_LANGUAGES,
        default=None,
        help="Specification directory language ('ja' or 'en').",
    )
    parser.add_argument(
        "--base-branch",
        default=None,
        help="Default base branch name (e.g., main, develop).",
    )
    parser.add_argument(
        "--autonomous-mode",
        choices=SUPPORTED_AUTONOMOUS_MODES,
        default=None,
        help="Loop autonomous mode ('full_auto' or 'epic_manual_merge').",
    )
    parser.add_argument(
        "--non-interactive",
        action="store_true",
        help="Run without interactive prompts, using CLI values or defaults.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview planned changes without writing or deleting files.",
    )
    parser.add_argument(
        "--update",
        action="store_true",
        help="Update only Core-managed files using .cldd/manifest.json.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing files (in --update mode, overwrites locally modified Core files only; project files are never overwritten).",
    )
    return parser


def main(
    argv: list[str] | None = None,
    *,
    cldd_root: Path | None = None,
    input_fn: Callable[[str], str] = input,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    target_path = Path(args.target).resolve()

    try:
        if args.update:
            report = update_project(
                target=target_path,
                dry_run=args.dry_run,
                force=args.force,
                cldd_root=cldd_root,
            )
            _print_report(report)
            return 0

        default_name = target_path.name or "my-project"
        default_branch = _detect_target_default_branch(target_path)
        default_lang = "ja"
        default_mode = "epic_manual_merge"

        if args.non_interactive:
            project_name = args.name if args.name is not None else default_name
            lang = args.lang or default_lang
            base_branch = (
                args.base_branch if args.base_branch is not None else default_branch
            )
            autonomous_mode = args.autonomous_mode or default_mode
        else:
            project_name = (
                args.name
                if args.name is not None
                else _prompt_with_default("Project name", default_name, input_fn=input_fn)
            )
            lang = args.lang or _prompt_with_default(
                "Spec language",
                default_lang,
                choices=SUPPORTED_LANGUAGES,
                input_fn=input_fn,
            )
            base_branch = (
                args.base_branch
                if args.base_branch is not None
                else _prompt_with_default(
                    "Default base branch", default_branch, input_fn=input_fn
                )
            )
            autonomous_mode = args.autonomous_mode or _prompt_with_default(
                "Autonomous mode",
                default_mode,
                choices=SUPPORTED_AUTONOMOUS_MODES,
                input_fn=input_fn,
            )

        report = init_project(
            target=target_path,
            name=project_name,
            lang=lang,
            base_branch=base_branch,
            autonomous_mode=autonomous_mode,
            dry_run=args.dry_run,
            force=args.force,
            cldd_root=cldd_root,
        )
        _print_report(report)
        return 0
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
