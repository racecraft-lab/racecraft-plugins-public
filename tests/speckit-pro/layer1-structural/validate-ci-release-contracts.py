#!/usr/bin/env python3
"""Consolidated Layer 1 contracts owned by validate-ci-release-contracts.py."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal
import json
import posixpath
import re
import shlex
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN_ROOT = REPO_ROOT / "speckit-pro"
LIB_DIR = REPO_ROOT / "tests" / "speckit-pro" / "lib"
for _import_root in (LIB_DIR, PLUGIN_ROOT):
    if str(_import_root) not in sys.path:
        sys.path.insert(0, str(_import_root))

from speckit_pro_runner import spec_kit_pin
from speckit_pro_runner.helpers import read_only
from script_loader import load_script
from test_result import run_counted

CollectionKind = Literal['mapping', 'sequence']
BLOCK_SCALARS = {'|', '>', '|-', '>-', '|+', '>+'}

@dataclass(frozen=True)
class _Collection:
    indent: int
    kind: CollectionKind

@dataclass(frozen=True)
class _NestedValue:
    parent_indent: int
    kind: CollectionKind | None

def _split_mapping(text: str) -> tuple[str, str] | None:
    """Split a block mapping entry at a YAML-significant colon."""
    quote: str | None = None
    escaped = False
    flow: list[str] = []
    pairs = {']': '[', '}': '{'}
    for index, char in enumerate(text):
        if quote == '"':
            if escaped:
                escaped = False
            elif char == '\\':
                escaped = True
            elif char == quote:
                quote = None
            continue
        if quote == "'":
            if char == quote:
                if index + 1 < len(text) and text[index + 1] == quote:
                    continue
                quote = None
            continue
        if char in {'"', "'"}:
            quote = char
        elif char in '[{':
            flow.append(char)
        elif char in ']}':
            if not flow or flow.pop() != pairs[char]:
                return None
        elif char == ':' and (not flow) and (index + 1 == len(text) or text[index + 1].isspace()):
            return (text[:index], text[index + 1:])
    return None

def _strip_comment(text: str) -> str:
    quote: str | None = None
    escaped = False
    for index, char in enumerate(text):
        if quote == '"':
            if escaped:
                escaped = False
            elif char == '\\':
                escaped = True
            elif char == quote:
                quote = None
        elif quote == "'":
            if char == quote:
                if index + 1 < len(text) and text[index + 1] == quote:
                    continue
                quote = None
        elif char in {'"', "'"}:
            quote = char
        elif char == '#' and (index == 0 or text[index - 1].isspace()):
            return text[:index].rstrip()
    return text.rstrip()

def _scalar_sane(text: str) -> bool:
    """Reject unterminated quotes and flow collections in a scalar value."""
    text = _strip_comment(text)
    quote: str | None = None
    escaped = False
    flow: list[str] = []
    pairs = {']': '[', '}': '{'}
    for index, char in enumerate(text):
        if quote == '"':
            if escaped:
                escaped = False
            elif char == '\\':
                escaped = True
            elif char == quote:
                quote = None
            continue
        if quote == "'":
            if char == quote:
                if index + 1 < len(text) and text[index + 1] == quote:
                    continue
                quote = None
            continue
        if char in {'"', "'"}:
            quote = char
        elif char in '[{':
            flow.append(char)
        elif char in ']}':
            if not flow or flow.pop() != pairs[char]:
                return False
    return quote is None and (not flow) and (not escaped)

def yaml_syntax_sane(text: str) -> bool:
    """Check the indentation and scalar surface used by GitHub workflow YAML."""
    collections: list[_Collection] = []
    nested_value: _NestedValue | None = None
    block_parent_indent: int | None = None
    for raw_line in text.splitlines():
        if not raw_line.strip():
            continue
        leading = raw_line[:len(raw_line) - len(raw_line.lstrip(' \t'))]
        if '\t' in leading:
            return False
        indent = len(leading)
        if block_parent_indent is not None:
            if indent > block_parent_indent:
                continue
            block_parent_indent = None
        stripped = raw_line[indent:]
        if stripped.startswith('#'):
            continue
        if stripped in {'---', '...'}:
            if indent != 0:
                return False
            continue
        is_sequence = stripped == '-' or stripped.startswith('- ')
        line_kind: CollectionKind = 'sequence' if is_sequence else 'mapping'
        while collections and indent < collections[-1].indent:
            collections.pop()
        if not collections:
            if indent != 0 or line_kind != 'mapping':
                return False
            collections.append(_Collection(indent, line_kind))
        elif indent == collections[-1].indent:
            if line_kind != collections[-1].kind:
                return False
        else:
            if nested_value is None or nested_value.parent_indent != collections[-1].indent:
                return False
            if nested_value.kind is not None and line_kind != nested_value.kind:
                return False
            collections.append(_Collection(indent, line_kind))
        nested_value = None
        item = stripped[1:].lstrip() if is_sequence else stripped
        if is_sequence and (not item):
            nested_value = _NestedValue(indent, None)
            continue
        mapping = _split_mapping(item)
        if mapping is None:
            if not is_sequence or not _scalar_sane(item):
                return False
            continue
        key, value = mapping
        if not key.strip() or not _scalar_sane(value):
            return False
        scalar = _strip_comment(value).strip()
        if scalar in BLOCK_SCALARS:
            block_parent_indent = indent
        elif not scalar:
            nested_value = _NestedValue(indent, None)
        elif is_sequence:
            nested_value = _NestedValue(indent, 'mapping')
    return True
validate_pr_checks_sentinel_WORKFLOW_FILE = REPO_ROOT / '.github' / 'workflows' / 'pr-checks.yml'
PR_METADATA_WORKFLOW_FILE = REPO_ROOT / '.github' / 'workflows' / 'pr-metadata.yml'
MAIN_ARTIFACT_WORKFLOW_FILE = REPO_ROOT / '.github' / 'workflows' / 'main-artifact-check.yml'
SCORECARD_WORKFLOW_FILE = REPO_ROOT / '.github' / 'workflows' / 'scorecard.yml'
ACTIONLINT_HELPER_FILE = REPO_ROOT / 'scripts' / 'install-actionlint.py'
PINNED_ARCHIVE_HELPER_FILE = REPO_ROOT / 'scripts' / 'pinned_archive.py'
DOCS_CLASSIFIER_FILE = REPO_ROOT / 'scripts' / 'classify-docs-validation.py'
RESULTS_HELPER_FILE = REPO_ROOT / 'scripts' / 'check-pr-workflow-results.py'
MATRIX_HELPER_FILE = REPO_ROOT / 'scripts' / 'emit-plugin-matrix.py'
CONTAINER_WORKFLOW_FILE = REPO_ROOT / '.github' / 'workflows' / 'container-preflight.yml'
WINDOWS_PREFLIGHT_HELPER_FILE = REPO_ROOT / 'tests' / 'speckit-pro' / 'run-hosted-windows-preflight.py'
CONTAINER_DISPATCH_HELPER_FILE = REPO_ROOT / 'tests' / 'speckit-pro' / 'run-container-preflight.py'
INTERPRETER_PROBE_FILE = REPO_ROOT / 'tests' / 'speckit-pro' / 'lib' / 'preflight_interpreters.py'
WORKFLOWS_DIR = REPO_ROOT / '.github' / 'workflows'
validate_pr_checks_sentinel_CHECKOUT_PIN_RE = re.compile('uses: actions/checkout@[0-9a-f]{40}')
UPLOAD_ARTIFACT_PIN = 'actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9'
SETUP_PYTHON_PIN_RE = re.compile('actions/setup-python@[0-9a-f]{40}')
SETUP_PYTHON_COMMENTED_PIN_RE = re.compile('uses: actions/setup-python@[0-9a-f]{40} # v\\d+\\.\\d+\\.\\d+')
HOSTED_PYTHON_VERSION = 'HOSTED_PYTHON_VERSION: "3.13.14"'
CONTAINER_IMAGE_PIN = 'python:3.11.15-bookworm@sha256:b7ae8a4dcc0ab327e333c5e46a3eaa6c1b0ff585bed77e01cd6de4be1325837e'
CONTAINER_DISPATCH = 'run: import runpy; runpy.run_path("tests/speckit-pro/run-container-preflight.py", run_name="__main__")'
PR_CHECKS_EVENTS_LITERAL = '[opened, reopened, synchronize, ready_for_review]'
PR_CONCURRENCY_LINES = ('  group: ${{ github.workflow }}-${{ github.event.pull_request.number || github.run_id }}', "  cancel-in-progress: ${{ github.event_name == 'pull_request' }}")
UNIQUE_ARTIFACT_SUFFIX = '-${{ github.run_id }}-${{ github.run_attempt }}'
TITLE_LITERAL = "TITLE: ${{ github.event_name == 'workflow_dispatch' && fromJSON(steps.metadata.outputs.metadata).title || github.event.pull_request.title }}"
CONTENT_CHECKS: list[tuple[str, str, str, list[str]]] = [('metadata', 'absent', 'title validation does not carry the raw runner command', ['validate-pr-title-live.json', 'python3 -m speckit_pro_runner']), ('metadata', 'all', 'metadata jobs keep the required context names', ['validate-pr-title:', 'validate-release-note:', "'manual-validate-pr-title' || 'validate-pr-title'", "'manual-validate-release-note' || 'validate-release-note'"]), ('metadata', 'all', 'metadata supports dispatched release PR checks', ['workflow_dispatch:', 'run-name: "PR Metadata #', 'inputs.pr_number', 'pr_number:', 'run: python3 scripts/pr_metadata.py', 'pull-requests: read', "github.event_name == 'workflow_dispatch' || github.event.pull_request.draft == false"]), ('metadata', 'all', 'release-note validation receives PR text through env values', ['PR_TITLE: ', 'PR_BODY: ', 'PR_LABELS_JSON: ', 'run: python3 scripts/compose-release-notes.py --validate-pr']), ('workflow', 'absent', 'PR Checks no longer reports the metadata contexts', ['validate-pr-title:', 'validate-release-note:', 'pr_title:', 'inputs.pr_title']), ('workflow', 'all', 'workflow validation job is defined', ['validate-workflows:']), ('combined', 'all', 'workflow validation installs pinned actionlint', ['ACTIONLINT_VERSION: "1.7.12"', 'ACTIONLINT_SHA256: "8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8"', 'run: python3 scripts/install-actionlint.py install', 'https://github.com/rhysd/actionlint/releases/download/', 'verify_sha256(archive_path, pinned_sha256, label=archive.label)']), ('combined', 'all', 'workflow validation runs actionlint over all workflows', ['run: python3 scripts/install-actionlint.py run', 'workflows_directory.glob("*.yml")', 'shell=False']), ('combined', 'all', 'Python-gated plugin matrix is emitted', ['Emit Python-gated plugin matrix', 'run: python3 scripts/emit-plugin-matrix.py', 'ci_selection.select_checks(changed_files)']), ('workflow', 'all', 'workflow_dispatch trigger is defined', ['workflow_dispatch:']), ('workflow', 'all', 'dispatched PR checks identify the PR number', ['run-name: "PR Checks #', 'inputs.pr_number']), ('workflow', 'all', 'workflow_dispatch accepts PR check inputs', ['pr_number:', 'base_ref:']), ('workflow', 'all', 'detect supports dispatched release PR checks', ["github.event_name == 'workflow_dispatch' || github.event.pull_request.draft == false", "github.event_name == 'pull_request' && github.base_ref || inputs.base_ref"]), ('metadata', 'all', 'title validation supports dispatched release PR checks', ["github.event_name == 'workflow_dispatch' && fromJSON(steps.metadata.outputs.metadata).title || github.event.pull_request.title"]), ('workflow', 'all', 'sentinel depends on detect, test, artifact-consistency, and go jobs', ['needs: [detect, test, artifact-consistency, go]']), ('workflow', 'all', 'sentinel checks the go result', ['GO_RESULT: ${{ needs.go.result }}']), ('workflow', 'all', 'detect emits the Go module change flag from the base ref', ['go: ${{ steps.changed.outputs.run_go }}', 'run: python3 scripts/emit-plugin-matrix.py']), ('workflow', 'all', 'go job runs pinned setup-go and the Python Go wrapper', ['go:\n    name: "go (${{ matrix.os }})"', "if: needs.detect.result == 'success' && needs.detect.outputs.go == 'true'", 'uses: actions/setup-go@b7ad1dad31e06c5925ef5d2fc7ad053ef454303e # v7.0.0', 'go-version-file: typesafe-jev/go.mod', 'run: python3 scripts/check-go-module.py check']), ('combined', 'all', 'sentinel checks go_result for success or skipped', ['go_result not in {"success", "skipped"}']), ('workflow', 'all', 'sentinel checks the artifact-consistency result', ['ARTIFACT_RESULT: ${{ needs.artifact-consistency.result }}', 'run: python3 scripts/check-pr-workflow-results.py']), ('workflow', 'all', 'sentinel runs if: always()', ['if: always()']), ('workflow', 'all', 'sentinel has only checkout read permission', ['validate-plugins:', 'contents: read']), ('workflow', 'absent', 'latest jq job is deferred', ['test-latest-jq:', 'latest_jq_result']), ('workflow', 'all', 'test job dispatches runner toolchain gate', ['run-toolchain-preflight.json', 'PYTHONPATH="${PLUGIN}" python3 -m speckit_pro_runner']), ('workflow', 'absent', 'test job does not carry the raw CI-suite command or its environment', ['run-ci-suite.json', 'SPECKIT_SKIP_TOOLCHAIN_CHECK', 'GIT_CONFIG_GLOBAL', 'GIT_CONFIG_SYSTEM', 'GIT_CONFIG_NOSYSTEM']), ('workflow', 'all', 'docs validation dispatches runner toolchain preflight', ['Report docs toolchain', 'run-toolchain-preflight-docs.json']), ('workflow', 'absent', 'docs validation does not dispatch bash toolchain check', ['bash tests/speckit-pro/check-toolchain.sh --mode docs']), ('combined', 'all', 'sentinel checks detect_result for failure', ['DETECT_RESULT: ${{ needs.detect.result }}', 'detect_result in {"failure", "cancelled"}']), ('combined', 'all', 'sentinel checks test_result for success or skipped', ['TEST_RESULT: ${{ needs.test.result }}', 'test_result not in {"success", "skipped"}']), ('combined', 'all', 'sentinel exits 0 on success or skipped', ['Plugin tests passed or were skipped', 'artifact_result not in {"success", "skipped"}']), ('combined', 'all', 'sentinel exits 1 on detect failure', ['"failure"']), ('combined', 'all', 'sentinel exits 1 on detect cancellation', ['"cancelled"'])]
CONTAINER_JOBS = ('changes', 'linux-amd64-preflight', 'linux-arm64-preflight', 'windows-availability', 'windows-x64-smoke', 'windows-arm64-smoke', 'linux-amd64', 'linux-arm64')
LINUX_REQUESTS = ('run-toolchain-preflight.json', 'run-ci-suite.json', 'repository-bash-confinement/requests/repo-bash-confinement.json', 'installed-plugin-release/requests/runner-invocation.json', 'installed-plugin-release/requests/active-runtime-guard.json', 'installed-plugin-release/requests/payload-completeness.json', 'installed-plugin-release/requests/release-readiness.json')
EXPECTED_PERMISSIONS = {'changes': 'contents: read', 'linux-amd64-preflight': 'contents: read', 'linux-arm64-preflight': 'contents: read', 'windows-availability': 'contents: read', 'windows-x64-smoke': 'contents: read', 'windows-arm64-smoke': 'contents: read', 'linux-amd64': 'contents: read', 'linux-arm64': 'contents: read'}
EXPECTED_UPLOAD_COUNTS = {'changes': 1, 'linux-amd64-preflight': 1, 'linux-arm64-preflight': 1, 'windows-availability': 2, 'windows-x64-smoke': 1, 'windows-arm64-smoke': 1, 'linux-amd64': 1, 'linux-arm64': 1}

def _job_block(content: str, job_id: str) -> str:
    match = re.search(f'(?ms)^  {re.escape(job_id)}:\\n(?P<body>.*?)(?=^  [A-Za-z0-9_-]+:\\n|\\Z)', content)
    return match.group('body') if match else ''

def _job_permissions(content: str, job_id: str) -> dict[str, str]:
    block = re.search('(?m)^    permissions:\\n(?P<body>(?:      [^\\n]*\\n)+)', _job_block(content, job_id))
    if block is None:
        return {}
    return dict(re.findall('(?m)^      ([a-z-]+):\\s*(read|write|none)\\s*$', block.group('body')))

def _yaml_valid(path: Path) -> bool:
    return yaml_syntax_sane(path.read_text(encoding='utf-8'))

def _load_shipped_sentinel():
    """Import the shipped container preflight so the sentinel truth table reads its real predicate."""
    path = REPO_ROOT / 'tests' / 'speckit-pro' / 'run-container-preflight.py'
    module = load_script('run_container_preflight_sentinel', path)
    return module._required_sentinel_passes

_required_sentinel_passes = _load_shipped_sentinel()

def uses_shared_changed_files(docs_content: str) -> bool:
    """The docs classifier delegates to the shared helper, which runs the argv-array git diff."""
    shared = (REPO_ROOT / 'scripts' / 'changed_files.py').read_text(encoding='utf-8')
    return '_changed_files.changed_files_for_base(base_ref' in docs_content and '["git", "diff", "--name-only", f"origin/{base_ref}...HEAD"]' in shared

def _workflow_structure(text: str) -> str:
    """Keep structural lines, never comments or block-scalar contents."""
    lines = []
    scalar_indent: int | None = None
    for raw_line in text.splitlines():
        indent = len(raw_line) - len(raw_line.lstrip())
        if scalar_indent is not None and indent > scalar_indent:
            continue
        line = _strip_comment(raw_line)
        if not line.strip():
            continue
        scalar_indent = None
        lines.append(line)
        item = line.lstrip()
        mapping = _split_mapping(item.removeprefix('- '))
        if mapping and re.fullmatch(r'[|>][1-9+-]*', mapping[1].strip()):
            scalar_indent = indent + (2 if item.startswith('- ') else 0)
    return '\n'.join(lines)

def _unique_workflow_block(text: str, header: str, indent: int) -> str:
    """Select a canonical block in its parent, rejecting duplicates or aliases."""
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if line == ' ' * indent + header]
    if len(starts) != 1:
        return ''
    start = starts[0]
    end = next((i for i in range(start + 1, len(lines))
                if len(lines[i]) - len(lines[i].lstrip()) <= indent), len(lines))
    return '\n'.join(lines[start:end])

def _workflow_mapping_keys(text: str, indent: int) -> list[str]:
    """Canonical keys only: quoted keys, merges and aliases fail the contract."""
    keys = []
    for line in text.splitlines():
        if len(line) - len(line.lstrip()) == indent:
            mapping = _split_mapping(line.strip())
            keys.append(mapping[0] if mapping else '')
    return keys

def _required_workflow_step(text: str, job: str, name: str) -> str:
    """Read only a real named step under jobs.<job>.steps in the pinned layout."""
    structure = _workflow_structure(text)
    root_keys = _workflow_mapping_keys(structure, 0)
    allowed_root = {'name', 'run-name', 'on', 'permissions', 'concurrency', 'jobs'}
    if not set(root_keys) <= allowed_root or len(root_keys) != len(set(root_keys)):
        return ''
    jobs = _unique_workflow_block(structure, 'jobs:', 0)
    job_block = _unique_workflow_block(jobs, job + ':', 2)
    job_keys = _workflow_mapping_keys(job_block, 4)
    allowed_job = {'name', 'runs-on', 'timeout-minutes', 'if', 'permissions', 'steps'}
    if job == 'test':
        allowed_job |= {'needs', 'strategy'}
        if _scalar_values(job_block, 'needs', 4) != ['[detect]']:
            return ''
    if set(job_keys) != allowed_job or len(job_keys) != len(allowed_job):
        return ''
    conditions = {
        'test': "needs.detect.result == 'success' && needs.detect.outputs.plugins != '[]'",
        'validate-pr-title': "github.event_name == 'workflow_dispatch' || github.event.pull_request.draft == false",
    }
    if _scalar_values(job_block, 'if', 4) != [conditions[job]]:
        return ''
    steps = _unique_workflow_block(job_block, 'steps:', 4)
    return _unique_workflow_block(steps, '- name: ' + name, 6)

class WorkflowMutationCase(unittest.TestCase):
    """Exercise the actual sentinel with contributor-controlled workflow text."""

    def assert_sentinel_rejects(
        self, source: str, replacement: str,
        changes: tuple[tuple[str, str], ...] = (),
    ) -> None:
        paths = {
            'workflow': validate_pr_checks_sentinel_WORKFLOW_FILE,
            'metadata': PR_METADATA_WORKFLOW_FILE,
        }
        commands = {
            'workflow': 'python3 scripts/run-ci-suite.py',
            'metadata': 'python3 scripts/check-pr-title.py "$TITLE"',
        }
        content = paths[source].read_text(encoding='utf-8')
        if source == 'metadata' and '\n        if:' in replacement:
            content = content.replace(
                "        if: github.event_name != 'workflow_dispatch' || fromJSON(steps.metadata.outputs.metadata).draft == false\n",
                '', 1)
        original = '        run: ' + commands[source]
        self.assertEqual(1, content.count(original))
        mutated = content.replace(original, replacement)
        for old, new in changes:
            self.assertIn(old, mutated)
            mutated = mutated.replace(old, new, 1)
        self.assertTrue(yaml_syntax_sane(mutated), 'probe must remain sane YAML')
        with tempfile.TemporaryDirectory() as temporary:
            workflow = Path(temporary) / paths[source].name
            workflow.write_text(mutated, encoding='utf-8')
            constant = ('validate_pr_checks_sentinel_WORKFLOW_FILE'
                        if source == 'workflow' else 'PR_METADATA_WORKFLOW_FILE')
            with patch.dict(globals(), {constant: workflow}):
                result = unittest.TestResult()
                ValidatePrChecksSentinel('test_sentinel').run(result)
            self.assertFalse(result.errors, result.errors)
            self.assertFalse(result.wasSuccessful(), 'sentinel accepted a disabled gate')

class ValidateExecutableWorkflowContracts(WorkflowMutationCase):
    def test_suite_command_only_in_comment_is_rejected(self) -> None:
        self.assert_sentinel_rejects('workflow',
            "        run: python3 -c 'pass'\n"
            '        # run: python3 scripts/run-ci-suite.py')

    def test_suite_command_only_in_unused_env_is_rejected(self) -> None:
        self.assert_sentinel_rejects('workflow',
            "        run: python3 -c 'pass'\n"
            '        env: {UNUSED: "run: python3 scripts/run-ci-suite.py"}')

    def test_title_command_only_in_comment_is_rejected(self) -> None:
        self.assert_sentinel_rejects('metadata',
            "        run: python3 -c 'pass'\n"
            '        # run: python3 scripts/check-pr-title.py "$TITLE"')

    def test_title_command_only_in_unused_env_is_rejected(self) -> None:
        self.assert_sentinel_rejects('metadata',
            '          UNUSED: \'run: python3 scripts/check-pr-title.py "$TITLE"\'\n'
            "        run: python3 -c 'pass'")

    def test_inert_and_disabled_step_variants_are_rejected(self) -> None:
        commands = {
            'workflow': ('Run test suite', 'python3 scripts/run-ci-suite.py'),
            'metadata': ('Check PR title', 'python3 scripts/check-pr-title.py "$TITLE"'),
        }
        for source, (name, command) in commands.items():
            variants = {
                'inline comment': f"        run: python3 -c 'pass' # run: {command}",
                'step name': f"        run: python3 -c 'pass'\n      - name: 'run: {command}'\n        run: python3 -c 'pass'",
                'block scalar env': (f'          UNUSED: |\n            run: {command}\n'
                                     "        run: python3 -c 'pass'" if source == 'metadata' else
                                     f"        run: python3 -c 'pass'\n        env:\n          UNUSED: |\n            run: {command}"),
                'other job': f"        run: python3 -c 'pass'\n  unrelated:\n    runs-on: ubuntu-latest\n    steps:\n      - name: {name}\n        run: {command}",
                'skipped step': f'        run: {command}\n        if: false',
                'ignored failure': f'        run: {command}\n        continue-on-error: true',
                'custom shell': f'        run: {command}\n        shell: python',
                'different directory': f'        run: {command}\n        working-directory: unrelated',
                'duplicate run': f"        run: {command}\n        run: python3 -c 'pass'",
                'command suffix': f'        run: {command} extra',
            }
            for variant, replacement in variants.items():
                with self.subTest(source=source, variant=variant):
                    self.assert_sentinel_rejects(source, replacement)

class ValidateInheritedWorkflowContracts(WorkflowMutationCase):
    def test_suite_dependency_changes_are_rejected(self) -> None:
        header = _job_block(
            validate_pr_checks_sentinel_WORKFLOW_FILE.read_text(encoding='utf-8'),
            'test').split('    steps:', 1)[0]
        for needs in ('[go]', '[detect, go]'):
            with self.subTest(needs=needs):
                self.assert_sentinel_rejects('workflow',
                    '        run: python3 scripts/run-ci-suite.py',
                    ((header, header.replace('needs: [detect]', 'needs: ' + needs)),))

    def test_inherited_execution_controls_are_rejected(self) -> None:
        cases = (
            ('workflow', validate_pr_checks_sentinel_WORKFLOW_FILE, 'test',
             'python3 scripts/run-ci-suite.py',
             "needs.detect.result == 'success' && needs.detect.outputs.plugins != '[]'"),
            ('metadata', PR_METADATA_WORKFLOW_FILE, 'validate-pr-title',
             'python3 scripts/check-pr-title.py "$TITLE"',
             "github.event_name == 'workflow_dispatch' || github.event.pull_request.draft == false"),
        )
        for source, path, job, command, condition in cases:
            header = _job_block(path.read_text(encoding='utf-8'), job).split('    steps:', 1)[0]
            variants = {
                'workflow shell default': ('jobs:',
                    'defaults:\n  "run":\n    shell: python3 -c pass {0}\njobs:'),
                'job shell default': ('  ' + job + ':',
                    '  ' + job + ':\n    defaults:\n      "run":\n        shell: python3 -c pass {0}'),
                'job skipped': (header, header.replace('    if: ' + condition, '    if: false')),
                'job failure ignored': ('  ' + job + ':',
                    '  ' + job + ':\n    continue-on-error: true'),
            }
            for variant, change in variants.items():
                with self.subTest(source=source, variant=variant):
                    self.assert_sentinel_rejects(source, '        run: ' + command, (change,))

class ValidateReducedPrChecks(unittest.TestCase):
    def test_reduced_checks_remain_executable_in_detect(self) -> None:
        content = validate_pr_checks_sentinel_WORKFLOW_FILE.read_text(encoding="utf-8")
        with self.subTest(msg='reduced repository checks execute inside the sentinel dependency'):
            self.assertEqual(
                "      - name: Run repository checks\n"
                "        if: steps.changed.outputs.repository_checks == 'true'\n"
                "        run: python3 scripts/emit-plugin-matrix.py --repository-checks",
                _unique_workflow_block(
                    _unique_workflow_block(_workflow_structure(_job_block(content, 'detect')), 'steps:', 4),
                    '- name: Run repository checks', 6))
            detect = _job_block(content, 'detect')
            self.assertIn('BASE_REF: ${{ github.event_name', detect)
            self.assertIn('fetch-depth: 0', detect)
            self.assertNotIn('continue-on-error:', detect)

class ValidatePrChecksSentinel(unittest.TestCase):

    def test_sentinel(self) -> None:
        with self.subTest(msg='pr-checks.yml exists'):
            self.assertTrue(validate_pr_checks_sentinel_WORKFLOW_FILE.is_file(), f'file not found: {validate_pr_checks_sentinel_WORKFLOW_FILE}')
        content = validate_pr_checks_sentinel_WORKFLOW_FILE.read_text(encoding='utf-8') if validate_pr_checks_sentinel_WORKFLOW_FILE.is_file() else ''
        helper_files = (ACTIONLINT_HELPER_FILE, PINNED_ARCHIVE_HELPER_FILE, DOCS_CLASSIFIER_FILE, RESULTS_HELPER_FILE, MATRIX_HELPER_FILE)
        helper_contents = {path: path.read_text(encoding='utf-8') if path.is_file() else '' for path in helper_files}
        metadata_content = PR_METADATA_WORKFLOW_FILE.read_text(encoding='utf-8') if PR_METADATA_WORKFLOW_FILE.is_file() else ''
        sources = {'workflow': content, 'metadata': metadata_content, 'combined': '\n'.join((content, *helper_contents.values()))}
        with self.subTest(msg='pr-metadata.yml exists'):
            self.assertTrue(PR_METADATA_WORKFLOW_FILE.is_file(), f'file not found: {PR_METADATA_WORKFLOW_FILE}')
        with self.subTest(msg='suite entry point is the executable test-job step'):
            self.assertEqual(
                '      - name: Run test suite\n'
                '        run: python3 scripts/run-ci-suite.py',
                _required_workflow_step(content, 'test', 'Run test suite'))
        with self.subTest(msg='title entry point executes with the live title'):
            self.assertEqual(
                '      - name: Check PR title\n'
                "        if: github.event_name != 'workflow_dispatch' || fromJSON(steps.metadata.outputs.metadata).draft == false\n"
                '        env:\n'
                '          ' + TITLE_LITERAL + '\n'
                '        run: python3 scripts/check-pr-title.py "$TITLE"',
                _required_workflow_step(metadata_content, 'validate-pr-title', 'Check PR title'))
        with self.subTest(msg='validate-plugins job is defined'):
            self.assertIn('validate-plugins:', content)
        with self.subTest(msg='validate-plugins has name: validate-plugins'):
            self.assertIn('name: validate-plugins', content)
        with self.subTest(msg='history-sensitive plugin tests checkout repository history'):
            self.assertIn('fetch-depth: 0', _job_block(content, 'test'), 'expected history-sensitive plugin tests to checkout repository history')
        with self.subTest(msg='plugin tests run on the pinned Python 3.11 floor'):
            test_block = _job_block(content, 'test')
            self.assertRegex(test_block, SETUP_PYTHON_COMMENTED_PIN_RE)
            self.assertIn('python-version: "3.11"', test_block)
            self.assertLess(test_block.index('actions/setup-python@'), test_block.index('run-toolchain-preflight.json'))
        with self.subTest(msg='PR workflow checkouts never persist credentials'):
            for workflow_content in (content, metadata_content):
                checkouts = re.findall('(?m)^        uses: actions/checkout@[^\\n]*\\n(?:        with:\\n(?:          [^\\n]*\\n)+)?', workflow_content)
                self.assertTrue(checkouts)
                for checkout in checkouts:
                    self.assertIn('persist-credentials: false', checkout)
        with self.subTest(msg='every workflow pins third-party actions to a full commit SHA'):
            unpinned = []
            for workflow_path in sorted(WORKFLOWS_DIR.glob('*.yml')):
                for reference in re.findall('(?m)^\\s*(?:-\\s+)?uses:\\s*([^\\s#]+)', workflow_path.read_text(encoding='utf-8')):
                    if not reference.startswith('./') and re.search('@[0-9a-f]{40}$', reference) is None:
                        unpinned.append(f'{workflow_path.name}: {reference}')
            self.assertEqual([], unpinned, f'unpinned action references: {unpinned}')
            self.assertIsNone(re.search('@[0-9a-f]{40}$', 'actions/upload-artifact@v7'))
        with self.subTest(msg='python-lint runs pinned ruff F, B, and BLE rules as a dev-only tool'):
            lint_block = _job_block(content, 'python-lint')
            self.assertIn('name: python-lint', lint_block)
            self.assertRegex(lint_block, SETUP_PYTHON_COMMENTED_PIN_RE)
            self.assertIn('run: python3 scripts/run-python-lint.py install ruff\n', lint_block)
            self.assertIn('run: python3 scripts/run-python-lint.py run ruff', lint_block)
            ruff_config = (REPO_ROOT / 'ruff.toml').read_text(encoding='utf-8') if (REPO_ROOT / 'ruff.toml').is_file() else ''
            self.assertIn('[lint]\nselect = ["F", "B", "BLE"]', ruff_config)
        with self.subTest(msg='mypy-ratchet checks a non-empty allowlist and stays out of the sentinel'):
            mypy_block = _job_block(content, 'mypy-ratchet')
            self.assertIn('run: python3 scripts/run-python-lint.py install mypy\n', mypy_block)
            self.assertIn('run: python3 scripts/run-python-lint.py run mypy\n', mypy_block)
            mypy_config = (REPO_ROOT / 'mypy.ini').read_text(encoding='utf-8') if (REPO_ROOT / 'mypy.ini').is_file() else ''
            allowlist = re.findall('(?m)^    (\\S+\\.py),?$', mypy_config)
            self.assertTrue(allowlist, 'mypy.ini files allowlist is empty')
            self.assertEqual([], [path for path in allowlist if not (REPO_ROOT / path).is_file()])
            self.assertIn('follow_imports = silent', mypy_config)
            self.assertNotIn('mypy-ratchet', _job_block(content, 'validate-plugins'))
        with self.subTest(msg='every new runner helper module is registered in mypy.ini'):
            legacy_unchecked_helpers = frozenset(
                {
                    'speckit-pro/speckit_pro_runner/helpers/codex_capabilities.py',
                    'speckit-pro/speckit_pro_runner/helpers/install.py',
                    'speckit-pro/speckit_pro_runner/helpers/mutation.py',
                    'speckit-pro/speckit_pro_runner/helpers/pr_emission.py',
                    'speckit-pro/speckit_pro_runner/helpers/pr_packet.py',
                    'speckit-pro/speckit_pro_runner/helpers/read_only.py',
                    'speckit-pro/speckit_pro_runner/helpers/registry.py',
                    'speckit-pro/speckit_pro_runner/helpers/route_policy.py',
                }
            )
            helper_modules = {
                path.relative_to(REPO_ROOT).as_posix()
                for path in (REPO_ROOT / 'speckit-pro/speckit_pro_runner/helpers').glob('*.py')
            }
            allowlist_set = set(allowlist)
            unregistered = sorted(helper_modules - allowlist_set - legacy_unchecked_helpers)
            self.assertEqual(
                [],
                unregistered,
                f'new runner helpers must be added to mypy.ini: {unregistered}',
            )
            already_checked = sorted(legacy_unchecked_helpers & allowlist_set)
            self.assertEqual(
                [],
                already_checked,
                f'remove typed helpers from legacy_unchecked_helpers once added to mypy.ini: {already_checked}',
            )
        with self.subTest(msg='main pushes rerun the generated-artifact drift check'):
            main_check = MAIN_ARTIFACT_WORKFLOW_FILE.read_text(encoding='utf-8') if MAIN_ARTIFACT_WORKFLOW_FILE.is_file() else ''
            self.assertIn('  push:\n    branches: [main]\n', main_check)
            self.assertNotIn('pull_request', main_check)
            self.assertRegex(main_check, '(?m)^permissions:\\s*\\{\\}\\s*$')
            self.assertEqual({'contents': 'read'}, _job_permissions(main_check, 'main-artifact-consistency'))
            self.assertIn('timeout-minutes:', main_check)
            self.assertIn('persist-credentials: false', main_check)
            self.assertIn('run: PYTHONDONTWRITEBYTECODE=1 python3 scripts/refresh-release-artifacts.py --check', main_check)
        with self.subTest(msg='Scorecard publishes from a read-only, approved-actions workflow'):
            scorecard = SCORECARD_WORKFLOW_FILE.read_text(encoding='utf-8') if SCORECARD_WORKFLOW_FILE.is_file() else ''
            self.assertRegex(scorecard, '(?m)^permissions: read-all$')
            self.assertEqual({'security-events': 'write', 'id-token': 'write'}, _job_permissions(scorecard, 'analysis'))
            self.assertNotRegex(scorecard, '(?m)^(?:env|defaults):')
            self.assertNotRegex(scorecard, '(?m)^\\s+(?:run|env|defaults|container|services):')
            used = re.findall('(?m)^\\s*(?:-\\s+)?uses:\\s*([^@\\s]+)@', scorecard)
            self.assertEqual(['actions/checkout', 'ossf/scorecard-action', 'github/codeql-action/upload-sarif'], used)
            self.assertIn('results_format: sarif', scorecard)
            self.assertIn('sarif_file: results.sarif', scorecard)
        for source, kind, name, needles in CONTENT_CHECKS:
            with self.subTest(msg=name):
                selected_content = sources[source]
                if kind == 'all':
                    missing = [n for n in needles if n not in selected_content]
                    self.assertEqual([], missing, f'missing expected content: {missing}')
                else:
                    present = [n for n in needles if n in selected_content]
                    self.assertEqual([], present, f'unexpected content present: {present}')
        with self.subTest(msg='all GitHub workflow files are valid YAML'):
            valid_nested_step = 'name: Valid\njobs:\n  probe:\n    runs-on: ubuntu-latest\n    steps:\n      - name: Probe\n        run: echo valid\n'
            under_indented_step = 'name: Invalid\njobs:\n  probe:\n    runs-on: ubuntu-latest\n    steps:\n      - name: Probe\n      run: echo invalid\n'
            malformed = 'name: Invalid\njobs:\n  probe:\n    runs-on: [ubuntu-latest\n'
            self.assertTrue(yaml_syntax_sane(valid_nested_step), 'stdlib YAML sanity check rejected a valid nested workflow step')
            self.assertFalse(yaml_syntax_sane(under_indented_step), 'stdlib YAML sanity check accepted an under-indented step child')
            self.assertFalse(yaml_syntax_sane(malformed), 'stdlib YAML sanity check accepted an unterminated flow sequence')
            failures = [p.name for p in sorted(WORKFLOWS_DIR.glob('*.yml')) if not _yaml_valid(p)]
            self.assertEqual([], failures, f'GitHub workflow YAML syntax validation failed for: {failures}')
            missing_helpers = [str(path.relative_to(REPO_ROOT)) for path in helper_files if not path.is_file()]
            self.assertEqual([], missing_helpers, f'PR Checks helper files are missing: {missing_helpers}')
            for path, helper_content in helper_contents.items():
                compile(helper_content, str(path), 'exec')
                self.assertNotIn('shell=True', helper_content)
            self.assertIn('run: PYTHONDONTWRITEBYTECODE=1 python3 scripts/refresh-release-artifacts.py --check', content)
            self.assertIn('run: python3 scripts/classify-docs-validation.py', content)
            self.assertNotRegex(content, '(?m)^\\s*run:\\s*[|>]\\s*$')
            self.assertNotRegex(content, '(?mi)^\\s*shell:\\s*(?:sh|bash|zsh|pwsh|powershell)\\s*$')
            self.assertNotRegex(content, '(?i)(?:^|[\\s\\"\'=])[^\\s\\"\']+\\.(?:sh|bash|zsh)\\b')
            direct_jq = re.compile('(?<![\\w-])jq(?![\\w-])')
            self.assertNotRegex(content, direct_jq)
            self.assertIsNone(direct_jq.search('gh pr view 123 --jq .title'))
            self.assertIsNotNone(direct_jq.search('jq -r .title result.json'))
            run_commands = re.findall('(?m)^\\s+run:\\s*([^\\n]+)$', content + '\n' + metadata_content)
            self.assertTrue(run_commands)
            for command in run_commands:
                for shell_token in ('|', '&', ';', '<<', '>', '$(', '<(', '`', '*'):
                    self.assertNotIn(shell_token, command, f'shell logic in run command: {command}')
                match = re.match('^(?:[A-Z_][A-Z0-9_]*=(?:\\"[^\\"]*\\"|\'[^\']*\'|\\S+)\\s+)*(?P<executable>\\S+)', command)
                self.assertIsNotNone(match, f'unable to classify run command: {command}')
                executable = match.group('executable') if match else ''
                self.assertIn(executable, {'python', 'python3', 'node', 'pnpm', 'corepack'}, f'run command is not a thin Python/Node/pnpm dispatch: {command}')
            sentinel_block = _job_block(content, 'validate-plugins')
            self.assertRegex(sentinel_block, '(?m)^    permissions:\\n      contents: read$')
            self.assertIn('persist-credentials: false', sentinel_block)
            # install-actionlint.py extracts through the shared pinned_archive.py helper.
            actionlint_content = helper_contents[ACTIONLINT_HELPER_FILE] + helper_contents[PINNED_ARCHIVE_HELPER_FILE]
            self.assertNotIn('extractall(', actionlint_content)
            self.assertNotIn('archive.extract(', actionlint_content)
            self.assertIn('archive.extractfile(member)', actionlint_content)
            self.assertIn('sorted_workflow_files', actionlint_content)
            self.assertIn('shell=False', actionlint_content)
            docs_content = helper_contents[DOCS_CLASSIFIER_FILE]
            self.assertTrue(uses_shared_changed_files(docs_content))
            for output_name in ('should_validate_docs', 'validation_mode', 'rendered_docs', 'generated_reference', 'docs_contract'):
                self.assertIn(output_name, docs_content)
            self.assertNotIn('git add -A', content)
            self.assertNotIn('sha256sum', content)
            self.assertNotIn('curl ', content)
            self.assertNotIn('tar ', content)
        with self.subTest(msg='PR Checks ignores title, body, and label edits'):
            pull_request_trigger = _mapping_block(content, 'pull_request', 2)
            self.assertEqual([PR_CHECKS_EVENTS_LITERAL], _scalar_values(pull_request_trigger, 'types', 4))
        with self.subTest(msg='PR Checks supersedes stale runs for the same PR only'):
            for concurrency_line in PR_CONCURRENCY_LINES:
                self.assertIn(concurrency_line, content)
        with self.subTest(msg='PR Metadata never cancels a same-SHA run'):
            self.assertNotIn('concurrency:', metadata_content)
            metadata_permissions = _job_block(metadata_content, 'validate-pr-title') + _job_block(metadata_content, 'validate-release-note')
            self.assertNotIn('write', metadata_permissions)
            self.assertRegex(metadata_content, '(?m)^permissions:\\s*\\{\\}\\s*$')

    def test_container_preflight(self) -> None:
        with self.subTest(msg='container-preflight.yml exists'):
            self.assertTrue(CONTAINER_WORKFLOW_FILE.is_file(), f'file not found: {CONTAINER_WORKFLOW_FILE}')
        content = CONTAINER_WORKFLOW_FILE.read_text(encoding='utf-8') if CONTAINER_WORKFLOW_FILE.is_file() else ''
        dispatch_content = CONTAINER_DISPATCH_HELPER_FILE.read_text(encoding='utf-8') if CONTAINER_DISPATCH_HELPER_FILE.is_file() else ''
        trigger_block = content.split('permissions:', 1)[0]
        with self.subTest(msg='container preflight always reports on pull requests'):
            self.assertIn('pull_request:', trigger_block)
            self.assertNotIn('paths:', trigger_block)
        with self.subTest(msg='container preflight supports manual dispatch'):
            self.assertIn('workflow_dispatch:', trigger_block)
        with self.subTest(msg='container preflight has workflow permissions empty'):
            self.assertRegex(content, '(?m)^permissions: \\{\\}$')
        with self.subTest(msg='change detector owns the heavy preflight decision'):
            block = _job_block(content, 'changes')
            self.assertIn('run_preflight:', block)
            self.assertIn('steps.changes.outputs.run_preflight', block)
            self.assertIn('fetch-depth: 0', block)
            self.assertIn('persist-credentials: false', block)
            self.assertIn('PREFLIGHT_OPERATION: detect-changes', block)
            self.assertIn('shell: python', block)
            self.assertIn(CONTAINER_DISPATCH, block)
            self.assertTrue(CONTAINER_DISPATCH_HELPER_FILE.is_file(), f'file not found: {CONTAINER_DISPATCH_HELPER_FILE}')
            compile(dispatch_content, str(CONTAINER_DISPATCH_HELPER_FILE), 'exec')
            self.assertIn('["merge-base", base_sha, head_sha]', dispatch_content)
            self.assertIn('["diff", "--no-renames", "--name-only", merge_base, head_sha]', dispatch_content)
            self.assertIn('merge-base.txt', dispatch_content)
            for path in ('speckit-pro/speckit_pro_runner/', 'tests/speckit-pro/', '.github/workflows/'):
                self.assertIn(path, dispatch_content)
        with self.subTest(msg='Linux amd64 heavy preflight is job-level conditional'):
            block = _job_block(content, 'linux-amd64-preflight')
            self.assertIn("needs.changes.outputs.run_preflight == 'true'", block)
            self.assertIn('container:', block)
            self.assertIn(f'image: {CONTAINER_IMAGE_PIN}', block)
            self.assertIn('runs-on: ubuntu-24.04', block)
            self.assertIn('4d216ad3beb5b697c4049071c82fc375acb8abad', content)
            self.assertIn('the job userland is Debian', content)
            self.assertNotRegex(block, SETUP_PYTHON_PIN_RE)
            self.assertNotIn('apt-get', block)
            self.assertIn('id: checkout', block)
            self.assertIn('fetch-depth: 0', block)
            self.assertIn('persist-credentials: false', block)
            self.assertIn("if: steps.checkout.outcome == 'success'", block)
            self.assertIn('PREFLIGHT_OPERATION: linux-gates', block)
            self.assertIn('PREFLIGHT_ROLE: linux-amd64', block)
            self.assertIn('shell: python', block)
            self.assertIn(CONTAINER_DISPATCH, block)
            self.assertIn('EVIDENCE_DIR: /tmp/container-preflight-linux-amd64', block)
            self.assertIn('path: ${{ env.EVIDENCE_DIR }}', block)
            self.assertNotIn('RUNNER_TEMP', block)
            self.assertNotIn('${{ runner.temp }}', block)
            self.assertNotIn('- name: Checkout repository\n        if: always()', block)
        with self.subTest(msg='Linux arm64 heavy preflight is job-level conditional'):
            block = _job_block(content, 'linux-arm64-preflight')
            self.assertIn("needs.changes.outputs.run_preflight == 'true'", block)
            self.assertIn('runs-on: ubuntu-24.04-arm', block)
            self.assertIn('container:', block)
            self.assertIn(f'image: {CONTAINER_IMAGE_PIN}', block)
            self.assertNotRegex(block, SETUP_PYTHON_PIN_RE)
            self.assertNotIn('apt-get', block)
            self.assertIn('id: checkout', block)
            self.assertIn('fetch-depth: 0', block)
            self.assertIn('persist-credentials: false', block)
            self.assertIn("if: steps.checkout.outcome == 'success'", block)
            self.assertIn('PREFLIGHT_OPERATION: linux-gates', block)
            self.assertIn('PREFLIGHT_ROLE: linux-arm64', block)
            self.assertIn('shell: python', block)
            self.assertIn(CONTAINER_DISPATCH, block)
            self.assertIn('EVIDENCE_DIR: /tmp/container-preflight-linux-arm64', block)
            self.assertIn('path: ${{ env.EVIDENCE_DIR }}', block)
            self.assertNotIn('RUNNER_TEMP', block)
            self.assertNotIn('${{ runner.temp }}', block)
            self.assertNotIn('- name: Checkout repository\n        if: always()', block)
        with self.subTest(msg='Linux amd64 runs current Python gate entrypoints'):
            block = _job_block(content, 'linux-amd64-preflight')
            self.assertIn('PREFLIGHT_ROLE: linux-amd64', block)
            self.assertIn('[sys.executable, "-m", "speckit_pro_runner"]', dispatch_content)
            for request in LINUX_REQUESTS:
                self.assertIn(request, dispatch_content)
            request_positions = [dispatch_content.index(request) for request in LINUX_REQUESTS]
            self.assertEqual(request_positions, sorted(request_positions))
            self.assertIn('child_env["SPECKIT_SKIP_TOOLCHAIN_CHECK"] = "1"', dispatch_content)
        with self.subTest(msg='Linux arm64 runs current Python gate entrypoints'):
            block = _job_block(content, 'linux-arm64-preflight')
            self.assertIn('PREFLIGHT_ROLE: linux-arm64', block)
            self.assertIn('[sys.executable, "-m", "speckit_pro_runner"]', dispatch_content)
            for request in LINUX_REQUESTS:
                self.assertIn(request, dispatch_content)
            self.assertIn('"container_userland": "Debian Bookworm"', dispatch_content)
        with self.subTest(msg='Linux amd64 required check is an always sentinel'):
            block = _job_block(content, 'linux-amd64')
            self.assertIn('name: container-preflight-linux-amd64', block)
            self.assertIn('if: always()', block)
            self.assertIn('needs.linux-amd64-preflight.result', block)
            self.assertIn('PREFLIGHT_OPERATION: sentinel', block)
            self.assertIn('PREFLIGHT_ROLE: linux-amd64-required', block)
            self.assertIn('shell: python', block)
            self.assertIn(CONTAINER_DISPATCH, block)
            for condition in ('if changes_result != "success":', 'if run_preflight == "true":', 'return heavy_result == "success"', 'return run_preflight == "false" and heavy_result == "skipped"'):
                self.assertIn(condition, dispatch_content)
            self.assertEqual([True, False, False, True, False, False, False, False, False], [_required_sentinel_passes('success', 'true', 'success'), _required_sentinel_passes('success', 'true', 'failure'), _required_sentinel_passes('success', 'true', 'cancelled'), _required_sentinel_passes('success', 'false', 'skipped'), _required_sentinel_passes('success', 'false', 'success'), _required_sentinel_passes('failure', 'true', 'success'), _required_sentinel_passes('cancelled', 'false', 'skipped'), _required_sentinel_passes('success', '', 'skipped'), _required_sentinel_passes('success', 'TRUE', 'skipped')])
        with self.subTest(msg='Linux arm64 required check is an always sentinel'):
            block = _job_block(content, 'linux-arm64')
            self.assertIn('name: container-preflight-linux-arm64', block)
            self.assertIn('if: always()', block)
            self.assertIn('needs.linux-arm64-preflight.result', block)
            self.assertIn('PREFLIGHT_OPERATION: sentinel', block)
            self.assertIn('PREFLIGHT_ROLE: linux-arm64-required', block)
            self.assertIn('shell: python', block)
            self.assertIn(CONTAINER_DISPATCH, block)
            self.assertIn('"verdict": "pass" if passed else "superseded" if superseded else "fail"', dispatch_content)
        with self.subTest(msg='Windows availability is configured on an Ubuntu control job'):
            block = _job_block(content, 'windows-availability')
            self.assertIn('runs-on: ubuntu-latest', block)
            self.assertIn('XPLAT_WINDOWS_X64_ENABLED', block)
            self.assertIn('XPLAT_WINDOWS_ARM64_ENABLED', block)
            self.assertNotIn('XPLAT_WINDOWS_ARM64_AVAILABLE', block)
            self.assertRegex(block, SETUP_PYTHON_PIN_RE)
            self.assertIn('persist-credentials: false', block)
            self.assertIn('PREFLIGHT_OPERATION: windows-availability', block)
            self.assertIn('shell: python', block)
            self.assertIn(CONTAINER_DISPATCH, block)
            self.assertEqual(1, trigger_block.count('default: true'))
            self.assertEqual(1, trigger_block.count('default: false'))
            for label in ('windows-2025', 'windows-11-arm'):
                self.assertIn(f'"runner_label": "{label}"', dispatch_content)
            self.assertIn('"hosted_label_status": "stable"', dispatch_content)
            self.assertIn('"hosted_label_status": "public_preview"', dispatch_content)
            self.assertIn('"available": True', dispatch_content)
            self.assertIn('x64_source = "stable_label_default"', dispatch_content)
            self.assertIn('arm64_source = "public_preview_default"', dispatch_content)
            self.assertIn('arm64_enabled = "false"', dispatch_content)
            self.assertEqual(2, dispatch_content.count('= "repository_variable_disable"'))
            self.assertIn('"x64_enabled": x64_enabled', dispatch_content)
            self.assertIn('"arm64_enabled": arm64_enabled', dispatch_content)
            self.assertLess(dispatch_content.index('if event_name == "workflow_dispatch":'), dispatch_content.index('if repo_x64 == "false":'))
            self.assertIn('windows_x64_enabled', trigger_block)
            self.assertIn('windows_arm64_enabled', trigger_block)
        with self.subTest(msg='Windows x64 smoke is advisory and conditionally queued'):
            block = _job_block(content, 'windows-x64-smoke')
            self.assertIn('continue-on-error: true', block)
            self.assertIn("needs.windows-availability.outputs.x64_enabled == 'true'", block)
            self.assertIn('runs-on: windows-2025', block)
            self.assertRegex(block, SETUP_PYTHON_PIN_RE)
            self.assertIn('python-version: ${{ env.HOSTED_PYTHON_VERSION }}', block)
            self.assertIn('id: checkout', block)
            self.assertIn('persist-credentials: false', block)
            self.assertIn("if: always() && steps.checkout.outcome == 'success'", block)
            self.assertIn('PREFLIGHT_OPERATION: windows-smoke', block)
            self.assertIn('PREFLIGHT_ROLE: windows-x64', block)
            self.assertIn('shell: python', block)
            self.assertIn(CONTAINER_DISPATCH, block)
            self.assertNotIn('- name: Checkout repository\n        if: always()', block)
        with self.subTest(msg='Windows ARM64 smoke is advisory and conditionally queued'):
            block = _job_block(content, 'windows-arm64-smoke')
            self.assertIn('continue-on-error: true', block)
            self.assertIn("needs.windows-availability.outputs.arm64_enabled == 'true'", block)
            self.assertIn('runs-on: windows-11-arm', block)
            self.assertRegex(block, SETUP_PYTHON_PIN_RE)
            self.assertIn('python-version: ${{ env.HOSTED_PYTHON_VERSION }}', block)
            self.assertIn('id: checkout', block)
            self.assertIn('persist-credentials: false', block)
            self.assertIn("if: always() && steps.checkout.outcome == 'success'", block)
            self.assertIn('PREFLIGHT_OPERATION: windows-smoke', block)
            self.assertIn('PREFLIGHT_ROLE: windows-arm64', block)
            self.assertIn('shell: python', block)
            self.assertIn(CONTAINER_DISPATCH, block)
            self.assertNotIn('- name: Checkout repository\n        if: always()', block)
        with self.subTest(msg='Windows smoke runs interpreter discovery runtime-info and preflight'):
            self.assertTrue(WINDOWS_PREFLIGHT_HELPER_FILE.is_file(), f'file not found: {WINDOWS_PREFLIGHT_HELPER_FILE}')
            helper_content = WINDOWS_PREFLIGHT_HELPER_FILE.read_text(encoding='utf-8') if WINDOWS_PREFLIGHT_HELPER_FILE.is_file() else ''
            compile(helper_content, str(WINDOWS_PREFLIGHT_HELPER_FILE), 'exec')
            for expected in ('"operation": "runtime-info"', '"operation": "preflight"', 'runtime-info.json', 'preflight.json', 'specify-version.txt', 'specify_version_compatible', 'runtime_info_diagnostics', 'preflight_diagnostics', 'preflight_metadata_status', 'runner_metadata_mismatch', 'IMMUTABLE_SPEC_KIT_REF_RE', 'f"pipx=={args.pipx_version}"', 'shell=False'):
                self.assertIn(expected, helper_content)
            self.assertIn(HOSTED_PYTHON_VERSION, content)
            self.assertRegex(content, SETUP_PYTHON_PIN_RE)
            self.assertIn('3.13.14-27320626148', content)
            self.assertIn('PIPX_VERSION: "1.15.0"', content)
            self.assertNotIn('SPEC_KIT_VERSION:', content)
            self.assertNotIn('SPEC_KIT_GIT_REF:', content)
            self.assertNotIn(spec_kit_pin.PINNED_SOURCE, content)
            self.assertIn('from speckit_pro_runner import spec_kit_pin', dispatch_content)
            self.assertIn('f"v{spec_kit_pin.PINNED_VERSION}"', dispatch_content)
            self.assertIn('spec_kit_pin.PINNED_SOURCE', dispatch_content)
            for job_id in ('windows-x64-smoke', 'windows-arm64-smoke'):
                block = _job_block(content, job_id)
                self.assertRegex(block, SETUP_PYTHON_PIN_RE)
                self.assertNotIn('PREFLIGHT_INTERPRETER_CANDIDATE', block)
                self.assertIn('PREFLIGHT_OPERATION: windows-smoke', block)
                self.assertIn(CONTAINER_DISPATCH, block)
                self.assertNotIn('-m pipx', block)
                self.assertNotIn('operation = "runtime-info"', block)
                self.assertNotIn('operation = "preflight"', block)
                self.assertNotIn('specifyCommand', block)
            candidates = ('"py -V:3"', '"py -3"', '"python"', '"python3"')
            probe_content = INTERPRETER_PROBE_FILE.read_text(encoding='utf-8')
            self.assertEqual([probe_content.index(candidate) for candidate in candidates], sorted(probe_content.index(candidate) for candidate in candidates))
            self.assertTrue(all((expected in probe_content for expected in ('interpreter-probes.json', 'architecture_emulated'))))
            self.assertIn('child_env["PREFLIGHT_INTERPRETER_CANDIDATE"] = selected', dispatch_content)
            for expected in ('run-hosted-windows-preflight.py', '"--pipx-version"', '"--spec-kit-version"', '"--spec-kit-ref"'):
                self.assertIn(expected, dispatch_content)
        with self.subTest(msg='every container preflight job declares minimal permissions'):
            failures = []
            for job_id, expected in EXPECTED_PERMISSIONS.items():
                block = _job_block(content, job_id)
                if expected == '{}':
                    valid = re.search('(?m)^    permissions: \\{\\}$', block) is not None
                else:
                    valid = re.search(f'(?m)^    permissions:\\n      {re.escape(expected)}$', block) is not None
                if not valid or re.search('(?m)^\\s+[A-Za-z-]+: write$', block):
                    failures.append(job_id)
            self.assertEqual([], failures, f'jobs with incorrect permissions: {failures}')
        with self.subTest(msg='every container preflight job uploads evidence with always semantics'):
            failures = []
            artifact_names = []
            for job_id, expected_count in EXPECTED_UPLOAD_COUNTS.items():
                block = _job_block(content, job_id)
                upload_steps = [step for step in re.split('(?m)(?=^      - name: )', block) if UPLOAD_ARTIFACT_PIN in step]
                artifact_names.extend((match.group(1) for step in upload_steps if (match := re.search('(?m)^\\s+name: (container-preflight-[^\\n]+)$', step))))
                if len(upload_steps) != expected_count or any(('if: always()' not in step or 'continue-on-error: true' not in step or 'if-no-files-found: error' not in step or (UNIQUE_ARTIFACT_SUFFIX not in step) or ('overwrite: true' in step) for step in upload_steps)):
                    failures.append(job_id)
            self.assertEqual([], failures, f'jobs with incorrect evidence uploads: {failures}')
            self.assertEqual(sum(EXPECTED_UPLOAD_COUNTS.values()), len(artifact_names))
            self.assertEqual(len(artifact_names), len(set(artifact_names)))
        with self.subTest(msg='evidence uploads cannot mask or flip role verdicts'):
            upload_count = sum(EXPECTED_UPLOAD_COUNTS.values())
            self.assertEqual(upload_count, content.count(f'uses: {UPLOAD_ARTIFACT_PIN}'))
            self.assertEqual(6, len(SETUP_PYTHON_PIN_RE.findall(content)))
            self.assertEqual(6, len(SETUP_PYTHON_COMMENTED_PIN_RE.findall(content)))
            self.assertEqual(2, content.count(f'image: {CONTAINER_IMAGE_PIN}'))
            action_refs = re.findall('(?m)^\\s+uses: ([^\\s]+)', content)
            self.assertTrue(action_refs)
            self.assertTrue(all((re.search('@[0-9a-f]{40}$', ref) for ref in action_refs)))
            self.assertEqual(upload_count + 2, content.count('continue-on-error: true'), 'only nine upload steps and two Windows advisory jobs may continue on error')
        with self.subTest(msg='container preflight dispatches no repo-local shell helper'):
            self.assertIsNone(re.search('(?i)(?:scripts|tests|speckit-pro)/[^\\s\\"\']+\\.(?:sh|bash|zsh|ps1|bat|cmd)\\b', content))
            self.assertNotRegex(content, '(?i)(?<![\\w-])jq(?![\\w-])')
            self.assertNotRegex(content, '(?m)^\\s*shell:\\s*(?:bash|pwsh)\\s*$')
            self.assertNotIn('apt-get', content)
            self.assertNotIn('run: |', content)
            self.assertNotIn('$(', content)
            self.assertEqual(len(CONTAINER_JOBS), content.count('shell: python'))
            self.assertEqual(len(CONTAINER_JOBS), content.count(CONTAINER_DISPATCH))
            self.assertIn('shell=False', dispatch_content)
            self.assertNotIn('shell=True', dispatch_content)
validate_release_workflow_WORKFLOW_FILE = REPO_ROOT / '.github' / 'workflows' / 'release.yml'
PR_CHECKS_WORKFLOW_FILE = REPO_ROOT / '.github' / 'workflows' / 'pr-checks.yml'
COMPOSER_FILE = REPO_ROOT / 'scripts' / 'compose-release-notes.py'
AUDIT_HELPER_FILE = REPO_ROOT / 'scripts' / 'audit-release-notes.py'
DISPATCH_HELPER_FILE = REPO_ROOT / 'scripts' / 'dispatch-release-pr-checks.py'
POLICY_FILE = REPO_ROOT / 'scripts' / 'release_note_policy.py'
REFRESH_HELPER_FILE = REPO_ROOT / 'scripts' / 'refresh-release-artifacts.py'
RESOLVER_FILE = REPO_ROOT / 'scripts' / 'resolve_release_prs.py'
RUNNER_REQUEST_HELPER_FILE = REPO_ROOT / 'scripts' / 'run-runner-requests.py'
SYNC_HELPER_FILE = REPO_ROOT / 'scripts' / 'sync_release_pr.py'
RELEASE_CONFIG_FILE = REPO_ROOT / 'release-please-config.json'
validate_release_workflow_CHECKOUT_PIN_RE = re.compile('actions/checkout@[0-9a-f]{40}')
UPLOAD_ARTIFACT_PIN_RE = re.compile('actions/upload-artifact@[0-9a-f]{40}')
RELEASE_PLEASE_PIN_RE = re.compile('uses: googleapis/release-please-action@[0-9a-f]{40} # v5\\.\\d+\\.\\d+')
DOWNLOAD_ARTIFACT_PIN_RE = re.compile('actions/download-artifact@[0-9a-f]{40}')
MAIN_PUSH_RE = re.compile('^\\s*git push(\\s|$).*(\\s|\\"|\'|:|/)main(\\s|\\"|\'|:|$)', re.MULTILINE)
RELEASE_NOTE_EVENTS = ('opened', 'reopened', 'synchronize', 'edited', 'labeled', 'unlabeled', 'ready_for_review')
RELEASE_PR_FOUND_CONDITION = "steps.release_prs.outputs.found == 'true'"
RELEASE_CREATED_CONDITION = "steps.release.outputs['speckit-pro--release_created'] == 'true'"
RUNNER_REQUEST_PREFIX = 'python3 scripts/run-runner-requests.py'
TEST_PAYLOAD_EVIDENCE_REQUEST = 'tests/speckit-pro/unit/fixtures/runner-gates/requests/test-payload-evidence.json'
INSTALLED_PLUGIN_RELEASE_REQUESTS = ('tests/speckit-pro/unit/fixtures/installed-plugin-release/requests/runner-invocation.json', 'tests/speckit-pro/unit/fixtures/installed-plugin-release/requests/active-runtime-guard.json', 'tests/speckit-pro/unit/fixtures/installed-plugin-release/requests/payload-completeness.json', 'tests/speckit-pro/unit/fixtures/installed-plugin-release/requests/release-readiness.json')

def _contains_all(text: str, needles: tuple[str, ...]) -> bool:
    return all((needle in text for needle in needles))

def _runner_request_command(request_files: tuple[str, ...]) -> str:
    return ' '.join((RUNNER_REQUEST_PREFIX, *request_files))

def _mapping_block(text: str, key: str, indent: int) -> str:
    """Return one indentation-delimited YAML mapping block."""
    prefix = ' ' * indent
    match = re.search(f'(?m)^{re.escape(prefix + key)}:\\s*$', text)
    if match is None:
        return ''
    end = len(text)
    for candidate in re.finditer(f'(?m)^{re.escape(prefix)}[A-Za-z0-9_-]+:\\s*', text[match.end():]):
        end = match.end() + candidate.start()
        break
    return text[match.start():end]

def _permission_map(job_block: str) -> dict[str, str]:
    permissions = _mapping_block(job_block, 'permissions', 4)
    return {match.group('name'): match.group('access') for match in re.finditer('(?m)^\\s{6}(?P<name>[a-z-]+):\\s*(?P<access>read|write|none)\\s*$', permissions)}

def _scalar_values(text: str, key: str, indent: int) -> list[str]:
    prefix = ' ' * indent
    return [match.group('value').strip() for match in re.finditer(f'(?m)^{re.escape(prefix + key)}:[ \\t]*(?P<value>[^\\r\\n]*)$', text)]

def _named_step_block(job_block: str, name: str) -> str:
    """Return one named workflow step, including its nested mappings."""
    match = re.search(f'(?m)^      - name:\\s*{re.escape(name)}\\s*$', job_block)
    if match is None:
        return ''
    next_step = re.search('(?m)^      - ', job_block[match.end():])
    end = len(job_block) if next_step is None else match.end() + next_step.start()
    return job_block[match.start():end]

def _python_function_block(text: str, name: str) -> str:
    """Return one top-level Python function for structural contract checks."""
    match = re.search(f'(?m)^def {re.escape(name)}\\(', text)
    if match is None:
        return ''
    next_symbol = re.search('(?m)^(?:def|class) [A-Za-z_]', text[match.end():])
    end = len(text) if next_symbol is None else match.end() + next_symbol.start()
    return text[match.start():end]

def _renamed(text: str, renames: tuple[tuple[str, str], ...]) -> str:
    for old, new in renames:
        text = text.replace(old, new)
    return text

def _job_without_comments(job_block: str) -> str:
    """A job block with comment lines and trailing blank lines removed."""
    lines = [line for line in job_block.splitlines() if not line.lstrip().startswith('#')]
    return '\n'.join(lines).rstrip()

def _inline_list(value: str) -> tuple[str, ...]:
    """Parse the workflow's intentionally simple inline event list."""
    if not value.startswith('[') or not value.endswith(']'):
        return ()
    return tuple((item.strip() for item in value[1:-1].split(',') if item.strip()))

