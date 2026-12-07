#!/usr/bin/env python3
"""Spec templates, the .specify extension payload, and the .process gitattributes scope."""

from __future__ import annotations

from pathlib import Path
import fnmatch
import json
import hashlib
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN_ROOT = REPO_ROOT / "speckit-pro"
LIB_DIR = REPO_ROOT / "tests" / "speckit-pro" / "lib"
for _import_root in (LIB_DIR, PLUGIN_ROOT):
    if str(_import_root) not in sys.path:
        sys.path.insert(0, str(_import_root))

from script_loader import load_script
from test_result import run_counted
from host_skill_views import host_skill_root

ROADMAP_TEMPLATE = PLUGIN_ROOT / 'skills/speckit-coach/templates/technical-roadmap-template.md'
SPEC_TEMPLATES = (REPO_ROOT / '.specify/presets/speckit-pro-reviewability/templates/spec-template.md',)
PRESET_PLAN_TEMPLATE = REPO_ROOT / '.specify/presets/speckit-pro-reviewability/templates/plan-template.md'
WORKFLOW_TEMPLATE = PLUGIN_ROOT / 'skills/speckit-coach/templates/workflow-template.md'
AUTOPILOT_SKILL_DIR = PLUGIN_ROOT / 'skills/speckit-autopilot'
SCAFFOLD_SKILL = PLUGIN_ROOT / 'skills/speckit-scaffold-spec/SKILL.md'

def _rel_repo(path: Path) -> str:
    return path.relative_to(REPO_ROOT).as_posix()

class ValidateSpecTemplates(unittest.TestCase):

    def test_core_spec_template_matches_its_upstream_install_manifest(self) -> None:
        manifest = json.loads((REPO_ROOT / '.specify/integrations/speckit.manifest.json').read_text(encoding='utf-8'))
        name = '.specify/templates/spec-template.md'
        self.assertEqual(hashlib.sha256((REPO_ROOT / name).read_bytes()).hexdigest(), manifest['files'][name])

    def test_003_technical_roadmap_template_reviewability_vocabulary(self) -> None:
        with self.subTest(msg='technical-roadmap-template.md: exists'):
            self.assertTrue(ROADMAP_TEMPLATE.is_file(), f'file not found: {ROADMAP_TEMPLATE}')
        content = ROADMAP_TEMPLATE.read_text(encoding='utf-8') if ROADMAP_TEMPLATE.is_file() else ''
        contains_checks = (('technical-roadmap-template.md: has Reviewability Contract section', '## Reviewability Contract'), ('technical-roadmap-template.md: advertises the production-LOC warn threshold', '400 reviewable production LOC'), ('technical-roadmap-template.md: advertises the production-LOC block threshold', '800 reviewable production LOC'), ('technical-roadmap-template.md: documents surface-count-as-warning rule', 'more than one primary surface is also a warning'), ('technical-roadmap-template.md: documents the typed exception pragma', 'Reviewability-Exception: <class>'), ('technical-roadmap-template.md: names the refactor exception class', 'refactor'), ('technical-roadmap-template.md: names the infra exception class', 'infra'), ('technical-roadmap-template.md: names the upgrade exception class', 'upgrade'))
        for name, needle in contains_checks:
            with self.subTest(msg=name):
                self.assertIn(needle, content)
        for klass in ('refactor', 'infra', 'upgrade'):
            with self.subTest(msg=f"technical-roadmap-template.md: no concrete '{klass}' exception pragma"):
                self.assertNotIn(f'Reviewability-Exception: {klass}', content)

    def test_003_technical_roadmap_template_workflow_links_point_under_process(self) -> None:
        # Scaffold writes each workflow to .process/ beside the roadmap, so a bare link breaks.
        content = ROADMAP_TEMPLATE.read_text(encoding='utf-8')
        targets = re.findall(r'\[SPEC-\d+-workflow\.md\]\(([^)]*)\)', content)
        self.assertEqual(4, len(targets), 'expected one workflow link per template spec row')
        for target in targets:
            with self.subTest(msg=f'technical-roadmap-template.md: workflow link {target} points under .process/'):
                self.assertRegex(target, r'^\.process/SPEC-\d+-workflow\.md$')

    def test_004_spec_templates_generated_exception_safety(self) -> None:
        for spec_template in SPEC_TEMPLATES:
            template_name = _rel_repo(spec_template)
            with self.subTest(msg=f'{template_name}: exists'):
                self.assertTrue(spec_template.is_file(), f'file not found: {spec_template}')
            if not spec_template.is_file():
                continue
            template_content = spec_template.read_text(encoding='utf-8')
            with self.subTest(msg=f'{template_name}: names accepted exception classes'):
                self.assertIn('refactor, infra, and upgrade', template_content)
            with self.subTest(msg=f'{template_name}: explains invalid generated/template provenance'):
                self.assertIn('generated templates', template_content)
            for klass in ('refactor', 'infra', 'upgrade'):
                with self.subTest(msg=f'{template_name}: no concrete {klass} exception pragma'):
                    self.assertNotIn(f'Reviewability-Exception: {klass}', template_content)

    def test_005_reviewability_preset_plan_template_declared_files_format(self) -> None:
        with self.subTest(msg='reviewability-preset plan-template.md: exists'):
            self.assertTrue(PRESET_PLAN_TEMPLATE.is_file(), f'file not found: {PRESET_PLAN_TEMPLATE}')
        if not PRESET_PLAN_TEMPLATE.is_file():
            return
        preset_plan_content = PRESET_PLAN_TEMPLATE.read_text(encoding='utf-8')
        checks = (('reviewability-preset plan-template.md: has Declared File Operations section', '## Declared File Operations'), ("reviewability-preset plan-template.md: teaches the '- NEW' list-marker format the parser requires", '- NEW '), ("reviewability-preset plan-template.md: teaches the '- MODIFIED' list-marker format the parser requires", '- MODIFIED '))
        for name, needle in checks:
            with self.subTest(msg=name):
                self.assertIn(needle, preset_plan_content)

