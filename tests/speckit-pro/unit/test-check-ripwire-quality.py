#!/usr/bin/env python3
"""Unit tests for the fail-closed ripwire arch and quality-delta gate."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parents[3]
LIB_DIR = REPO_ROOT / "tests" / "speckit-pro" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from script_loader import load_script
from test_result import run_counted

GATE = load_script("check_ripwire_quality", REPO_ROOT / "scripts" / "check-ripwire-quality.py")


class CheckRipwireQualityTests(unittest.TestCase):

    def test_clean_arch_and_zero_regressions_pass(self) -> None:
        xml = '<!-- legend: <r kind= sym= > --><quality-delta schema="ripwire.quality-delta/v1" regressions="0" gating="0"></quality-delta>'
        code, msgs = GATE.evaluate_ripwire_outputs(0, "0 violation(s)", 0, xml)
        self.assertEqual(code, 0)
        self.assertEqual(msgs, [])

    def test_non_gating_new_symbol_regression_fails_closed(self) -> None:
        xml = (
            '<quality-delta regressions="1" gating="0">'
            '<r kind="params" sym="foo.py::bar" was="0" now="6" bar="5" origin="new-symbol" p="foo.py:10"/>'
            "</quality-delta>"
        )
        code, msgs = GATE.evaluate_ripwire_outputs(0, "", 0, xml)
        self.assertEqual(code, 1)
        joined = "\n".join(msgs)
        self.assertIn("params/major/new-symbol", joined)
        self.assertIn("foo.py::bar", joined)

    def test_arch_failure_and_unparseable_output_fail_closed(self) -> None:
        code, msgs = GATE.evaluate_ripwire_outputs(2, "1 new violation", 0, "corrupt output")
        self.assertEqual(code, 1)
        joined = "\n".join(msgs)
        self.assertIn("--arch failed", joined)
        self.assertIn("missing regressions=", joined)

    def test_missing_baseline_fails_closed(self) -> None:
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(GATE.resolve_base_ref(Path(tmp), None))
            self.assertEqual(GATE.resolve_base_ref(Path(tmp), "abc123"), "abc123")


def main() -> int:
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    return run_counted(suite, label="test-check-ripwire-quality")


if __name__ == "__main__":
    raise SystemExit(main())