def _run_commands(text: str) -> list[str]:
    return [match.group('command').strip() for match in re.finditer('(?m)^\\s+run:\\s*(?P<command>[^\\r\\n]*)$', text)]

def _is_thin_direct_dispatch(command: str) -> bool:
    """Accept one direct tool invocation and reject shell composition."""
    if not command or command in {'|', '>', '|-', '>-'}:
        return False
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=';&|<>')
        lexer.whitespace_split = True
        lexer.commenters = ''
        tokens = list(lexer)
    except ValueError:
        return False
    if not tokens or tokens[0] not in {'corepack', 'gh', 'node', 'pnpm', 'python3'}:
        return False
    if any((token and set(token) <= set(';&|<>') for token in tokens)):
        return False
    if any(('$(' in token or '`' in token for token in tokens)):
        return False
    return not any((token.endswith('.sh') for token in tokens))

class ValidateReleaseWorkflow(unittest.TestCase):
    def test_published_notes_recovery_skips_asset_mutations(self) -> None:
        content = validate_release_workflow_WORKFLOW_FILE.read_text(encoding='utf-8')
        assets = _mapping_block(content, 'typesafe-jev-assets', 2)
        capture = _mapping_block(content, 'capture-typesafe-jev-release-note-inputs', 2)
        resolver = _mapping_block(content, 'typesafe-jev-draft', 2)
        self.assertIn('typesafe_jev_notes_only:', _mapping_block(content, 'workflow_dispatch', 2))
        self.assertEqual(["${{ always() && !cancelled() && needs.typesafe-jev-draft.result == 'success' && !inputs.typesafe_jev_notes_only }}"], _scalar_values(assets, 'if', 4))
        self.assertEqual(["${{ always() && !cancelled() && needs.typesafe-jev-draft.result == 'success' && (needs.typesafe-jev-publish.result == 'success' || inputs.typesafe_jev_notes_only) }}"], _scalar_values(capture, 'if', 4))
        self.assertIn('NOTES_ONLY: ${{ inputs.typesafe_jev_notes_only }}', resolver)


    def test_release_workflow(self) -> None:
        with self.subTest(msg='release.yml exists'):
            self.assertTrue(validate_release_workflow_WORKFLOW_FILE.is_file(), f'file not found: {validate_release_workflow_WORKFLOW_FILE}')
        content = validate_release_workflow_WORKFLOW_FILE.read_text(encoding='utf-8') if validate_release_workflow_WORKFLOW_FILE.is_file() else ''
        pr_checks_content = PR_CHECKS_WORKFLOW_FILE.read_text(encoding='utf-8') if PR_CHECKS_WORKFLOW_FILE.is_file() else ''
        release_note_workflow_content = PR_METADATA_WORKFLOW_FILE.read_text(encoding='utf-8') if PR_METADATA_WORKFLOW_FILE.is_file() else ''
        composer_content = COMPOSER_FILE.read_text(encoding='utf-8') if COMPOSER_FILE.is_file() else ''
        audit_helper_content = AUDIT_HELPER_FILE.read_text(encoding='utf-8') if AUDIT_HELPER_FILE.is_file() else ''
        dispatch_helper_content = DISPATCH_HELPER_FILE.read_text(encoding='utf-8') if DISPATCH_HELPER_FILE.is_file() else ''
        policy_content = POLICY_FILE.read_text(encoding='utf-8') if POLICY_FILE.is_file() else ''
        refresh_helper_content = REFRESH_HELPER_FILE.read_text(encoding='utf-8') if REFRESH_HELPER_FILE.is_file() else ''
        resolver_content = RESOLVER_FILE.read_text(encoding='utf-8') if RESOLVER_FILE.is_file() else ''
        runner_request_helper_content = RUNNER_REQUEST_HELPER_FILE.read_text(encoding='utf-8') if RUNNER_REQUEST_HELPER_FILE.is_file() else ''
        sync_helper_content = SYNC_HELPER_FILE.read_text(encoding='utf-8') if SYNC_HELPER_FILE.is_file() else ''
        with self.subTest(msg='release workflow uses release-please pinned to a full commit SHA'):
            self.assertRegex(content, RELEASE_PLEASE_PIN_RE)
            self.assertNotIn('googleapis/release-please-action@v', content)
        with self.subTest(msg='release setup-node steps never restore a dependency cache'):
            setup_node_steps = re.findall('(?m)^        uses: actions/setup-node@[^\\n]*\\n        with:\\n(?:          [^\\n]*\\n)+', content)
            self.assertEqual(2, len(setup_node_steps))
            for step in setup_node_steps:
                self.assertIn('package-manager-cache: false', step)
        with self.subTest(msg='release workflow pins checkout actions'):
            self.assertEqual(9, len(validate_release_workflow_CHECKOUT_PIN_RE.findall(content)), 'release workflow pinned checkout count')
        release_job = _mapping_block(content, 'release', 2)
        capture_job = _mapping_block(content, 'capture-release-note-inputs', 2)
        composer_job = _mapping_block(content, 'compose-release-notes', 2)
        capture_step = _named_step_block(capture_job, 'Capture complete immutable release inputs')
        snapshot_upload_step = _named_step_block(capture_job, 'Upload immutable release input snapshot')
        snapshot_download_step = _named_step_block(composer_job, 'Download immutable release input snapshot')
        compose_step = _named_step_block(composer_job, 'Compose and verify public release notes')
        audit_upload_step = _named_step_block(composer_job, 'Upload immutable release note audit')
        audit_record_step = _named_step_block(composer_job, 'Record immutable audit artifact')
        with self.subTest(msg='release workflow can dispatch PR checks'):
            self.assertTrue(_contains_all(content + dispatch_helper_content, ('actions: write', 'scripts/dispatch-release-pr-checks.py', '"gh",', '"workflow",', '"run",', '"pr-checks.yml",', '"pr-metadata.yml",', '"--ref",', 'f"pr_number={release_pr[\'number\']}"', 'f"base_ref={base_ref}",', 'check=True', 'shell=False')), 'expected release workflow to dispatch PR Checks and PR Metadata for release-please PR branches')
        with self.subTest(msg='required workflow gate rejects dropped commits cited by resolved release reviews'):
            integrity_helper = REPO_ROOT / 'scripts' / 'validate-release-pr-integrity.py'
            integrity_content = integrity_helper.read_text(encoding='utf-8') if integrity_helper.is_file() else ''
            self.assertTrue(_contains_all(pr_checks_content, ('validate-workflows:', 'pull-requests: read', 'Validate generated release PR commit ancestry', 'python3 scripts/validate-release-pr-integrity.py')), 'expected the existing required workflow gate to validate release PR ancestry')
            self.assertTrue(_contains_all(integrity_content, ('reviewThreads(first:100', 'isResolved', 'authorAssociation', 'compare/', 'not reachable from the release PR head')), 'expected release PR integrity helper to fail when a resolved maintainer citation is unreachable')
        with self.subTest(msg='release workflow resolves new or unchanged release PRs for payload sync'):
            self.assertTrue(_contains_all(content, ('RELEASE_PRS: ${{ steps.release.outputs.prs }}', 'scripts/resolve_release_prs.py', 'RELEASE_PRS: ${{ steps.release_prs.outputs.prs }}', "steps.release_prs.outputs.found == 'true'", 'scripts/dispatch-release-pr-checks.py')), 'expected release workflow to normalize release-please output and reconcile unchanged open release PRs')
            self.assertTrue(_contains_all(dispatch_helper_content, ('item.get("headBranchName") or item.get("headRefName")', 'release PR resolver returned no metadata', 'parse_release_prs')))
        with self.subTest(msg='release PR resolver discovers unchanged open Release Please branches'):
            self.assertTrue(RESOLVER_FILE.is_file() and _contains_all(resolver_content, ('"gh",', '"pr",', '"list",', 'release-please--branches--', 'headRefName')), 'expected resolver fallback to list and filter existing open Release Please PRs')
        with self.subTest(msg='release reconciliation is not gated only on prs_created'):
            self.assertNotIn("steps.release.outputs.prs_created == 'true'", content, 'unchanged open release PRs must reconcile even when release-please reports prs_created=false')
        with self.subTest(msg='release workflow does not depend on pending release labels for payload sync'):
            self.assertNotIn('--label "autorelease: pending"', content, 'release PR payload sync must not depend on a just-created label query')
        with self.subTest(msg='release workflow validates release PR readiness before dispatch'):
            self.assertTrue(_contains_all(content, ('Validate installed-plugin release gates', "steps.release_prs.outputs.found == 'true'", 'RELEASE_PRS: ${{ steps.release_prs.outputs.prs }}', 'scripts/run-runner-requests.py', 'release-readiness.json', 'Dispatch PR Checks for release PRs')), 'expected release workflow to validate release PR readiness before dispatching PR Checks')
            self.assertTrue(RUNNER_REQUEST_HELPER_FILE.is_file() and _contains_all(runner_request_helper_content, ('[sys.executable, "-m", "speckit_pro_runner"]', 'input=request_bytes', 'shell=False', 'if completed.returncode != 0:')))
            runner_steps = (('Validate installed-plugin release gates', RELEASE_PR_FOUND_CONDITION, INSTALLED_PLUGIN_RELEASE_REQUESTS), ('Verify generated test payload evidence', RELEASE_CREATED_CONDITION, (TEST_PAYLOAD_EVIDENCE_REQUEST,)), ('Validate post-release installed-plugin gates', RELEASE_CREATED_CONDITION, INSTALLED_PLUGIN_RELEASE_REQUESTS))
            expected_runner_commands: list[str] = []
            for step_name, condition, request_files in runner_steps:
                step = _named_step_block(release_job, step_name)
                expected_command = _runner_request_command(request_files)
                self.assertTrue(step, f'missing release workflow step: {step_name}')
                self.assertEqual([condition], _scalar_values(step, 'if', 8))
                self.assertEqual([expected_command], _scalar_values(step, 'run', 8))
                expected_runner_commands.append(expected_command)
            actual_runner_commands = [command for command in _run_commands(release_job) if command.startswith(RUNNER_REQUEST_PREFIX)]
            self.assertEqual(expected_runner_commands, actual_runner_commands)
            ordered_pre_release_steps = ('Set up Node', 'Sync generated artifacts onto the release PR', 'Validate installed-plugin release gates', 'Dispatch PR Checks for release PRs')
            step_positions = [release_job.find(f'      - name: {step_name}') for step_name in ordered_pre_release_steps]
            self.assertNotIn(-1, step_positions)
            self.assertEqual(sorted(step_positions), step_positions)
            for step_name in ordered_pre_release_steps:
                self.assertEqual([RELEASE_PR_FOUND_CONDITION], _scalar_values(_named_step_block(release_job, step_name), 'if', 8))
        with self.subTest(msg='release workflow verifies generated test payload evidence'):
            self.assertIn('test-payload-evidence.json', content)
        with self.subTest(msg='release workflow syncs generated artifacts on the release PR'):
            self.assertTrue('scripts/sync_release_pr.py' in content and 'Sync generated artifacts onto the release PR' in content and ('bash scripts/sync-marketplace-versions.sh' not in content) and SYNC_HELPER_FILE.is_file() and ('scripts/refresh-release-artifacts.py' in sync_helper_content), 'expected release workflow to refresh generated artifacts via the Python refresh script on the release PR')
        with self.subTest(msg='release workflow sync checks out the release PR branch with the release token'):
            self.assertTrue('token: ${{ secrets.RELEASE_PLEASE_TOKEN || github.token }}' in content and 'scripts/sync_release_pr.py' in content and ('["git", "checkout", "-B", branch, remote_branch_sha]' in sync_helper_content), 'expected release workflow to check out the release PR branch using the release token')
        with self.subTest(msg='release workflow merges current main before regenerating an existing release PR'):
            merge_line = sync_helper_content.find('["git", "merge", "--no-edit", base_sha]')
            refresh_line = sync_helper_content.find('[sys.executable, "scripts/refresh-release-artifacts.py"]')
            self.assertTrue('BASE_REF: main' in content and merge_line >= 0 and (refresh_line >= 0) and (merge_line < refresh_line), 'expected release branch to merge current main before artifact refresh')
        with self.subTest(msg='release workflow pushes main-only reconciliation changes'):
            self.assertTrue(_contains_all(sync_helper_content, ('["git", "rev-parse", "FETCH_HEAD"]', 'if head_sha == remote_branch_sha:', '["git", "push", "origin", f"HEAD:{branch}"]')), 'expected workflow to push when merging main changed the release branch even if generated files were already current')
        with self.subTest(msg='release workflow guards the artifact sync commit with a dirty check'):
            self.assertTrue('["git", "status", "--porcelain"]' in sync_helper_content and 'chore(release): sync generated artifacts for release' in sync_helper_content, 'expected release workflow to commit the artifact sync only when the tree is dirty')
        with self.subTest(msg='release workflow regenerates the docs reference on sync'):
            self.assertIn('pnpm --dir docs-site reference:generate', content)
        with self.subTest(msg='release workflow verifies release artifacts are consistent after publishing'):
            self.assertTrue(_contains_all(content + refresh_helper_content, ('Verify release artifacts are consistent', 'scripts/refresh-release-artifacts.py --check', 'def check_release_artifacts(', 'tempfile.TemporaryDirectory', 'shutil.copytree', 'shell=False', 'Recovery Scenario 1')), 'expected a non-mutating release artifact check after publishing')
        with self.subTest(msg='release workflow opens NO follow-up payload/marketplace sync PR'):
            self.assertFalse('gh pr create --base main' in content or 'release/sync-speckit-pro-v' in content, "release workflow must NOT open a follow-up sync PR; the release PR's payload-sync step already commits dist, marketplace versions, and the docs reference")
        with self.subTest(msg='release workflow sync commit does not skip required PR checks'):
            self.assertNotIn('[skip ci]', content)
        with self.subTest(msg='release workflow does not direct-push generated sync changes to main'):
            self.assertIsNone(MAIN_PUSH_RE.search(content), 'release workflow must not push generated sync changes directly to main')
        with self.subTest(msg='release workflow main-push regex catches common protected-branch pushes'):
            samples = ('git push origin main', 'git push origin HEAD:main', 'git push --force origin HEAD:main', 'git push origin refs/heads/main')
            missed = [sample for sample in samples if MAIN_PUSH_RE.search(sample) is None]
            self.assertEqual([], missed, f'main-push regex missed: {missed}')
        with self.subTest(msg='release note validation covers all seven pull request events'):
            pull_request_trigger = _mapping_block(release_note_workflow_content, 'pull_request', 2)
            event_values = _scalar_values(pull_request_trigger, 'types', 4)
            self.assertEqual(1, len(event_values), 'expected one pull_request event list')
            self.assertEqual(RELEASE_NOTE_EVENTS, _inline_list(event_values[0]))
        with self.subTest(msg='release workflow defaults permissions to none'):
            self.assertRegex(content, '(?m)^permissions:\\s*\\{\\}\\s*$')
        with self.subTest(msg='release job declares publishing permissions'):
            self.assertEqual({'actions': 'write', 'contents': 'write', 'pull-requests': 'write'}, _permission_map(release_job))
        with self.subTest(msg='release job exports raw component release inputs'):
            self.assertTrue(_contains_all(release_job, ("release_created: ${{ steps.release.outputs['speckit-pro--release_created'] }}", "tag_name: ${{ steps.release.outputs['speckit-pro--tag_name'] }}", "body: ${{ steps.release.outputs['speckit-pro--body'] }}")))
            outputs_block = _mapping_block(release_job, 'outputs', 4)
            self.assertNotIn('snapshot_', outputs_block)
        with self.subTest(msg='capture is an own read-only dependent job'):
            self.assertIn('capture-release-note-inputs:', capture_job)
            self.assertEqual(['release'], _scalar_values(capture_job, 'needs', 4))
            self.assertEqual(["${{ always() && needs.release.outputs.release_created == 'true' }}"], _scalar_values(capture_job, 'if', 4))
            self.assertEqual({'contents': 'read'}, _permission_map(capture_job))
            self.assertTrue(_contains_all(_mapping_block(capture_job, 'outputs', 4), ("snapshot_artifact_id: ${{ steps.upload_release_snapshot.outputs['artifact-id'] }}", "snapshot_artifact_digest: ${{ steps.upload_release_snapshot.outputs['artifact-digest'] }}", "snapshot_artifact_url: ${{ steps.upload_release_snapshot.outputs['artifact-url'] }}", 'snapshot_sha256: ${{ steps.capture_snapshot.outputs.snapshot_sha256 }}')))
            self.assertNotIn('RELEASE_PLEASE_TOKEN', capture_job)
            self.assertNotIn('actions: write', capture_job)
            self.assertNotIn('pull-requests: write', capture_job)
        with self.subTest(msg='capture uploads complete canonical Compare and PR inputs'):
            self.assertEqual(4, len(UPLOAD_ARTIFACT_PIN_RE.findall(content)))
            self.assertLess(capture_job.find('actions/checkout@'), capture_job.find('--capture-snapshot'))
            self.assertTrue(_contains_all(capture_step + snapshot_upload_step, ('GITHUB_TOKEN: ${{ github.token }}', 'GITHUB_REPOSITORY: ${{ github.repository }}', 'RELEASE_BODY: ${{ needs.release.outputs.body }}', 'RELEASE_TAG: ${{ needs.release.outputs.tag_name }}', 'python3 scripts/compose-release-notes.py --capture-snapshot ', '--snapshot-output release-note-snapshot.json', UPLOAD_ARTIFACT_PIN, 'name: release-note-input-${{ github.run_id }}-${{ github.run_attempt }}', 'path: release-note-snapshot.json', 'if-no-files-found: error', 'retention-days: 90')))
            self.assertNotIn('overwrite: true', snapshot_upload_step)
            capture_function = _python_function_block(composer_content, 'capture_release_input_snapshot')
            canonical_function = _python_function_block(composer_content, 'canonical_snapshot_bytes')
            loader_function = _python_function_block(composer_content, 'load_release_input_snapshot')
            self.assertTrue(_contains_all(capture_function + canonical_function + loader_function, ('fetch_complete_compare(client, base, head)', 'f"/repos/{client.repository}/pulls/{commit.pr_number}"', '"body": body', '"labels": sorted(label_names(pr))', '"release_body": raw_body', '"compare": compare', '"pulls": pulls', 'raw != canonical_snapshot_bytes(value)', 'digest != expected_sha256', 'set(pulls_value) != expected_pull_keys')))
        with self.subTest(msg='composer audits all non-cancelled post-publication capture outcomes'):
            self.assertIn('compose-release-notes:', composer_job)
            self.assertEqual(['[release, capture-release-note-inputs]'], _scalar_values(composer_job, 'needs', 4))
            self.assertEqual(["${{ always() && !cancelled() && needs.release.outputs.release_created == 'true' }}"], _scalar_values(composer_job, 'if', 4))
            self.assertNotIn('needs.release.result', composer_job)
        with self.subTest(msg='composer has exact minimum endpoint permissions'):
            self.assertEqual({'contents': 'write'}, _permission_map(composer_job))
        with self.subTest(msg='composer downloads the exact immutable snapshot by artifact id'):
            self.assertEqual(2, len(DOWNLOAD_ARTIFACT_PIN_RE.findall(content)))
            self.assertTrue(_contains_all(snapshot_download_step, ('id: download_release_snapshot', 'if: ${{ always() && !cancelled() }}', 'actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333', 'artifact-ids: ${{ needs.capture-release-note-inputs.outputs.snapshot_artifact_id }}', 'path: release-note-input', 'digest-mismatch: error')))
        with self.subTest(msg='composer audits capture download and digest failures'):
            self.assertTrue(_contains_all(compose_step + audit_helper_content + policy_content, ('if: ${{ always() && !cancelled() }}', 'CAPTURE_RESULT: ${{ needs.capture-release-note-inputs.result }}', 'EXPECTED_SNAPSHOT_SHA256: ${{ needs.capture-release-note-inputs.outputs.snapshot_sha256 }}', 'SNAPSHOT_ARTIFACT_DIGEST: ${{ needs.capture-release-note-inputs.outputs.snapshot_artifact_digest }}', 'SNAPSHOT_DOWNLOAD_OUTCOME: ${{ steps.download_release_snapshot.outcome }}', 'run: python3 scripts/audit-release-notes.py', 'FAILURE_OUTCOME = "release_note_composition_failed"', 'FAILURE_OUTCOME = release_note_policy.FAILURE_OUTCOME', '"capture_result": capture_result', '"snapshot_download_outcome": download_outcome', 'if capture_result != "success":', 'if download_outcome != "success":', 'snapshot_sha256 != expected_sha256', 'snapshot["repository"] != environment["GITHUB_REPOSITORY"]', '"compare_headers"', '"release_body"', '"pulls"', 'not re.fullmatch(r"[0-9a-f]{64}", artifact_digest)', 'except AuditFailure as error:')))
            self.assertNotIn('release_note_audit_failed', audit_helper_content)
            failure_branch = audit_helper_content.find('if completed.returncode != 0:')
            wrapper_fail = audit_helper_content.find('fail(message, completed.returncode)', failure_branch)
            forwarded_stderr = audit_helper_content.find('stderr.write(completed.stderr)')
            self.assertGreater(failure_branch, -1)
            self.assertGreater(wrapper_fail, failure_branch)
            self.assertGreater(forwarded_stderr, failure_branch)
            self.assertLess(wrapper_fail, forwarded_stderr)
        with self.subTest(msg='composer rejects highlights emptied by sanitization'):
            validation_function = _python_function_block(policy_content, 'validate_release_note')
            compose_body_function = _python_function_block(composer_content, 'compose_release_body')
            self.assertTrue(_contains_all(validation_function + compose_body_function, ('extracted = extract_release_note(body)', 'if not sanitize_release_note(extracted):', 'return False, "release-note fence is empty after sanitization"', 'note = sanitize_release_note(extracted)', 'if extracted is not None and not note:', 'release-note block is empty after sanitization', 'if note is not None and not skipped:')))
        with self.subTest(msg='composer defends enclosing release-note fence boundaries'):
            opening_function = _python_function_block(policy_content, 'opening_fence')
            closing_function = _python_function_block(policy_content, 'is_closing_fence')
            extraction_function = _python_function_block(policy_content, 'extract_release_note')
            self.assertTrue(_contains_all(opening_function + closing_function + extraction_function, ('FENCE_RE.fullmatch(rest)', '_strip_quote_prefix(line, opening.quote_depth)', 're.escape(opening.character)', 'opening.length', 'is_closing_fence(candidate, opening)', 'if opening.info == "release-note":', 'An unclosed enclosing fence owns the remainder of the document', 'index = close_index + 1', 'malformed or len(matches) != 1')))
        with self.subTest(msg='capture owns Compare and PR reads while compose does not refetch'):
            request_methods = re.findall('client\\.request_json\\(\\s*"(?P<method>GET|PATCH|POST|PUT|DELETE)"', composer_content)
            self.assertEqual(['GET', 'GET', 'GET', 'GET', 'PATCH'], request_methods)
            capture_function = _python_function_block(composer_content, 'capture_release_input_snapshot')
            resolve_release_function = _python_function_block(composer_content, '_resolve_release')
            run_function = _python_function_block(composer_content, 'run')
            self.assertIn('if not args.snapshot:', run_function)
            live_composition = run_function.split('if not args.snapshot:', 1)[1]
            compare_function = _python_function_block(composer_content, 'fetch_complete_compare')
            self.assertIn('f"/repos/{client.repository}/compare/{base}...{head}?per_page={COMPARE_PAGE_SIZE}"', compare_function)
            self.assertTrue(_contains_all(capture_function, ('fetch_complete_compare(client, base, head)', 'f"/repos/{client.repository}/pulls/{commit.pr_number}"')))
            self.assertTrue(_contains_all(resolve_release_function + live_composition, ('load_release_input_snapshot(', '_resolve_release(client, args.tag)', 'f"/repos/{client.repository}/releases/tags/{quoted_tag}"', 'f"/repos/{client.repository}/releases/{release_id}"', '{"body": composed}')))
            self.assertNotIn('/compare/', live_composition)
            self.assertNotIn('/pulls/', live_composition)
            self.assertNotIn('capture_release_input_snapshot', live_composition)
        with self.subTest(msg='raw tag and body outputs flow only through capture environment'):
            self.assertNotIn('needs.release.outputs.body', composer_job)
            self.assertNotIn('needs.release.outputs.tag_name', composer_job)
            self.assertNotRegex(composer_job, 'RELEASE_BODY:\\s*\\$\\{\\{')
            self.assertIn('RELEASE_BODY: ${{ needs.release.outputs.body }}', capture_step)
            self.assertIn('RELEASE_TAG: ${{ needs.release.outputs.tag_name }}', capture_step)
            self.assertIn('composer_environment["RELEASE_TAG"] = snapshot["tag"]', audit_helper_content)
            self.assertNotIn('composer_environment["RELEASE_BODY"]', audit_helper_content)
        with self.subTest(msg='composer emits a verified digest-bound audit record'):
            self.assertTrue(_contains_all(audit_helper_content, ('"release_note_composed_and_verified"', 'published_body.startswith("## Highlights\\n\\n")', 'published_body.count(marker) != 1', 'payload.endswith(expected_suffix)', '"body_byte_count"', '"commit_count"', '"snapshot_byte_count"', 'composer_result["body_sha256"] != published_body_sha256', 'composer_result["body_byte_count"] != len(published_body.encode())', 'composer_result["snapshot_payload_sha256"] != sha256(payload.encode())', 'composer_result["snapshot_source_sha256"] != snapshot_sha256', 'snapshot_byte_count != len(snapshot_bytes)', '"release_body_sha256": published_body_sha256', 'output.write(f"audit_sha256={digest}\\n")', 'output.write(f"release_body_sha256={audit[\'release_body_sha256\']}\\n")')))
        with self.subTest(msg='composer uploads and summarizes an immutable audit artifact'):
            self.assertTrue(_contains_all(audit_upload_step + audit_record_step + audit_helper_content, ('if: ${{ always() }}', 'name: release-note-audit-${{ github.run_id }}-${{ github.run_attempt }}', 'path: release-note-audit.json', 'if-no-files-found: error', "AUDIT_ARTIFACT_DIGEST: ${{ steps.upload_release_audit.outputs['artifact-digest'] }}", "AUDIT_ARTIFACT_ID: ${{ steps.upload_release_audit.outputs['artifact-id'] }}", "AUDIT_ARTIFACT_URL: ${{ steps.upload_release_audit.outputs['artifact-url'] }}", 'run: python3 scripts/audit-release-notes.py --record-artifact', 'Immutable audit artifact')))
            self.assertNotIn('overwrite: true', audit_upload_step)
        with self.subTest(msg='composer invokes Python without elevated release token'):
            self.assertIn('[sys.executable, str(composer_path), "--snapshot", str(snapshot_path)]', audit_helper_content)
            self.assertIn('shell=False', audit_helper_content)
            self.assertIn('EXPECTED_SNAPSHOT_SHA256:', compose_step)
            self.assertIn('GITHUB_TOKEN: ${{ github.token }}', compose_step)
            self.assertNotIn('actions: write', composer_job)
            self.assertNotIn('pull-requests: write', composer_job)
            self.assertNotIn('pull-requests: read', composer_job)
            self.assertNotIn('RELEASE_PLEASE_TOKEN', composer_job)
        with self.subTest(msg='typesafe-jev release notes mirror the speckit-pro capture and compose jobs'):
            # The second component's jobs must differ from the audited
            # speckit-pro pair only in names, inputs, and gating, so every
            # assertion above about the pair holds for both.
            typesafe_capture = _mapping_block(content, 'capture-typesafe-jev-release-note-inputs', 2)
            typesafe_composer = _mapping_block(content, 'compose-typesafe-jev-release-notes', 2)
            # The typesafe-jev pair reads its tag and body from the
            # typesafe-jev-draft resolver, which covers both a release-please
            # run and a recovery dispatch.
            capture_renames = (
                ('capture-typesafe-jev-release-note-inputs:', 'capture-release-note-inputs:'),
                ('needs: [typesafe-jev-draft, typesafe-jev-publish]', 'needs: release'),
                ("if: ${{ always() && !cancelled() && needs.typesafe-jev-draft.result == 'success' && (needs.typesafe-jev-publish.result == 'success' || inputs.typesafe_jev_notes_only) }}", "if: ${{ always() && needs.release.outputs.release_created == 'true' }}"),
                ('needs.typesafe-jev-draft.outputs.body', 'needs.release.outputs.body'),
                ('needs.typesafe-jev-draft.outputs.tag_name', 'needs.release.outputs.tag_name'),
                ('release-note-input-typesafe-jev-', 'release-note-input-'),
            )
            composer_renames = (
                ('compose-typesafe-jev-release-notes:', 'compose-release-notes:'),
                ('needs: [typesafe-jev-draft, capture-typesafe-jev-release-note-inputs]', 'needs: [release, capture-release-note-inputs]'),
                ("if: ${{ always() && !cancelled() && needs.typesafe-jev-draft.result == 'success' }}", "if: ${{ always() && !cancelled() && needs.release.outputs.release_created == 'true' }}"),
                ('capture-typesafe-jev-release-note-inputs', 'capture-release-note-inputs'),
                ('release-note-audit-typesafe-jev-', 'release-note-audit-'),
            )
            self.assertTrue(typesafe_capture and typesafe_composer, 'missing typesafe-jev capture or compose job')
            self.assertEqual(_job_without_comments(capture_job), _job_without_comments(_renamed(typesafe_capture, capture_renames)))
            self.assertEqual(_job_without_comments(composer_job), _job_without_comments(_renamed(typesafe_composer, composer_renames)))
        with self.subTest(msg='typesafe-jev assets are built, attached, and verified on the draft before publishing'):
            release_outputs = _mapping_block(release_job, 'outputs', 4)
            self.assertTrue(_contains_all(release_outputs, ("typesafe_jev_release_created: ${{ steps.release.outputs['typesafe-jev--release_created'] }}", "typesafe_jev_tag_name: ${{ steps.release.outputs['typesafe-jev--tag_name'] }}", "typesafe_jev_body: ${{ steps.release.outputs['typesafe-jev--body'] }}")))
            draft_job = _mapping_block(content, 'typesafe-jev-draft', 2)
            assets_job = _mapping_block(content, 'typesafe-jev-assets', 2)
            publish_job = _mapping_block(content, 'typesafe-jev-publish', 2)
            self.assertEqual(['release'], _scalar_values(draft_job, 'needs', 4))
            self.assertEqual(["${{ always() && !cancelled() && (needs.release.outputs.typesafe_jev_release_created == 'true' || (github.event_name == 'workflow_dispatch' && (inputs.typesafe_jev_tag != '' || inputs.typesafe_jev_notes_only))) }}"], _scalar_values(draft_job, 'if', 4))
            self.assertEqual({'contents': 'write'}, _permission_map(draft_job))
            self.assertEqual(['python3 scripts/build-typesafe-jev-release.py resolve'], _run_commands(draft_job))
            self.assertTrue(_contains_all(draft_job, ('tag_name: ${{ steps.resolve.outputs.tag_name }}', 'body: ${{ steps.resolve.outputs.body }}', 'RECOVERY_TAG: ${{ inputs.typesafe_jev_tag }}', 'RELEASE_BODY: ${{ needs.release.outputs.typesafe_jev_body }}', 'RELEASE_TAG: ${{ needs.release.outputs.typesafe_jev_tag_name }}', 'persist-credentials: false')))
            self.assertNotIn('ref:', draft_job)
            self.assertEqual(['typesafe-jev-draft'], _scalar_values(assets_job, 'needs', 4))
            self.assertEqual(["${{ always() && !cancelled() && needs.typesafe-jev-draft.result == 'success' && !inputs.typesafe_jev_notes_only }}"], _scalar_values(assets_job, 'if', 4))
            self.assertEqual({'contents': 'write', 'id-token': 'write', 'attestations': 'write'}, _permission_map(assets_job))
            attest_step = _named_step_block(assets_job, 'Attest the build provenance of the archives')
            self.assertTrue(_contains_all(attest_step, ('id: attest', 'uses: actions/attest-build-provenance@4d101475d8b20a2381f78447822ac1eab6504dd8 # v4.2.2', 'subject-checksums: typesafe-jev-release/SHA256SUMS.txt')))
            upload_step = _named_step_block(assets_job, 'Attach the archives and provenance to the draft release')
            self.assertIn('PROVENANCE_BUNDLE: ${{ steps.attest.outputs.bundle-path }}', upload_step)
            self.assertLess(assets_job.index('build-typesafe-jev-release.py build'), assets_job.index('actions/attest-build-provenance@'))
            self.assertLess(assets_job.index('actions/attest-build-provenance@'), assets_job.index('build-typesafe-jev-release.py upload'))
            self.assertEqual(
                ['python3 scripts/check-go-module.py check', 'python3 scripts/build-typesafe-jev-release.py build', 'python3 scripts/build-typesafe-jev-release.py upload', 'python3 scripts/build-typesafe-jev-release.py verify'],
                _run_commands(assets_job),
            )
            self.assertTrue(_contains_all(assets_job, ('ref: ${{ needs.typesafe-jev-draft.outputs.tag_name }}', 'go-version-file: typesafe-jev/go.mod', 'persist-credentials: false')))
            self.assertEqual(['[typesafe-jev-draft, typesafe-jev-assets]'], _scalar_values(publish_job, 'needs', 4))
            self.assertEqual(["${{ always() && !cancelled() && needs.typesafe-jev-assets.result == 'success' }}"], _scalar_values(publish_job, 'if', 4))
            self.assertEqual(['release'], _scalar_values(publish_job, 'environment', 4))
            self.assertEqual({'contents': 'write'}, _permission_map(publish_job))
            self.assertEqual(
                ['python3 scripts/build-typesafe-jev-release.py publish', 'python3 scripts/build-typesafe-jev-release.py smoke-install'],
                _run_commands(publish_job),
            )
            self.assertNotIn('RELEASE_PLEASE_TOKEN', draft_job + assets_job + publish_job)
        with self.subTest(msg='a typesafe_jev_tag dispatch recovers an existing draft without release-please'):
            dispatch_trigger = _mapping_block(content, 'workflow_dispatch', 2)
            self.assertTrue(_contains_all(dispatch_trigger, ('typesafe_jev_tag:', 'type: string', 'required: false', 'default: ""')))
            self.assertEqual(["${{ github.event_name != 'workflow_dispatch' || (inputs.typesafe_jev_tag == '' && !inputs.typesafe_jev_notes_only) }}"], _scalar_values(release_job, 'if', 4))
            # The raw input gates two jobs and reaches only the resolver, which
            # validates the tag and the draft before any job checks it out.
            self.assertEqual(3, content.count('inputs.typesafe_jev_tag'))
            self.assertEqual(1, draft_job.count('inputs.typesafe_jev_tag }}'))
            build_helper_content = (REPO_ROOT / 'scripts' / 'build-typesafe-jev-release.py').read_text(encoding='utf-8')
            self.assertTrue(_contains_all(build_helper_content, ('RECOVERY_TAG_RE = re.compile(r"^typesafe-jev-v[0-9]+\\.[0-9]+\\.[0-9]+$")', '"release", "view", recovery_tag, "--json", "isDraft,tagName,body"', 'release.get("isDraft") is not (not notes_only)')))
        with self.subTest(msg='release-please releases typesafe-jev as its own drafted component'):
            config = json.loads(RELEASE_CONFIG_FILE.read_text(encoding='utf-8')) if RELEASE_CONFIG_FILE.is_file() else {}
            manifest_file = REPO_ROOT / '.release-please-manifest.json'
            manifest = json.loads(manifest_file.read_text(encoding='utf-8')) if manifest_file.is_file() else {}
            packages = config.get('packages') or {}
            self.assertEqual({'speckit-pro', 'typesafe-jev'}, set(packages))
            self.assertEqual(set(packages), set(manifest))
            self.assertIs(True, config.get('separate-pull-requests'))
            # Both components have release tags; an anchor SHA would only override them.
            self.assertNotIn('last-release-sha', config)
            typesafe = packages.get('typesafe-jev') or {}
            self.assertEqual('typesafe-jev', typesafe.get('component'))
            self.assertIs(True, typesafe.get('draft'))
            self.assertIs(True, typesafe.get('force-tag-creation'))
            extra_paths = {entry.get('path') for entry in typesafe.get('extra-files') or [] if isinstance(entry, dict)}
            self.assertEqual({'plugin/.claude-plugin/plugin.json', 'plugin/.codex-plugin/plugin.json', '/.agents/plugins/marketplace.json', 'plugin/shared-skills/typed-judgments/SKILL.md'}, extra_paths)
        with self.subTest(msg='release.yml is valid YAML'):
            tab_indented_step = 'name: Invalid\njobs:\n\tbuild:\n\t  runs-on: ubuntu-latest\n'
            valid_nested_step = 'name: Valid\njobs:\n  release:\n    runs-on: ubuntu-latest\n    steps:\n      - name: Publish\n        run: echo valid\n'
            under_indented_step = 'name: Invalid\njobs:\n  release:\n    runs-on: ubuntu-latest\n    steps:\n      - name: Publish\n      run: echo invalid\n'
            self.assertFalse(yaml_syntax_sane(tab_indented_step), 'stdlib YAML sanity check accepted a tab-indented workflow line')
            self.assertTrue(yaml_syntax_sane(valid_nested_step), 'stdlib YAML sanity check rejected a valid nested workflow step')
            self.assertFalse(yaml_syntax_sane(under_indented_step), 'stdlib YAML sanity check accepted an under-indented step child')
            self.assertTrue(yaml_syntax_sane(content), 'release.yml failed YAML syntax validation')
            run_commands = _run_commands(content)
            self.assertTrue(run_commands, 'release workflow has no direct dispatch steps')
            self.assertTrue(all((_is_thin_direct_dispatch(command) for command in run_commands)), f'release workflow contains shell logic or a non-direct dispatch: {run_commands}')
            self.assertTrue(_is_thin_direct_dispatch("gh pr view 123 --jq '.number | tostring'"), 'GitHub CLI --jq must not be treated as an external jq command')
            self.assertFalse(_is_thin_direct_dispatch('jq -r .number input.json'))
            self.assertFalse(_is_thin_direct_dispatch('python3 helper.py && echo unsafe'))
            self.assertFalse(_is_thin_direct_dispatch('python3 helper.py > result.json'))
            self.assertFalse(_is_thin_direct_dispatch("python3 - <<'PY'"))
            self.assertFalse(_is_thin_direct_dispatch('if python3 helper.py; then exit 1; fi'))
            self.assertFalse(_is_thin_direct_dispatch('python3 legacy.sh'))
        with self.subTest(msg='release-please-config.json exists'):
            self.assertTrue(RELEASE_CONFIG_FILE.is_file(), f'file not found: {RELEASE_CONFIG_FILE}')
        with self.subTest(msg='release-please extra-files never pre-bump generated dist trees'):
            forbidden: list[str] = []
            if RELEASE_CONFIG_FILE.is_file():
                config = json.loads(RELEASE_CONFIG_FILE.read_text(encoding='utf-8'))
                for package in (config.get('packages') or {}).values():
                    if not isinstance(package, dict):
                        continue
                    for entry in package.get('extra-files') or []:
                        raw = entry.get('path', '') if isinstance(entry, dict) else str(entry)
                        normalized = posixpath.normpath(raw.lstrip('/')).lstrip('./')
                        if normalized == 'dist' or normalized.startswith('dist/'):
                            forbidden.append(raw)
            self.assertEqual([], forbidden, 'release-please extra-files must not target dist/** payloads; scripts/refresh-release-artifacts.py owns that tree')