def markdown_section(content: str, heading: str) -> str:
    """Return a section's text from its heading line to the next heading of equal or higher level."""
    level = len(heading) - len(heading.lstrip('#'))
    match = re.search(rf'^{re.escape(heading)}\s*$(.*?)(?=^#{{1,{level}}} |\Z)', content, re.M | re.S)
    return match.group(1) if match else ''

class ValidateOneClarifySession(unittest.TestCase):
    """Every SPEC runs one Clarify session of at most 5 questions (one planning path)."""

    def setUp(self) -> None:
        self.template = WORKFLOW_TEMPLATE.read_text(encoding='utf-8')
        self.clarify = markdown_section(self.template, '## Phase 2: Clarify')

    def assert_absent(self, text: str, pattern: str) -> None:
        match = re.search(pattern, text)
        self.assertIsNone(match, f'contradicting clarify text: {match.group(0) if match else ""}')

    def test_workflow_template_has_one_clarify_session(self) -> None:
        prompts = markdown_section(self.clarify, '### Clarify Prompts')
        self.assertEqual(1, prompts.count('/speckit-clarify'), 'the template carries exactly one clarify prompt')
        self.assertEqual(1, len(re.findall(r'^#### Session \d+', prompts, re.M)))
        results = markdown_section(self.clarify, '### Clarify Results')
        self.assertEqual(1, len(re.findall(r'^\| \d+ \|', results, re.M)), 'Clarify Results has one session row')

    def test_workflow_template_caps_the_session_at_five_questions(self) -> None:
        self.assertIn('at most 5 questions', self.clarify)

    def test_workflow_template_does_not_make_clarify_optional(self) -> None:
        overview = re.search(r'^\| Clarify \|.*$', self.template, re.M)
        self.assertIsNotNone(overview, 'Workflow Overview has a Clarify row')
        self.assert_absent(overview.group(0), r'(?i)optional')
        self.assert_absent(self.clarify, r'(?i)\bwhen to run:\*\*\s*when')

    def test_phase_reference_has_no_marker_gate_on_clarify(self) -> None:
        text = (AUTOPILOT_SKILL_DIR / 'references/phase-execution.md').read_text(encoding='utf-8')
        section = markdown_section(text, '### Phase 2: Clarify')
        self.assertTrue(section, 'the Phase 2 section is present')
        self.assert_absent(text, r'Phase 2: Clarify \(Conditional\)')
        self.assert_absent(text, r'(?i)only runs if G1')
        self.assert_absent(text, r'(?i)separate subagent for each clarify session')
        self.assertIn('one session', text.lower())

    def test_autopilot_skill_has_no_marker_gate_on_clarify(self) -> None:
        text = (AUTOPILOT_SKILL_DIR / 'SKILL.md').read_text(encoding='utf-8')
        gate_text = (AUTOPILOT_SKILL_DIR / 'references/gate-validation.md').read_text(encoding='utf-8')
        self.assert_absent(text, r'(?i)clarify still runs only when')
        self.assert_absent(text, r'(?i)Clarify and Checklist have multiple prompts')
        self.assert_absent(gate_text, r'(?i)skip clarify')
        self.assertNotRegex(gate_text, r'(?i)re-run clarify')
        self.assertIn('without dispatching another clarify session', gate_text.lower())

    def test_scaffold_seeds_one_clarify_session(self) -> None:
        text = SCAFFOLD_SKILL.read_text(encoding='utf-8')
        self.assert_absent(text, r'(?i)one focus per open\s+behavior area')
        self.assertIn('one clarify session', text.lower())

    def test_both_hosts_consolidate_older_clarify_prompts_before_dispatch(self) -> None:
        for host in ('claude', 'codex'):
            with self.subTest(host=host):
                root = host_skill_root(host) / 'speckit-autopilot'
                skill = (root / 'SKILL.md').read_text(encoding='utf-8')
                rule = markdown_section(skill, '### 4. Multi-prompt phases')
                self.assertRegex(rule, r'(?s)older workflows.*multiple Clarify prompts')
                self.assertRegex(rule, r'(?s)combine.*one prompt')
                self.assertRegex(rule, r'(?s)before creating.*task.*phase brief')
                phase = (root / 'references/phase-execution.md').read_text(encoding='utf-8')
                self.assertIn('Normalize Clarify through Rule 4 before reading phase prompts.', phase)

