#!/usr/bin/env python3
"""Fail-closed repository quality gate over ripwire --arch and --quality-delta.

ripwire --quality-delta exits 0 when only non-gating rows (new-symbol complexity,
params, verbosity, or minor manifest growth) appear. This gate fails closed on ANY
unacked <r .../> row in the range, printing each finding so regressions are fixed
(or explicitly acked via --quality-ack for genuine false positives) before done.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
import re
import shutil
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
ROW_RE = re.compile(r"<r\s+([^>]+?)/?>")
ATTR_RE = re.compile(r'([a-zA-Z0-9_-]+)="([^"]*)"')
REGRESSIONS_RE = re.compile(r'regressions="(\d+)"')


@dataclass(frozen=True)
class QualityRow:
    kind: str
    sym: str
    path: str
    severity: str
    origin: str


def parse_quality_rows(xml_output: str) -> list[QualityRow]:
    """Parse every unacked <r .../> regression row from ripwire XML output."""
    cleaned = COMMENT_RE.sub("", xml_output)
    rows: list[QualityRow] = []
    for match in ROW_RE.finditer(cleaned):
        attrs = dict(ATTR_RE.findall(match.group(1)))
        rows.append(
            QualityRow(
                kind=attrs.get("kind", "unknown"),
                sym=attrs.get("sym") or attrs.get("members", "<unknown>"),
                path=attrs.get("p", ""),
                severity=attrs.get("sev", "major"),
                origin=attrs.get("origin", "preexisting-worse"),
            )
        )
    return rows


def parse_regression_count(xml_output: str) -> int | None:
    match = REGRESSIONS_RE.search(xml_output)
    return int(match.group(1)) if match is not None else None


def resolve_base_ref(repo_root: Path, explicit_base: str | None) -> str | None:
    if explicit_base:
        return explicit_base
    for candidate in ("origin/main", "main"):
        proc = subprocess.run(
            ["git", "merge-base", candidate, "HEAD"],
            cwd=repo_root,
            text=True,
            capture_output=True,
            shell=False,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    return None


def evaluate_ripwire_outputs(
    arch_rc: int,
    arch_out: str,
    qd_rc: int,
    qd_out: str,
) -> tuple[int, list[str]]:
    """Return (exit_code, messages) failing closed on any arch or quality-delta finding."""
    messages: list[str] = []
    if arch_rc != 0:
        messages.append(f"ripwire --arch failed (exit {arch_rc}): {arch_out.strip()[:300]}")
    rows = parse_quality_rows(qd_out)
    declared = parse_regression_count(qd_out)
    if qd_rc != 0 and not rows:
        messages.append(f"ripwire --quality-delta failed (exit {qd_rc}) with no parsed rows")
    if declared is None:
        messages.append("ripwire --quality-delta output missing regressions= header (fail closed)")
    elif declared > 0 or rows:
        messages.append(
            f"ripwire --quality-delta reported {max(declared, len(rows))} unacked regression(s):"
        )
        for row in rows:
            messages.append(
                f"  - [{row.kind}/{row.severity}/{row.origin}] {row.sym} ({row.path})"
            )
        messages.append(
            "Fix each real regression, or ack genuine false positives with ripwire . --quality-ack=\"<reason>\"."
        )
    return (1 if messages else 0), messages


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", help="Base ref for --quality-delta=<base>..HEAD")
    parser.add_argument("--repo-root", type=Path, default=REPO_ROOT)
    args = parser.parse_args(argv)

    if shutil.which("ripwire") is None:
        print("ripwire is not installed on PATH; skipping optional local gate.", file=sys.stderr)
        return 0

    base = resolve_base_ref(args.repo_root, args.base)
    if base is None:
        print(
            "could not resolve merge-base against origin/main or main; pass --base <ref> (fail closed).",
            file=sys.stderr,
        )
        return 1
    arch = subprocess.run(
        ["ripwire", ".", "--arch=.ripwire_arch_rules"],
        cwd=args.repo_root,
        text=True,
        capture_output=True,
        shell=False,
        check=False,
    )
    qd = subprocess.run(
        ["ripwire", ".", f"--quality-delta={base}..HEAD", "--legend=compact"],
        cwd=args.repo_root,
        text=True,
        capture_output=True,
        shell=False,
        check=False,
    )
    code, messages = evaluate_ripwire_outputs(
        arch.returncode,
        arch.stdout + arch.stderr,
        qd.returncode,
        qd.stdout,
    )
    if code == 0:
        print(f"ripwire quality gate passed (arch=0, quality-delta {base[:10]}..HEAD regressions=0)")
        return 0
    for line in messages:
        print(line, file=sys.stderr)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