SPEC_DIR = REPO_ROOT / 'docs' / 'ai' / 'specs'
WORKFLOW_DIRS = (SPEC_DIR / '.process', SPEC_DIR)
COVERAGE_VALIDATOR = REPO_ROOT / 'speckit-pro' / 'skills' / 'speckit-autopilot' / 'scripts' / 'validate-autopilot-phase-coverage.py'
OVERVIEW_HEADING = '## Workflow Overview'
CRITERIA_HEADING_PREFIX = '### Phase Gates'
GATE_LINE_PREFIX = re.compile('^[ \\t]*(?:(?:[-*+]|[0-9]+\\.)[ \\t]+(?:\\[[ xX]\\][ \\t]+)?|>[ \\t]*|#{1,6}[ \\t]+)+')
HTML_COMMENT = re.compile('(?s)<!--.*?-->')
GATE_ID = 'G(?P<gate>[0-9](?:\\.5)?)'
EMPHASIS = '[ \\t*_`]*'
GATE_LABEL = '(?:Gate|GATE|gate|Result|Status|Validation|Confidence[ \\t]+[Gg]ate)'
VERDICT = '(?:PASS(?:ED)?|Pass(?:ed)?|pass(?:ed)?)(?![A-Za-z])(?![ \\t]+(?i:only|when|if|once|unless|after|requires|criteria)\\b)'
TICK = '(?:[✅✓][ \\t]*)?'
GATE_RECORD_INLINE = re.compile('(?:^|\\||\\*\\*)' + EMPHASIS + TICK + EMPHASIS + '(?:Gate[ \\t]+)?' + GATE_ID + EMPHASIS + '(?:' + GATE_LABEL + EMPHASIS + ')?[:—–-]?' + EMPHASIS + TICK + EMPHASIS + VERDICT)
GATE_RECORD_CELL = re.compile('\\|' + EMPHASIS + TICK + EMPHASIS + '(?:Gate[ \\t]+)?' + GATE_ID + EMPHASIS + '(?:' + GATE_LABEL + ')?' + EMPHASIS + '\\|[ \\t]*' + TICK + '\\*{0,2}' + VERDICT)
GATE_RECORD_JSON = re.compile('"gate"[ \\t]*:[ \\t]*"' + GATE_ID + '"[^{}]*?"pass"[ \\t]*:[ \\t]*true')
GATE_RECORD_PATTERNS = (GATE_RECORD_INLINE, GATE_RECORD_CELL, GATE_RECORD_JSON)
PHASE_GATE_IDS = {'Specify': '1', 'Clarify': '2', 'Plan': '3', 'Checklist': '4', 'Tasks': '5', 'Analyze': '6', 'Confidence Gate': '6.5', 'Implement': '7'}
ADVISORY_PHASES = frozenset({'Confidence Gate'})
TERMINAL_STATUSES = frozenset({'Complete', '✅ Complete', 'Skipped', '✅ Skipped', '⏭ Skipped', '⏭️ Skipped'})
OPEN_STATUSES = frozenset({'Pending', '⏳ Pending', 'In Progress', '🔄 In Progress', 'Blocked', '⚠ Blocked', '⚠️ Blocked'})
KNOWN_STATUSES = TERMINAL_STATUSES | OPEN_STATUSES
GATE_RECORD_POSITIVE_CASES = ('**G5 gate:** ✅ PASS — `validate-gate G5`, "63 tasks found".', 'Completed 2026-07-24. **G3: PASS** (`plan.md exists with 0 unresolved markers`).', '**Gate G1: ✅ PASS** — `validate-gate` returned', '**G2 Gate:** Passed — 0 `[NEEDS CLARIFICATION]` markers remain.', '**G2 Result:** ✅ Passed. The authoritative gate reported', '**G6:** ✅ pass — 0 CRITICAL (1 MEDIUM found and remediated via consensus).', '**G6.5 Confidence Gate**: Pass: composite 0.98', '| Gate G5 | Passed: 32 tasks found and 0 unresolved markers |', '| G5 Gate | Passed: 39 tasks found, 0 markers. |', '| G1 Gate | ✅ Passed: `spec.md` exists with 0 markers |', '| G5 Gate | ✅ PASS (37 tasks; every FR has ≥1 task) |', '| G3 gate | Passed |', '| G3 | Pass: `validate-gate.sh G3` reported `pass=true`, 0 markers |', '| G5 Validation | Passed; 28 tasks detected |', '| **G5 Status** | Pass: tasks cover implementation |', '| **G5** | ✅ pass (30 tasks, 0 markers) |', '| Gate G1 | PASS — runner validate-gate: `spec.md exists with 0 markers` |', '| **Gate G5** | PASS — runner-verified: 136 tasks found, 0 markers |', '| G7 | Passed | `run-all` passed `2937/2937` |', '{"gate":"G5","pass":true,"reason":"40 tasks found","markers":0,"task_count":40}', '- [x] **G5 gate:** ✅ PASS — 63 tasks found', '- G3 gate: PASS — `plan.md` with 0 unresolved markers', '| Total | 99 | 8 found / 8 resolved | ✅ G4 PASS (0 `[Gap]` markers) |', '**✅ G5 PASS** — 40 tasks found', '#### G1 Gate: PASS', '> **G6 gate:** PASS — 0 CRITICAL findings', '1. G7 gate: Passed')
STAGE_VALUES = ('plan', 'implement', 'full')
BASIC_INFO_HEADING = '### Basic Information'
STAGE_ROW_REJECTED_VALUES = ('planning', 'Plan', 'implementation', 'PLAN', 'full run')
STAGE_ROW_ACCEPTED_ROWS = ('| **Stage** | plan |\n', '| Stage | implement |\n', '| **Stage** | `full` |\n', '')
GATE_RECORD_NEGATIVE_CASES = ('| G7 | After Each Implementation Phase | Tests pass, manual verification complete |', '| G3 | After Plan | Architecture approved, constitution gates pass, dependencies identified |', 'reads Tasks and Analyze as Pending while the same file records G5 and G6 PASS at', '**G2 Gate:** Pass only when zero unresolved requirement markers remain.', '| Analyze | `/speckit-analyze` | Complete | 3 findings remediated; G6 ready |', 'Doctor health (after G0): 4 PASS, 1 WARN, 0 FAIL', '**G5 gate:** ❌ FAIL — 0 tasks found.', '| G6 | recommended pass once the analyzer reruns |', '{"gate":"G5","pass":false,"reason":"0 tasks found"}', '- **G2 Gate:** Pass Only when zero unresolved markers remain.', '#### G3 Gate: PASS IF the architecture review lands first')