FROZEN_MARKER = "🧊 Frozen"
HEALTH_PROGRAM = "https://github.com/racecraft-lab/racecraft-plugins-public/issues/1038"
SPEC_ID = r"[A-Z][A-Z0-9]*-\d+[a-z]?"
CLOSED_STATUS = re.compile(r"^[^\w]*(?:complete(?:d)?|archived|retired|superseded|dropped|shipped)\b", re.I)


def roadmap_progress_statuses(content: str) -> list[tuple[str, str]]:
    """Read SPEC rows only within a progress table, including omitted cells."""
    # GFM permits optional outer pipes and fills omitted cells with empty values.
    rows = []
    status_column = None
    for line in content.splitlines():
        if not line.strip() or line.lstrip().startswith(("#", ">", "```", "~~~")):
            status_column = None
            continue
        cells = [cell.strip() for cell in re.split(r"(?<!\\)\|", line.strip().removeprefix("|"))]
        columns = [cell.casefold() for cell in cells]
        if columns[0] == "spec" and "status" in columns:
            status_column = columns.index("status")
        elif status_column is not None and re.fullmatch(SPEC_ID, cells[0]):
            rows.append((cells[0], cells[status_column] if len(cells) > status_column else ""))
    return rows


def roadmap_entry_statuses(content: str) -> list[tuple[str, str]]:
    """Read statuses from progress rows and SPEC sections without changing them."""
    rows = roadmap_progress_statuses(content)
    statuses = dict(rows)
    entries = list(rows)
    sections = re.findall(rf"^### ({SPEC_ID})\b([^\n]*)(.*?)(?=^#{{1,3}} |\Z)", content, re.M | re.S)
    for spec_id, heading, body in sections:
        status = re.search(r"^\*\*Status:\*\* (.+)$", body, re.M)
        entries.append((spec_id, status.group(1) if status else statuses.get(spec_id, heading.rsplit("·", 1)[-1].strip())))
    return entries


def roadmap_freeze_errors(content: str) -> list[str]:
    """Check every catalog entry, including headings outside a progress table."""
    entries = roadmap_entry_statuses(content)
    if not entries:
        return ["no roadmap SPEC entries found"]
    errors = []
    for spec_id, status in entries:
        if spec_id == "HRNS-015":
            if FROZEN_MARKER in status:
                errors.append("HRNS-015 must remain exempt")
        elif not CLOSED_STATUS.match(status) and FROZEN_MARKER not in status:
            errors.append(f"{spec_id}: open entry lacks {FROZEN_MARKER}")
    if any(FROZEN_MARKER in status for _, status in entries):
        if f"]({HEALTH_PROGRAM})" not in content:
            errors.append("freeze note must link the health program spec")
        if "EDA-001" not in content:
            errors.append("freeze note must name EDA-001")
    return errors


class ValidateRoadmapFreeze(unittest.TestCase):
    def setUp(self) -> None:
        self.content = (Path(__file__).parent / "fixtures/roadmap-freeze/catalog.txt").read_text(encoding="utf-8")

    def test_freeze_fixture_accepts_closed_entries_and_the_exemption(self) -> None:
        content = self.content
        self.assertEqual([], roadmap_freeze_errors(content))

    def test_freeze_fixture_rejects_unfrozen_progress_rows(self) -> None:
        content = self.content
        for status in ("Pending", "Ready", "In Progress", "In Review", "Blocked", "Unknown", ""):
            with self.subTest(status=status):
                unfrozen = content.replace("⏳ Pending · 🧊 Frozen", status)
                self.assertIn("TEST-001: open entry lacks 🧊 Frozen", roadmap_freeze_errors(unfrozen))

    def test_freeze_fixture_rejects_section_and_exemption_regressions(self) -> None:
        cases = (
            (self.content.replace("| HRNS-015", "TEST-006|New open work\n| HRNS-015", 1),
             "TEST-006: open entry lacks 🧊 Frozen"),
            (self.content.replace("| HRNS-015", "TEST-006|New\\|Complete\n| HRNS-015", 1),
             "TEST-006: open entry lacks 🧊 Frozen"),
            (self.content.replace("| HRNS-015", "| TEST-006 | New\\|Complete | Ready | - | Specify |\n| HRNS-015", 1),
             "TEST-006: open entry lacks 🧊 Frozen"),
            (self.content.replace("| HRNS-015", "|TEST-006|New open work|Ready|-|Specify|\n| HRNS-015", 1),
             "TEST-006: open entry lacks 🧊 Frozen"),
            (self.content.replace("| HRNS-015", "TEST-006|New open work|Ready|-|Specify\n| HRNS-015", 1),
             "TEST-006: open entry lacks 🧊 Frozen"),
            (self.content.replace("| HRNS-015", "|TEST-006|New open work|Ready\n| HRNS-015", 1),
             "TEST-006: open entry lacks 🧊 Frozen"),
            (self.content.replace("**Status:** 🧊 Frozen — previously Pending.", "**Status:** Pending."),
             "TEST-001: open entry lacks 🧊 Frozen"),
            (self.content + "\n### TEST-006: New open work\n\n**Status:** Ready\n",
             "TEST-006: open entry lacks 🧊 Frozen"),
            (self.content.replace("⏳ Ready", "⏳ Ready · 🧊 Frozen"),
             "HRNS-015 must remain exempt"),
        )
        for content, error in cases:
            with self.subTest(error=error):
                self.assertIn(error, roadmap_freeze_errors(content))

    def test_freeze_fixture_requires_the_health_program_link_and_eda_note(self) -> None:
        content = self.content
        for missing, error in ((HEALTH_PROGRAM, "freeze note must link the health program spec"),
                               ("EDA-001", "freeze note must name EDA-001")):
            with self.subTest(missing=missing):
                self.assertIn(error, roadmap_freeze_errors(content.replace(missing, "removed")))

    def test_freeze_check_rejects_an_empty_catalog(self) -> None:
        self.assertEqual(["no roadmap SPEC entries found"], roadmap_freeze_errors("# Empty roadmap\n"))

    def test_open_roadmap_specs_are_frozen(self) -> None:
        roadmaps = sorted((REPO_ROOT / "docs/ai/specs").rglob("*technical-roadmap.md"))
        self.assertTrue(roadmaps, "no technical roadmaps found")
        for roadmap in roadmaps:
            with self.subTest(roadmap=_rel_repo(roadmap)):
                self.assertEqual([], roadmap_freeze_errors(roadmap.read_text(encoding="utf-8")))

