#!/usr/bin/env python3
"""Repository agent-instruction hygiene: AGENTS.md scope, wrappers, and size budget."""

from __future__ import annotations

from pathlib import Path
import os
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parents[3]
LIB_DIR = REPO_ROOT / "tests" / "speckit-pro" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from test_result import run_counted

EXPECTED_AGENT_DIRS = (Path('.'), Path('speckit-pro'), Path('tests/speckit-pro'), Path('docs-site'))
REQUIRED_AGENT_DIRS = (Path('.'),)
COPILOT_POINTER = '# Copilot Instructions\n\nFollow the repository agent contract in `AGENTS.md`. Do not maintain separate\nCopilot-specific project rules here.\n'
AGENT_CONTEXT_BUDGET_BYTES = 6144
ROOT_AGENTS_MAX_LINES = 80
SKIP_DIR_NAMES = {'.git', '.mypy_cache', '.pytest_cache', '.specify', '.worktrees', 'dist', 'node_modules'}
SKIP_PREFIXES = (
    Path('.native-eval-output'),
    Path('docs-site/src/content/docs/reference'),
)
INSTRUCTION_NAMES = {'AGENTS.md', 'CLAUDE.md', 'GEMINI.md'}
FORBIDDEN_AGENT_PHRASES = (
    '<!-- SPECKIT START -->',
    '<!-- SPECKIT END -->',
    'Auto-generated from feature plans',
    '## Active Technologies',
    '## Recent Changes',
    '### Test Layers',
    'validate_codex_skills_SKILLS',
)

def _display(path: Path) -> str:
    text = path.as_posix()
    return '.' if text == '.' else text

def _is_skipped(rel_dir: Path) -> bool:
    return any((rel_dir == prefix or prefix in rel_dir.parents for prefix in SKIP_PREFIXES))

def find_instruction_files(repo_root: Path) -> dict[str, list[Path]]:
    files = {name: [] for name in INSTRUCTION_NAMES}
    for dirpath, dirnames, filenames in os.walk(repo_root):
        current = Path(dirpath)
        rel_dir = current.relative_to(repo_root)
        if _is_skipped(rel_dir):
            dirnames[:] = []
            continue
        dirnames[:] = [name for name in dirnames if name not in SKIP_DIR_NAMES]
        for filename in filenames:
            if filename in files:
                files[filename].append((current / filename).relative_to(repo_root))
    for matches in files.values():
        matches.sort()
    return files

def _read(repo_root: Path, rel_path: Path) -> str:
    return (repo_root / rel_path).read_text(encoding='utf-8')

def collect_errors(repo_root: Path) -> list[str]:
    errors: list[str] = []
    allowed_dirs = set(EXPECTED_AGENT_DIRS)
    required_dirs = set(REQUIRED_AGENT_DIRS)
    files = find_instruction_files(repo_root)
    agent_dirs = {path.parent for path in files['AGENTS.md']}
    missing_required = sorted(required_dirs - agent_dirs)
    unexpected_agents = sorted(agent_dirs - allowed_dirs)
    if missing_required:
        names = ', '.join(_display(path / 'AGENTS.md') for path in missing_required)
        errors.append(f'missing required AGENTS.md files: [{names}]')
    if unexpected_agents:
        names = ', '.join(_display(path / 'AGENTS.md') for path in unexpected_agents)
        errors.append(f'unexpected AGENTS.md files outside allowed scopes: [{names}]')
    for path in files['GEMINI.md']:
        errors.append(f'{_display(path)} must not exist: AGENTS.md is the only instruction file; Antigravity reads it directly')
    for path in files['CLAUDE.md']:
        errors.append(f'{_display(path)} must not exist: Claude Code reads AGENTS.md directly')
    total_bytes = 0
    for path in files['AGENTS.md']:
        text = _read(repo_root, path)
        total_bytes += len(text.encode('utf-8'))
        for phrase in FORBIDDEN_AGENT_PHRASES:
            if phrase in text:
                errors.append(f'{_display(path)} contains stale agent-context exhaust: {phrase}')
    root_agents = repo_root / 'AGENTS.md'
    if root_agents.is_file():
        line_count = len(_read(repo_root, Path('AGENTS.md')).splitlines())
        if line_count > ROOT_AGENTS_MAX_LINES:
            errors.append(f'AGENTS.md is {line_count} lines, above {ROOT_AGENTS_MAX_LINES}')
    if total_bytes > AGENT_CONTEXT_BUDGET_BYTES:
        errors.append(f'AGENTS.md context is {total_bytes} bytes, above {AGENT_CONTEXT_BUDGET_BYTES}')
    copilot = repo_root / '.github' / 'copilot-instructions.md'
    if not copilot.is_file():
        errors.append('missing .github/copilot-instructions.md')
    elif copilot.read_text(encoding='utf-8') != COPILOT_POINTER:
        errors.append('.github/copilot-instructions.md must only point to AGENTS.md')
    return errors

class ValidateAgentInstructions(unittest.TestCase):

    def test_agent_instruction_files_do_not_drift(self) -> None:
        errors = collect_errors(REPO_ROOT)
        with self.subTest(msg='agent instruction files follow the repository layout'):
            self.assertFalse(errors, '\n'.join(errors))


def main() -> int:
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    return run_counted(suite, label="validate-instruction-files", allow_live_specs=True)

if __name__ == "__main__":
    raise SystemExit(main())