def workflow_files(*directories: Path) -> list[Path]:
    """Every autopilot workflow markdown file, in deterministic order."""
    found: list[Path] = []
    for directory in directories:
        if not directory.is_dir():
            continue
        found.extend(directory.glob('*-workflow.md'))
    return sorted(found, key=lambda path: (path.name, str(path)))

def stage_fixture(stage_row: str) -> str:
    """A minimal workflow document carrying `stage_row` in `### Basic Information`."""
    return f'# Test Workflow\n\n{BASIC_INFO_HEADING}\n\n| Field | Value |\n|-------|-------|\n| **Branch** | `test-branch` |\n{stage_row}'

def markdown_without_comments(text: str) -> str:
    """Blank HTML comment spans while preserving line numbering.

    Mirrors the shipped validator: a commented-out example must not become
    evidence, or CI and the in-run guard would disagree about the same file.
    """
    return HTML_COMMENT.sub(lambda m: '\n' * m.group(0).count('\n'), text)

def _table_row_indexes(lines: list[str], start: int) -> list[int]:
    rows: list[int] = []
    for index in range(start, len(lines)):
        stripped = lines[index].strip()
        if stripped.startswith('|') and stripped.endswith('|'):
            rows.append(index)
        elif rows:
            break
        elif stripped.startswith('#'):
            break
    return rows