EXTENSIONS_ROOT = REPO_ROOT / '.specify' / 'extensions'
REGISTRY_PATH = EXTENSIONS_ROOT / '.registry'
HOOKS_PATH = REPO_ROOT / '.specify' / 'extensions.yml'
FILE_ENTRY = re.compile('^\\s+file:\\s+["\\\']?([^"\\\']+)["\\\']?\\s*$')
HOOK_COMMAND = re.compile('^\\s+command:\\s+([A-Za-z0-9_.-]+)\\s*$')

def load_registry() -> dict:
    return json.loads(REGISTRY_PATH.read_text(encoding='utf-8'))

def declared_files(extension_dir: Path) -> list[Path]:
    manifest = extension_dir / 'extension.yml'
    paths: list[Path] = []
    for line in manifest.read_text(encoding='utf-8').splitlines():
        match = FILE_ENTRY.match(line)
        if match is not None:
            paths.append(extension_dir / match.group(1))
    return paths

def claude_skill_path(command: str) -> Path:
    return REPO_ROOT / '.claude' / 'skills' / command.replace('.', '-') / 'SKILL.md'

class ValidateSpecifyExtensions(unittest.TestCase):

    def registered_extensions(self) -> dict | None:
        """The registry's extension records, or None (after failing a subtest) when unusable."""
        with self.subTest(msg='Spec Kit extension registry exists'):
            self.assertTrue(REGISTRY_PATH.is_file(), f'file not found: {REGISTRY_PATH}')
        with self.subTest(msg='Spec Kit extension hook configuration exists'):
            self.assertTrue(HOOKS_PATH.is_file(), f'file not found: {HOOKS_PATH}')
        if not REGISTRY_PATH.is_file() or not HOOKS_PATH.is_file():
            return None
        registry = load_registry()
        extensions = registry.get('extensions') if isinstance(registry, dict) else None
        with self.subTest(msg='Spec Kit extension registry has schema 1.0 and extension records'):
            self.assertEqual(registry.get('schema_version'), '1.0')
            self.assertIsInstance(extensions, dict)
        return extensions if isinstance(extensions, dict) else None

    def check_extension_payload(self, extension_id: str, record: dict) -> set[str]:
        """Check one enabled extension's files and Claude commands; return its commands."""
        extension_dir = EXTENSIONS_ROOT / extension_id
        with self.subTest(msg=f'enabled extension payload exists: {extension_id}'):
            self.assertTrue((extension_dir / 'extension.yml').is_file())
        if not (extension_dir / 'extension.yml').is_file():
            return set()
        for path in declared_files(extension_dir):
            with self.subTest(msg=f'declared extension file exists: {path.relative_to(REPO_ROOT)}'):
                self.assertTrue(path.is_file(), f'declared extension file not found: {path}')
        commands = record.get('registered_commands')
        claude_commands = commands.get('claude', []) if isinstance(commands, dict) else []
        registered = {command for command in claude_commands if isinstance(command, str)} if isinstance(claude_commands, list) else set()
        for command in sorted(registered):
            with self.subTest(msg=f'registered Claude extension command resolves: {command}'):
                self.assertTrue(claude_skill_path(command).is_file(), f'generated Claude skill not found for {command}: {claude_skill_path(command)}')
        return registered

    def check_verify_extension(self, extensions: dict) -> None:
        verify = extensions.get('verify')
        with self.subTest(msg='Verify extension is pinned to repaired v1.0.3 payload'):
            self.assertIsInstance(verify, dict)
            self.assertEqual(verify.get('version') if isinstance(verify, dict) else None, '1.0.3')
        verify_loader = EXTENSIONS_ROOT / 'verify' / 'scripts' / 'bash' / 'load-config.sh'
        with self.subTest(msg='Verify Bash loader retains its declared executable mode'):
            self.assertTrue(verify_loader.stat().st_mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH), f'declared executable is not executable: {verify_loader}')

    def test_extension_integrity(self) -> None:
        extensions = self.registered_extensions()
        if extensions is None:
            return
        registered_commands: set[str] = set()
        for extension_id, record in sorted(extensions.items()):
            if isinstance(record, dict) and record.get('enabled') is True:
                registered_commands |= self.check_extension_payload(extension_id, record)
        hook_commands = {match.group(1) for line in HOOKS_PATH.read_text(encoding='utf-8').splitlines() if (match := HOOK_COMMAND.match(line)) is not None}
        for command in sorted(hook_commands):
            with self.subTest(msg=f'configured extension hook resolves: {command}'):
                self.assertIn(command, registered_commands)
        self.check_verify_extension(extensions)


