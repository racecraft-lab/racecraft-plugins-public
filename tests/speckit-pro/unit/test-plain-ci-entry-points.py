#!/usr/bin/env python3
"""The plain CI-suite and PR-title scripts match their pinned runner contracts and AGENTS.md entry points."""

from __future__ import annotations

import contextlib
import io
import os
import signal
import subprocess
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[3]
for directory in (REPO_ROOT / "scripts", REPO_ROOT / "speckit-pro", REPO_ROOT / "tests" / "speckit-pro" / "lib"):
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))

from script_loader import load_script  # noqa: E402
from speckit_pro_runner.suite_checkout_lock import SuiteLock  # noqa: E402
from test_result import run_counted  # noqa: E402

TITLE = "chore(repo): plain entry points for the CI suite and title gate"
BASE_ENV = {"KEEP_ME": "yes", "PATH": "inherited-path"}
EXPECTED_RAW_COMMANDS: dict[str, tuple[dict[str, str], Path, str]] = {
    "CI suite:": (
        {
            "SPECKIT_SKIP_TOOLCHAIN_CHECK": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_SYSTEM": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "PYTHONPATH": str(REPO_ROOT / "speckit-pro"),
        },
        REPO_ROOT / "tests/speckit-pro/unit/fixtures/runner-gates/requests/run-ci-suite.json",
        "python3 scripts/run-ci-suite.py",
    ),
    "PR title |": (
        {
            "TITLE": TITLE,
            "PYTHONPATH": str(REPO_ROOT / "speckit-pro"),
        },
        REPO_ROOT / "tests/speckit-pro/unit/fixtures/runner-gates/requests/validate-pr-title-live.json",
        "python3 scripts/check-pr-title.py '<title>'",
    ),
}


def documented_raw_command(check: str) -> tuple[dict[str, str], bytes]:
    """Return the pinned child environment and request bytes, verifying AGENTS.md documents the plain entry point."""
    environment, request_path, entry_point = EXPECTED_RAW_COMMANDS[check]
    documentation = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
    if entry_point not in documentation:
        raise AssertionError(f"{check}: plain entry point {entry_point!r} is missing from AGENTS.md")
    return dict(environment), request_path.read_bytes()


def completed(code: int = 0) -> subprocess.CompletedProcess[bytes]:
    return subprocess.CompletedProcess(args=[], returncode=code)


class PlainEntryPointCase(unittest.TestCase):
    script_name = ""
    module_name = ""
    documented_check = ""
    argv: list[str] = []

    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_script(cls.module_name, REPO_ROOT / "scripts" / cls.script_name)

    def suite_lock_patch(self):
        return contextlib.nullcontext()

    def run_script(self, argv: list[str], code: int = 0, base: dict[str, str] | None = None):
        with mock.patch.dict(os.environ, BASE_ENV if base is None else base, clear=True):
            with mock.patch.object(
                self.module.subprocess, "run", return_value=completed(code)
            ) as run, self.suite_lock_patch():
                status = self.module.main(argv)
        return status, run

    def assert_runner_invocation(self, run) -> None:
        self.assertEqual(run.call_args.args[0], [sys.executable, "-m", "speckit_pro_runner"])
        self.assertEqual(Path(run.call_args.kwargs["cwd"]), REPO_ROOT)
        self.assertIs(run.call_args.kwargs["shell"], False)

    def assert_env_adds_exactly(self, run, raw_env: dict[str, str]) -> None:
        self.assertEqual(run.call_args.kwargs["env"], BASE_ENV | raw_env)

    def test_overrides_existing_variables_without_changing_the_parent(self) -> None:
        raw_env, _ = documented_raw_command(self.documented_check)
        base = BASE_ENV | dict.fromkeys(raw_env, "old-value")
        with mock.patch.dict(os.environ, base, clear=True):
            _, run = self.run_script(self.argv, base=base)
            self.assertEqual(dict(os.environ), base)
        self.assertEqual(run.call_args.kwargs["env"], base | raw_env)

    def test_returns_shell_status_for_a_child_killed_by_a_signal(self) -> None:
        for signum in (signal.SIGTERM, signal.SIGINT):
            with self.subTest(signum=signum):
                status, _ = self.run_script(self.argv, code=-signum)
                self.assertEqual(status, 128 + signum)


class RunCiSuiteTests(PlainEntryPointCase):
    script_name = "run-ci-suite.py"
    module_name = "run_ci_suite_script"
    documented_check = "CI suite:"

    def suite_lock_patch(self):
        # The suite running this test already holds the lock on this checkout.
        return mock.patch.object(
            self.module, "hold_suite_lock", return_value=contextlib.nullcontext(SuiteLock())
        )

    def test_sends_the_same_request_the_raw_command_reads(self) -> None:
        _, run = self.run_script([])
        _, request = documented_raw_command(self.documented_check)
        self.assertEqual(run.call_args.kwargs["input"], request)

    def test_child_environment_sets_exactly_the_raw_command_variables(self) -> None:
        _, run = self.run_script([])
        raw_env, _ = documented_raw_command(self.documented_check)
        self.assert_env_adds_exactly(run, raw_env)

    def test_runs_the_runner_module_from_the_repository_root(self) -> None:
        _, run = self.run_script([])
        self.assert_runner_invocation(run)

    def test_returns_the_runner_exit_status(self) -> None:
        for code in (0, 1, 3, 255):
            with self.subTest(code=code):
                status, _ = self.run_script([], code=code)
                self.assertEqual(status, code)


class CheckPrTitleTests(PlainEntryPointCase):
    script_name = "check-pr-title.py"
    module_name = "check_pr_title_script"
    documented_check = "PR title |"
    argv = [TITLE]

    def test_builds_the_request_the_raw_command_reads(self) -> None:
        _, run = self.run_script([TITLE])
        _, request = documented_raw_command(self.documented_check)
        self.assertEqual(run.call_args.kwargs["input"], request)

    def test_child_environment_sets_exactly_the_raw_command_variables(self) -> None:
        _, run = self.run_script([TITLE])
        raw_env, _ = documented_raw_command(self.documented_check)
        self.assert_env_adds_exactly(run, raw_env)

    def test_runs_the_runner_module_from_the_repository_root(self) -> None:
        _, run = self.run_script([TITLE])
        self.assert_runner_invocation(run)

    def test_returns_the_runner_exit_status(self) -> None:
        for code in (0, 1, 3, 255):
            with self.subTest(code=code):
                status, _ = self.run_script([TITLE], code=code)
                self.assertEqual(status, code)

    def test_requires_exactly_one_title(self) -> None:
        for argv in ([], [TITLE, TITLE]):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.module.main(argv)


if __name__ == "__main__":
    suite = unittest.TestSuite(
        unittest.defaultTestLoader.loadTestsFromTestCase(case)
        for case in (RunCiSuiteTests, CheckPrTitleTests)
    )
    raise SystemExit(run_counted(suite, label="test-plain-ci-entry-points"))