def overview_row_indexes(lines: list[str]) -> list[int]:
    """Row indexes of the '## Workflow Overview' table, header and separator included."""
    for index, line in enumerate(lines):
        if line.strip() == OVERVIEW_HEADING:
            return _table_row_indexes(lines, index + 1)
    return []

def criteria_row_indexes(lines: list[str]) -> set[int]:
    """Row indexes of every '### Phase Gates' approval-criteria table."""
    rows: set[int] = set()
    for index, line in enumerate(lines):
        if line.strip().startswith(CRITERIA_HEADING_PREFIX):
            rows.update(_table_row_indexes(lines, index + 1))
    return rows

def row_cells(line: str) -> list[str]:
    stripped = line.strip()
    return [cell.strip() for cell in stripped[1:-1].split('|')]

def gate_record_ids(line: str) -> set[str]:
    """Gate ids this line records a PASS verdict for."""
    unprefixed = GATE_LINE_PREFIX.sub('', line)
    return {match.group('gate') for pattern in GATE_RECORD_PATTERNS for match in pattern.finditer(unprefixed)}

def recorded_gates(lines: list[str], excluded: set[int]) -> dict[str, int]:
    """Map gate id -> 1-indexed line of its first PASS record outside the excluded rows."""
    found: dict[str, int] = {}
    for index, line in enumerate(lines):
        if index in excluded:
            continue
        for gate in gate_record_ids(line):
            found.setdefault(gate, index + 1)
    return found