class ValidateSpeckitIntegrationIntegrity(unittest.TestCase):

    def test_speckit_integration_manifests_and_constitution_integrity(self) -> None:
        self.assertEqual([], speckit_integration_integrity_errors(REPO_ROOT))

    def test_speckit_integration_integrity_detects_missing_and_mutated_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            integrations = root / '.specify' / 'integrations'
            integrations.mkdir(parents=True)
            (root / '.specify' / 'integration.json').write_text(
                json.dumps({'installed_integrations': ['claude', 'codex']}),
                encoding='utf-8',
            )
            good_file = root / '.claude' / 'skills' / 'speckit-plan' / 'SKILL.md'
            good_file.parent.mkdir(parents=True)
            good_file.write_text('mutated\n', encoding='utf-8')
            (integrations / 'claude.manifest.json').write_text(
                json.dumps({'files': {'.claude/skills/speckit-plan/SKILL.md': '0' * 64}}),
                encoding='utf-8',
            )
            (integrations / 'codex.manifest.json').write_text(
                json.dumps({'files': {'.agents/skills/speckit-plan/SKILL.md': '0' * 64}}),
                encoding='utf-8',
            )
            (integrations / 'speckit.manifest.json').write_text(
                json.dumps({'files': {'.specify/templates/plan-template.md': '0' * 64}}),
                encoding='utf-8',
            )
            errors = speckit_integration_integrity_errors(root)
        joined = '\n'.join(errors)
        self.assertIn('.claude/skills/speckit-plan/SKILL.md', joined)
        self.assertIn('.agents/skills/speckit-plan/SKILL.md', joined)
        self.assertIn('.specify/memory/constitution.md', joined)


INTEGRATION_MANIFESTS = ('claude.manifest.json', 'codex.manifest.json', 'speckit.manifest.json')
REQUIRED_CORE_SPECKIT_SKILLS = (
    'speckit-analyze',
    'speckit-checklist',
    'speckit-clarify',
    'speckit-constitution',
    'speckit-converge',
    'speckit-implement',
    'speckit-plan',
    'speckit-specify',
    'speckit-tasks',
    'speckit-taskstoissues',
)
REQUIRED_MANIFEST_ENTRIES = {
    'claude.manifest.json': tuple(f'.claude/skills/{name}/SKILL.md' for name in REQUIRED_CORE_SPECKIT_SKILLS),
    'codex.manifest.json': tuple(f'.agents/skills/{name}/SKILL.md' for name in REQUIRED_CORE_SPECKIT_SKILLS),
    'speckit.manifest.json': (
        '.specify/.gitignore',
        '.specify/scripts/bash/check-prerequisites.sh',
        '.specify/scripts/bash/common.sh',
        '.specify/scripts/bash/create-new-feature.sh',
        '.specify/scripts/bash/resolve-template.sh',
        '.specify/scripts/bash/setup-plan.sh',
        '.specify/scripts/bash/setup-tasks.sh',
        '.specify/templates/checklist-template.md',
        '.specify/templates/constitution-template.md',
        '.specify/templates/plan-template.md',
        '.specify/templates/spec-template.md',
        '.specify/templates/tasks-template.md',
    ),
}


