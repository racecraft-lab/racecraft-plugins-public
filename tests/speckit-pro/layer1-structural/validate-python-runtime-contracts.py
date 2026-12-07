#!/usr/bin/env python3
"""Python runtime hygiene: stdlib-only imports and no fixed /tmp paths in runtime code."""

from __future__ import annotations

import ast
from pathlib import Path
import re
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[3]
LIB_DIR = REPO_ROOT / "tests" / "speckit-pro" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from test_result import run_counted

STDLIB_SCAN_ROOTS = (
    Path("speckit-pro"),
    Path("typesafe-jev/plugin"),
    Path("tests/speckit-pro"),
)
TEMP_PATH_SCAN_ROOTS = (
    Path("speckit-pro"),
    Path("typesafe-jev/plugin"),
    Path("scripts"),
)
SKIP_DIR_NAMES = frozenset(
    {
        ".git",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".venv",
        ".worktrees",
        "__pycache__",
        "dist",
        "fixtures",
        "node_modules",
    }
)
FIXED_TMP_RE = re.compile(r"(?:^|[\s'\"=:(])/tmp/[A-Za-z0-9._-]+")


def _iter_python_files(repo_root: Path, roots: tuple[Path, ...]) -> list[Path]:
    found: list[Path] = []
    for rel_root in roots:
        base = repo_root / rel_root
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.py")):
            rel = path.relative_to(repo_root)
            if not any(part in SKIP_DIR_NAMES for part in rel.parts):
                found.append(path)
    return found


def _parsed_python_files(
    repo_root: Path,
    roots: tuple[Path, ...],
) -> tuple[list[tuple[str, ast.AST]], list[str]]:
    parsed: list[tuple[str, ast.AST]] = []
    errors: list[str] = []
    for path in _iter_python_files(repo_root, roots):
        rel = path.relative_to(repo_root).as_posix()
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        except (OSError, UnicodeDecodeError, SyntaxError) as exc:
            errors.append(f"{rel}: unable to parse Python source: {exc}")
        else:
            parsed.append((rel, tree))
    return parsed, errors


def _top_level_imports(tree: ast.AST) -> list[tuple[int, str]]:
    imports: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.extend((node.lineno, alias.name.split(".", 1)[0]) for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imports.append((node.lineno, node.module.split(".", 1)[0]))
    return imports


def discover_local_modules(repo_root: Path) -> set[str]:
    """Top-level Python module and package names authored inside the repository."""
    names: set[str] = set()
    for path in _iter_python_files(repo_root, (*STDLIB_SCAN_ROOTS, Path("scripts"))):
        names.add(path.stem)
        parent = path.parent
        if parent != repo_root and (parent / "__init__.py").is_file():
            names.add(parent.name)
        if parent.name == "lib":
            names.add("lib")
    return names


def non_stdlib_import_errors(
    repo_root: Path,
    roots: tuple[Path, ...] = STDLIB_SCAN_ROOTS,
    *,
    local_modules: set[str] | None = None,
) -> list[str]:
    """Return errors for any non-stdlib, non-local import under ``roots``."""
    allowed = sys.stdlib_module_names | (
        discover_local_modules(repo_root) if local_modules is None else local_modules
    )
    parsed, errors = _parsed_python_files(repo_root, roots)
    for rel, tree in parsed:
        errors.extend(
            f"{rel}:{lineno}: non-stdlib import '{top}'"
            for lineno, top in _top_level_imports(tree)
            if top not in allowed
        )
    return errors


def fixed_tmp_path_errors(
    repo_root: Path,
    roots: tuple[Path, ...] = TEMP_PATH_SCAN_ROOTS,
) -> list[str]:
    """Return errors for hardcoded fixed filenames under /tmp/ in runtime code."""
    parsed, errors = _parsed_python_files(repo_root, roots)
    for rel, tree in parsed:
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                match = FIXED_TMP_RE.search(node.value)
                if match is not None:
                    errors.append(
                        f"{rel}:{node.lineno}: hardcoded fixed /tmp path '{match.group(0).strip()}'"
                    )
    return errors


def _scan_synthetic_file(rel_path: str, source: str, scanner) -> list[str]:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        target = root / rel_path
        target.parent.mkdir(parents=True)
        target.write_text(source, encoding="utf-8")
        return scanner(root)


class ValidatePythonRuntimeContracts(unittest.TestCase):

    def test_synthetic_violations_are_rejected(self) -> None:
        self.assertEqual(
            _scan_synthetic_file(
                "speckit-pro/example.py",
                "import yaml\nfrom requests import get\n",
                non_stdlib_import_errors,
            ),
            [
                "speckit-pro/example.py:1: non-stdlib import 'yaml'",
                "speckit-pro/example.py:2: non-stdlib import 'requests'",
            ],
        )
        self.assertEqual(
            _scan_synthetic_file(
                "scripts/example.py",
                "BAD = '/tmp/shared-cache.json'\nOK = '/tmp'\n",
                fixed_tmp_path_errors,
            ),
            ["scripts/example.py:1: hardcoded fixed /tmp path '/tmp/shared-cache.json'"],
        )

    def test_repository_runtime_contracts_hold(self) -> None:
        import_errors = non_stdlib_import_errors(REPO_ROOT)
        with self.subTest(msg="no non-stdlib imports in shipped code or default suite"):
            self.assertEqual(import_errors, [], "\n".join(import_errors))
        tmp_errors = fixed_tmp_path_errors(REPO_ROOT)
        with self.subTest(msg="no hardcoded fixed /tmp paths in runtime code"):
            self.assertEqual(tmp_errors, [], "\n".join(tmp_errors))


def main() -> int:
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    return run_counted(suite, label="validate-python-runtime-contracts")


if __name__ == "__main__":
    raise SystemExit(main())