def stage_value_errors(display: str, lines: list[str]) -> list[str]:
    """A recorded `Stage` row must read one of the three stage literals.

    Absence is legal and is not an error: it means "no run yet" and
    resolves through ordinary auto-detection. The row is read through the shared
    resolver, so this gate and the runner operation cannot disagree about what a
    given workflow file records.
    """
    value = read_only.workflow_recorded_stage(lines)
    if value is None or value in STAGE_VALUES:
        return []
    return [f"{display}: 'Stage' reads {value!r}, outside the closed stage vocabulary {list(STAGE_VALUES)}"]

def collect_errors(*directories: Path) -> dict[str, list[str]]:
    """Return each violation class as plain-English `file:line` strings."""
    missing_table: list[str] = []
    unknown_status: list[str] = []
    evidence: list[str] = []
    ordering: list[str] = []
    stage: list[str] = []
    for path in workflow_files(*directories):
        display = path.relative_to(REPO_ROOT).as_posix()
        lines = markdown_without_comments(path.read_text(encoding='utf-8')).splitlines()
        stage.extend(stage_value_errors(display, lines))
        rows = overview_row_indexes(lines)
        if len(rows) < 3:
            missing_table.append(f"{display}: no parseable '{OVERVIEW_HEADING}' table")
            continue
        excluded = set(rows) | criteria_row_indexes(lines)
        records = recorded_gates(lines, excluded)
        first_open: tuple[int, str, str] | None = None
        for index in rows[2:]:
            cells = row_cells(lines[index])
            if len(cells) < 3:
                continue
            phase, status = (cells[0], cells[2])
            number = index + 1
            if status not in KNOWN_STATUSES:
                unknown_status.append(f'{display}:{number}: {phase!r} status {status!r} is outside the closed vocabulary')
            gate = PHASE_GATE_IDS.get(phase)
            if gate is not None and gate in records and (status not in TERMINAL_STATUSES):
                evidence.append(f'{display}:{number}: {phase!r} reads {status!r} but the file records a G{gate} PASS at :{records[gate]}')
            if status in TERMINAL_STATUSES:
                if first_open is not None:
                    ordering.append(f'{display}:{number}: {phase!r} reads {status!r} after {first_open[1]!r} at :{first_open[0]} still reads {first_open[2]!r}')
            elif first_open is None and phase not in ADVISORY_PHASES:
                first_open = (number, phase, status)
    return {'missing_table': missing_table, 'unknown_status': unknown_status, 'evidence': evidence, 'ordering': ordering, 'stage': stage}