def _integration_state_errors(repo_root: Path) -> list[str]:
    integration_json = repo_root / '.specify' / 'integration.json'
    if not integration_json.is_file():
        return ['missing .specify/integration.json']
    try:
        state = json.loads(integration_json.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        return [f'unreadable .specify/integration.json: {exc}']
    installed = set(state.get('installed_integrations', [])) if isinstance(state, dict) else set()
    return [f'.specify/integration.json missing integration: {name}' for name in ('claude', 'codex') if name not in installed]


def _manifest_hash_errors(repo_root: Path, name: str) -> list[str]:
    manifest_path = repo_root / '.specify' / 'integrations' / name
    if not manifest_path.is_file():
        return [f'missing .specify/integrations/{name}']
    try:
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        return [f'unreadable .specify/integrations/{name}: {exc}']
    files = manifest.get('files') if isinstance(manifest, dict) else None
    if not isinstance(files, dict) or not files:
        return [f'.specify/integrations/{name} has empty or invalid files map']
    errors = [
        f'{name}: missing required manifest entry {req}'
        for req in REQUIRED_MANIFEST_ENTRIES.get(name, ())
        if req not in files
    ]
    for rel_path, expected_sha in sorted(files.items()):
        target = repo_root / rel_path
        if not target.is_file():
            errors.append(f'{name}: missing pinned file {rel_path}')
        elif hashlib.sha256(target.read_bytes()).hexdigest() != expected_sha:
            errors.append(f'{name}: SHA-256 mismatch for {rel_path}')
    return errors


def speckit_integration_integrity_errors(repo_root: Path) -> list[str]:
    """Verify Spec Kit integration manifests (SHA-256) and constitution exist intact."""
    errors = _integration_state_errors(repo_root)
    for name in INTEGRATION_MANIFESTS:
        errors.extend(_manifest_hash_errors(repo_root, name))
    constitution = repo_root / '.specify' / 'memory' / 'constitution.md'
    if not constitution.is_file() or not constitution.read_text(encoding='utf-8').strip():
        errors.append('missing or empty .specify/memory/constitution.md')
    return errors


GITATTRIBUTES = REPO_ROOT / '.gitattributes'
_WORKTREE_SKIP_PARTS = frozenset({'.git', '__pycache__', '.DS_Store'})
_GIT_ENV_STRIP = frozenset({'GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR', 'GIT_INDEX_FILE', 'GIT_CONFIG_GLOBAL', 'GIT_CONFIG_SYSTEM'})
_GENERATED_MERGE_OVERRIDE_CASES = (
    ('speckit-pro/codex-agents/*.toml merge=generated\nspeckit-pro/codex-agents/a.toml merge\n', 'speckit-pro/codex-agents/a.toml'),
    ('.claude-plugin/marketplace.json merge=generated\nmarketplace.json merge\n', '.claude-plugin/marketplace.json'),
    ('.claude-plugin/marketplace.json merge=generated\n.claude-plugin/marketplace.json !merge\n', '.claude-plugin/marketplace.json'),
    ('dist/** merge=generated\ndist/speckit-pro.tgz -merge\n', 'dist'),
    ('dist/** merge=generated\n"dist/speckit-pro.tgz" -merge\n', 'dist'),
    ('dist/** merge=generated\n[attr]nomerge -merge\ndist/speckit-pro.tgz nomerge\n', 'dist'),
    ('dist/** merge=generated\nspeckit-pro.tgz -merge\n', 'dist'),
    ('dist/** merge=generated\n*/speckit-pro.tgz -merge\n', 'dist'),
    ('dist/** merge=generated\n**/speckit-pro.tgz -merge\n', 'dist'),
    ('dist/** merge=generated\n**/speckit-pro.tgz -merge\ndist/speckit-pro.tgz merge=generated\ndist/*/speckit-pro.tgz merge=generated\n', 'dist'),
    ('dist/** merge=generated\n*.tgz binary\n', 'dist'),
)


def _is_regular_file(path: Path) -> bool:
    return path.is_file() and not path.is_symlink()


def _entry_gitattributes(repo_root: Path, raw_entry: str) -> list[Path]:
    target = repo_root / raw_entry.rstrip('/')
    candidates = [parent / '.gitattributes' for parent in target.parents if parent == repo_root or repo_root in parent.parents]
    if target.is_dir():
        candidates.extend(sorted(p for p in target.rglob('.gitattributes') if '.git' not in p.parts))
    return [path for path in candidates if _is_regular_file(path)]


def _gitattributes_files_for(repo_root: Path, check_paths: tuple[str, ...]) -> list[Path]:
    paths: list[Path] = []
    root_attr = repo_root / '.gitattributes'
    if _is_regular_file(root_attr):
        paths.append(root_attr)
    for raw_entry in check_paths:
        paths.extend(_entry_gitattributes(repo_root, raw_entry))
    return list(dict.fromkeys(paths))


def _parse_gitattributes_pattern(line: str) -> str | None:
    stripped = line.strip()
    if not stripped or stripped.startswith('#') or stripped.startswith('[attr]'):
        return None
    if stripped.startswith('"'):
        match = re.match(r'^"((?:\\.|[^"\\])*)"\s+\S', stripped)
        return re.sub(r'\\(.)', r'\1', match.group(1)) if match else None
    parts = stripped.split()
    return parts[0] if len(parts) >= 2 else None


def _rule_patterns_from_file(repo_root: Path, attr_file: Path) -> list[tuple[str, str]]:
    rel_dir = attr_file.parent.relative_to(repo_root).as_posix()
    patterns: list[tuple[str, str]] = []
    for line in attr_file.read_text(encoding='utf-8').splitlines():
        pattern = _parse_gitattributes_pattern(line)
        if pattern is not None:
            patterns.append((rel_dir, pattern))
    return patterns


def _instantiate_glob(segment: str) -> str:
    value = re.sub(r'\[[\^!][^\]]*\]', '_', segment)
    value = re.sub(r'\[(.)[^\]]*\]', r'\1', value)
    return value.replace('**', 'x').replace('*', 'x').replace('?', 'x')


def _starstar_witnesses(entry: str, entry_parts: list[str], pat_parts: list[str], deep_dir: str) -> list[str]:
    idx = pat_parts.index('**')
    if idx > len(entry_parts):
        return []
    if not all(fnmatch.fnmatchcase(entry_parts[i], pat_parts[i]) for i in range(idx)):
        return []
    tail = '/'.join(_instantiate_glob(p) for p in pat_parts[idx + 1:])
    if not tail:
        return [f'{entry}/__generated_probe__', f'{entry}/{deep_dir}/__generated_probe__']
    return [f'{entry}/{tail}', f'{entry}/__nested__/{tail}', f'{entry}/{deep_dir}/{tail}']


def _witness_paths_for_pattern(entry: str, rel_dir: str, raw_pattern: str, deep_dir: str) -> list[str]:
    pattern = raw_pattern.lstrip('/')
    if not pattern:
        return []
    scoped = pattern if rel_dir == '.' else f'{rel_dir}/{pattern}'
    if '/' not in pattern:
        base = entry if rel_dir == '.' or entry.startswith(rel_dir + '/') else rel_dir
        if base != entry and not base.startswith(entry + '/'):
            return []
        name = _instantiate_glob(pattern)
        return [f'{base}/{name}', f'{base}/__nested__/{name}', f'{base}/{deep_dir}/{name}']
    pat_parts = scoped.split('/')
    entry_parts = entry.split('/')
    if '**' in pat_parts:
        witnesses = _starstar_witnesses(entry, entry_parts, pat_parts, deep_dir)
        if witnesses:
            return witnesses
    prefix_len = len(entry_parts)
    if len(pat_parts) > prefix_len and all(fnmatch.fnmatchcase(entry_parts[i], pat_parts[i]) for i in range(prefix_len)):
        tail = '/'.join(_instantiate_glob(p) for p in pat_parts[prefix_len:])
        return [f'{entry}/{tail}']
    return []


def _dir_check_targets(repo_root: Path, entry: str, rule_patterns: list[tuple[str, str]]) -> list[tuple[str, str]]:
    full_path = repo_root / entry
    deep_depth = max((pat.count('/') for _, pat in rule_patterns), default=1) + 1
    deep_dir = '/'.join(['__d__'] * deep_depth)
    files = [
        (entry, child.relative_to(repo_root).as_posix())
        for child in sorted(full_path.rglob('*'))
        if child.is_file() and _WORKTREE_SKIP_PARTS.isdisjoint(child.parts)
    ]
    files.append((entry, f'{entry}/__generated_probe__'))
    files.append((entry, f'{entry}/__nested__/__generated_probe__'))
    files.append((entry, f'{entry}/{deep_dir}/__generated_probe__'))
    for rel_dir, pat in rule_patterns:
        for witness in _witness_paths_for_pattern(entry, rel_dir, pat, deep_dir):
            files.append((entry, witness))
    return files


def _expand_worktree_check_targets(
    repo_root: Path,
    check_paths: tuple[str, ...],
    rule_patterns: list[tuple[str, str]],
) -> list[tuple[str, str]]:
    """Map each CHECK_WORKTREE_PATHS entry to (owner_entry, candidate_relpath) pairs."""
    targets: list[tuple[str, str]] = []
    for raw_entry in check_paths:
        entry = raw_entry.rstrip('/')
        if (repo_root / entry).is_dir():
            targets.extend(_dir_check_targets(repo_root, entry, rule_patterns))
        else:
            targets.append((entry, entry))
    return targets


def _git_merge_attributes(repo_root: Path, attr_files: list[Path], rel_paths: list[str]) -> dict[str, str]:
    """Resolve effective `merge` attributes from checked-in .gitattributes only."""
    if not rel_paths:
        return {}
    stdin_payload = '\0'.join(rel_paths) + '\0'
    env = {k: v for k, v in os.environ.items() if k not in _GIT_ENV_STRIP}
    env['GIT_ATTR_NOSYSTEM'] = '1'
    with tempfile.TemporaryDirectory() as tmp:
        isolated = Path(tmp)
        subprocess.run(['git', 'init', '-q', '--template='], cwd=isolated, env=env, check=True)
        for src in attr_files:
            dst = isolated / src.relative_to(repo_root)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(src.read_bytes())
        completed = subprocess.run(
            ['git', '-c', 'core.attributesFile=', 'check-attr', '--stdin', '-z', 'merge'],
            cwd=isolated,
            env=env,
            input=stdin_payload.encode('utf-8'),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
    if completed.returncode != 0:
        detail = completed.stderr.decode('utf-8', errors='replace').strip()
        raise RuntimeError(f'git check-attr failed ({completed.returncode}): {detail}')
    tokens = completed.stdout.decode('utf-8', errors='replace').split('\0')
    return {tokens[idx]: tokens[idx + 2] for idx in range(0, len(tokens) - 2, 3)}


def missing_generated_merge_paths(repo_root: Path, check_paths: tuple[str, ...]) -> list[str]:
    """Return every entry in check_paths not fully covered by `merge=generated` in checked-in .gitattributes."""
    attr_files = _gitattributes_files_for(repo_root, check_paths)
    rule_patterns = [item for af in attr_files for item in _rule_patterns_from_file(repo_root, af)]
    targets = _expand_worktree_check_targets(repo_root, check_paths, rule_patterns)
    unique_paths = list(dict.fromkeys(candidate for _, candidate in targets))
    attrs = _git_merge_attributes(repo_root, attr_files, unique_paths)
    missing: list[str] = []
    seen: set[str] = set()
    for owner, candidate in targets:
        if attrs.get(candidate) != 'generated' and owner not in seen:
            missing.append(owner)
            seen.add(owner)
    return missing


def _verify_gitattributes_fixtures(case: unittest.TestCase) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_root = Path(tmp)
        subprocess.run(['git', 'init', '-q', '--template='], cwd=tmp_root, check=True)
        (tmp_root / 'dist').mkdir()
        (tmp_root / '.gitattributes').write_text('dist/** merge=generated\n', encoding='utf-8')
        case.assertEqual(missing_generated_merge_paths(tmp_root, ('dist', '.claude-plugin/marketplace.json')), ['.claude-plugin/marketplace.json'])
        # Overrides fail closed even when the matching artifact is absent on disk.
        for rules_text, target in _GENERATED_MERGE_OVERRIDE_CASES:
            (tmp_root / '.gitattributes').write_text(rules_text, encoding='utf-8')
            case.assertEqual(missing_generated_merge_paths(tmp_root, (target,)), [target])
        # Clone-local .git/info/attributes (even with GIT_DIR inherited) cannot mask a checked-in exact reset.
        info_attrs = tmp_root / '.git' / 'info' / 'attributes'
        info_attrs.parent.mkdir(parents=True, exist_ok=True)
        info_attrs.write_text('dist/speckit-pro.tgz merge=generated\n', encoding='utf-8')
        (tmp_root / '.gitattributes').write_text('dist/** merge=generated\ndist/speckit-pro.tgz -merge\n', encoding='utf-8')
        with mock.patch.dict(os.environ, {'GIT_DIR': str(tmp_root / '.git')}):
            case.assertEqual(missing_generated_merge_paths(tmp_root, ('dist',)), ['dist'])
        # A later file-level restore in .gitattributes restores coverage cleanly.
        (tmp_root / '.gitattributes').write_text('dist/** merge=generated\ndist/speckit-pro.tgz -merge\ndist/speckit-pro.tgz merge=generated\n', encoding='utf-8')
        case.assertEqual(missing_generated_merge_paths(tmp_root, ('dist',)), [])
        # A symlinked .gitattributes is ignored by Git and must not create false coverage.
        target_file = tmp_root / 'external.attrs'
        target_file.write_text('dist/** merge=generated\n', encoding='utf-8')
        (tmp_root / '.gitattributes').unlink()
        (tmp_root / '.gitattributes').symlink_to(target_file)
        case.assertEqual(missing_generated_merge_paths(tmp_root, ('dist',)), ['dist'])

def rules_scoped(text: str) -> bool:
    """Return True iff EVERY ``linguist-generated`` line is scoped to a
    ``.process/`` path segment. Mirrors the bash ``rules_scoped`` predicate: skip
    comment (``#``-leading) and blank lines; a ``linguist-generated`` line is
    scoped when it contains ``/.process/`` or starts with ``.process/`` (the bash
    ``*/.process/*|.process/*`` case), otherwise the file is broadened. A file
    with no ``linguist-generated`` lines is scoped (nothing to broaden)."""
    for line in text.splitlines():
        if line.startswith('#') or line == '':
            continue
        if 'linguist-generated' in line:
            if '/.process/' in line or line.startswith('.process/'):
                continue
            return False
    return True

class ValidateProcessGitattributes(unittest.TestCase):

    def test_gitattributes_scope(self) -> None:
        with self.subTest(msg='repo-root .gitattributes exists'):
            self.assertTrue(GITATTRIBUTES.is_file(), f'file not found: {GITATTRIBUTES}')
        if GITATTRIBUTES.is_file():
            content = GITATTRIBUTES.read_text(encoding='utf-8')
            with self.subTest(msg='at least one linguist-generated rule is present'):
                self.assertIn('linguist-generated', content, 'no linguist-generated rule found in repo-root .gitattributes')
            with self.subTest(msg='every linguist-generated rule is scoped to .process/'):
                self.assertTrue(rules_scoped(content), 'a linguist-generated rule is broadened beyond .process/ (could match a CONTRACT artifact)')
        with self.subTest(msg='scoped rule passes (SC-005 positive case)'):
            self.assertTrue(rules_scoped('**/.process/** linguist-generated=true\n'))
        with self.subTest(msg='broadened rule fails (SC-005 negative case)'):
            self.assertFalse(rules_scoped('**/* linguist-generated=true\n'))
        with self.subTest(msg='rule for a dir ending in .process (foo.process/) fails — not the .process/ dir'):
            self.assertFalse(rules_scoped('**/foo.process/** linguist-generated=true\n'))

    def test_generated_merge_driver_covers_refresh_worktree_paths(self) -> None:
        refresh = load_script('refresh_release_artifacts_for_gitattributes', REPO_ROOT / 'scripts/refresh-release-artifacts.py')
        missing = missing_generated_merge_paths(REPO_ROOT, tuple(refresh.CHECK_WORKTREE_PATHS))
        self.assertEqual(missing, [], f'missing merge=generated rules in .gitattributes: {missing}')
        _verify_gitattributes_fixtures(self)


def main() -> int:
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    return run_counted(suite, label="validate-spec-templates-and-extensions")


if __name__ == "__main__":
    raise SystemExit(main())