def load_coverage_validator():
    """Import the shipped phase-coverage validator so the vocabulary lock reads real bytes."""
    return load_script('speckit_autopilot_phase_coverage', COVERAGE_VALIDATOR)

class ValidateWorkflowStatusEvidence(unittest.TestCase):

    def test_workflow_status_tables_agree_with_gate_evidence(self) -> None:
        files = workflow_files(*WORKFLOW_DIRS)
        with self.subTest(msg='autopilot workflow files are discoverable'):
            self.assertTrue(files, f'no *-workflow.md files under {list(WORKFLOW_DIRS)}')
        errors = collect_errors(*WORKFLOW_DIRS)
        with self.subTest(msg='every workflow file exposes a parseable Workflow Overview table'):
            self.assertFalse(errors['missing_table'], '\n'.join(errors['missing_table']))
        with self.subTest(msg='every Workflow Overview status cell uses the closed vocabulary'):
            self.assertFalse(errors['unknown_status'], '\n'.join(errors['unknown_status']))
        with self.subTest(msg='a recorded gate PASS implies its Workflow Overview row is terminal'):
            self.assertFalse(errors['evidence'], '\n'.join(errors['evidence']))
        with self.subTest(msg='no terminal Workflow Overview row follows a non-terminal row'):
            self.assertFalse(errors['ordering'], '\n'.join(errors['ordering']))
        with self.subTest(msg='every recorded Stage row reads one of the three stage literals'):
            self.assertFalse(errors['stage'], '\n'.join(errors['stage']))
        with self.subTest(msg='the Stage vocabulary matches the shared resolver'):
            self.assertEqual(list(STAGE_VALUES), list(read_only.AUTOPILOT_STAGES), 'CI stage vocabulary drifted from the shared runner operation')
        with self.subTest(msg='a Stage row outside the closed vocabulary is reported'):
            unreported = [value for value in STAGE_ROW_REJECTED_VALUES if not stage_value_errors('fixture', stage_fixture(f'| **Stage** | {value} |\n').splitlines())]
            self.assertEqual([], unreported, f'accepted outside the vocabulary: {unreported}')
        with self.subTest(msg='a valid Stage row and an absent Stage row are both accepted'):
            rejected = [row for row in STAGE_ROW_ACCEPTED_ROWS if stage_value_errors('fixture', stage_fixture(row).splitlines())]
            self.assertEqual([], rejected, f'wrongly reported: {rejected}')
        with self.subTest(msg='gate-record matcher accepts every recorded evidence form'):
            unmatched = [case for case in GATE_RECORD_POSITIVE_CASES if not gate_record_ids(case)]
            self.assertEqual([], unmatched, '\n'.join(unmatched))
        with self.subTest(msg='gate-record matcher rejects criteria prose, citations, and FAIL records'):
            matched = [case for case in GATE_RECORD_NEGATIVE_CASES if gate_record_ids(case)]
            self.assertEqual([], matched, '\n'.join(matched))
        with self.subTest(msg='status vocabulary matches the shipped phase-coverage validator'):
            module = load_coverage_validator()
            self.assertIsNotNone(module, f'could not import {COVERAGE_VALIDATOR}')
            self.assertEqual(sorted(TERMINAL_STATUSES), sorted(module.WORKFLOW_TERMINAL_STATUSES), 'CI vocabulary drifted from the shipped validator')
            self.assertEqual(sorted(OPEN_STATUSES), sorted(module.WORKFLOW_OPEN_STATUSES), 'CI open-status vocabulary drifted from the shipped validator')
            self.assertEqual(dict(PHASE_GATE_IDS), dict(module.WORKFLOW_PHASE_GATE_IDS), 'CI phase-to-gate map drifted from the shipped validator')
            self.assertEqual(sorted(ADVISORY_PHASES), sorted(module.WORKFLOW_ADVISORY_PHASES), 'CI advisory-phase set drifted from the shipped validator')
        with self.subTest(msg='gate-record matcher matches the shipped phase-coverage validator'):
            module = load_coverage_validator()
            self.assertIsNotNone(module, f'could not import {COVERAGE_VALIDATOR}')
            self.assertEqual([pattern.pattern for pattern in GATE_RECORD_PATTERNS], [pattern.pattern for pattern in module.GATE_RECORD_PATTERNS], 'CI gate-record matcher drifted from the shipped validator')
            self.assertEqual(GATE_LINE_PREFIX.pattern, module.GATE_LINE_PREFIX_RE.pattern, 'CI line-prefix stripper drifted from the shipped validator')
            self.assertEqual(HTML_COMMENT.pattern, module.HTML_COMMENT_RE.pattern, 'CI HTML-comment handling drifted from the shipped validator')

class ValidateSupersededRunVerdicts(unittest.TestCase):
    """Required verdicts pass a cancelled run only when a same-commit run supersedes it."""

    def test_verdict_jobs_can_read_runs_and_ask_for_a_successor(self) -> None:
        jobs = [(validate_pr_checks_sentinel_WORKFLOW_FILE, 'validate-plugins')]
        jobs += [(CONTAINER_WORKFLOW_FILE, job_id) for job_id in ('linux-amd64', 'linux-arm64')]
        for path, job_id in jobs:
            with self.subTest(job=job_id):
                content = path.read_text(encoding='utf-8')
                self.assertEqual({'contents': 'read', 'actions': 'read'}, _job_permissions(content, job_id))
                self.assertIn('GITHUB_TOKEN: ${{ github.token }}', _job_block(content, job_id))
        results = RESULTS_HELPER_FILE.read_text(encoding='utf-8')
        self.assertIn('notice = superseded() if "cancelled" in results else None', results)
        sentinel = CONTAINER_DISPATCH_HELPER_FILE.read_text(encoding='utf-8')
        self.assertIn('if not passed and "cancelled" in {changes_result, heavy_result}:', sentinel)
        self.assertIn('return 0 if passed or superseded else 1', sentinel)

class ValidateSpecKitPin(unittest.TestCase):
    """The pinned Spec Kit source has one owner; no skill or agent names another."""

    def test_no_guidance_names_an_unpinned_spec_kit_source(self) -> None:
        sources = re.compile(
            r'(?:git\+https?://github\.com/github/spec-kit|'
            r'https?://github\.com/github/spec-kit(?:\.git|/archive/|/releases/download/)|'
            r'https?://codeload\.github\.com/github/spec-kit/)'
            r'[^\s`\'"<>)]*'
        )
        direct_install = re.compile(r'uv\s+tool\s+install\s+specify-cli')
        scanned = 0
        for tree in ('skills', 'codex-skills', 'agents', 'codex-agents'):
            for path in sorted((PLUGIN_ROOT / tree).rglob('*')):
                if path.suffix not in {'.md', '.toml'}:
                    continue
                scanned += 1
                with self.subTest(path=path.relative_to(PLUGIN_ROOT).as_posix()):
                    text = path.read_text(encoding='utf-8')
                    self.assertIsNone(direct_install.search(text))
                    for source in sources.findall(text):
                        self.assertEqual(source, spec_kit_pin.PINNED_SOURCE)
        self.assertGreater(scanned, 0, 'the scan found no guidance files')

    def test_install_skills_take_the_pin_from_the_runner(self) -> None:
        for skill in ('speckit-install', 'speckit-upgrade', 'speckit-scaffold-spec'):
            with self.subTest(skill=skill):
                text = (PLUGIN_ROOT / 'skills' / skill / 'SKILL.md').read_text(encoding='utf-8')
                self.assertIn('install_argv', text)
                self.assertIn('spec_kit', text)

    def test_readme_install_command_matches_the_runner_pin(self) -> None:
        text = (PLUGIN_ROOT / 'README.md').read_text(encoding='utf-8')
        self.assertIn(shlex.join(spec_kit_pin.INSTALL_ARGV), text)

    def test_dogfood_integrations_use_the_runner_pin(self) -> None:
        for integration in ('speckit', 'claude', 'codex'):
            with self.subTest(integration=integration):
                path = REPO_ROOT / '.specify' / 'integrations' / f'{integration}.manifest.json'
                self.assertEqual(json.loads(path.read_text(encoding='utf-8'))['version'], spec_kit_pin.PINNED_VERSION)

    def test_pin_scan_rejects_mutated_skill_and_agent_sources(self) -> None:
        sources = (
            'git+https://github.com/github/spec-kit@main',
            spec_kit_pin.PINNED_SOURCE + 'bad',
            'https://github.com/github/spec-kit/archive/refs/heads/main.zip',
            'https://codeload.github.com/github/spec-kit/zip/refs/heads/main',
        )
        for tree, suffix in (('skills', '.md'), ('agents', '.md'), ('codex-agents', '.toml')):
            for source in sources:
                with self.subTest(tree=tree, source=source), tempfile.TemporaryDirectory() as temporary:
                    root = Path(temporary)
                    for directory in ('skills', 'codex-skills', 'agents', 'codex-agents'):
                        (root / directory).mkdir()
                        (root / directory / 'safe.md').write_text('Read install_argv from the runner.\n', encoding='utf-8')
                    (root / tree / f'fixture{suffix}').write_text(f'Install: pipx install {source}\n', encoding='utf-8')
                    with patch.dict(globals(), PLUGIN_ROOT=root):
                        result = unittest.TestResult()
                        ValidateSpecKitPin('test_no_guidance_names_an_unpinned_spec_kit_source').run(result)
                    self.assertTrue(result.failures, 'the structural scan accepted an unpinned source')

class ValidateScaffoldPinMismatch(unittest.TestCase):
    """Scaffold records a Spec Kit pin mismatch under an item the readiness writer accepts."""

    def test_scaffold_records_a_pin_mismatch_under_a_valid_readiness_item(self) -> None:
        text = (PLUGIN_ROOT / 'skills' / 'speckit-scaffold-spec' / 'SKILL.md').read_text(encoding='utf-8')
        step0 = text.split('### 0. Ensure SpecKit CLI', 1)[1].split('### 1.', 1)[0]
        row = next(line for line in text.splitlines() if line.startswith('| `project_integration` |'))
        self.assertIn('`project_integration`', step0)
        self.assertIn('Step 6.5', step0)
        self.assertIn('spec_kit', row)
        self.assertIn('pinned_version', row)
        self.assertNotIn('other than `match`', row)
        self.assertIn('`older`, `newer` or `unreadable`', row)

# yaml_syntax_sane is shared by both workflow owners and regression tests.

def main() -> int:
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    return run_counted(suite, label="validate-ci-release-contracts")

if __name__ == "__main__":
    raise SystemExit(main())
