# Review instructions

Public Claude Code and Codex plugin marketplace (`speckit-pro/`, `typesafe-jev/`, `tests/speckit-pro/`, `docs-site/`). CI and Layer 1 already enforce JSON/manifest parity, generated-artifact freshness, stdlib-only imports, `mypy.ini` helper registration, Bash/jq confinement, privacy scan, Spec Kit CLI manifest integrity, and ruff F/B/BLE rules. Focus review on judgment defects CI cannot catch.

## Important (blocking)

- **Shipped guidance overstating code:** In `speckit-pro/skills/`, `typesafe-jev/plugin/shared-skills/`, tool descriptions, or server instructions, any absolute runtime claim ("never", "always", "nothing is sent", "only when") that a code path contradicts or no test pins.
- **Check that passes on nothing:** A test or validator that succeeds on an empty glob, skipped branch, or fixture that never reaches the code under test.
- **Weaker assertion without rationale:** A test change flagged by `validate-test-changes` that asserts less than before (looser match, dropped field check, narrower case) without explaining why in the PR body.
- **Undisclosed open decision:** A behavior choice left open by the spec, ticket, or ADR (error classification, default value, retry/timeout rule) not named in a "Decisions made here" line in the PR body.
- **Unfixed quality regression:** Any unacked finding from `python3 scripts/check-ripwire-quality.py` (accept with `--quality-ack` only for genuine false positives).
- **Workflow trust boundary:** Granting `pull_request_target` write access to untrusted content or exposing secrets to fork PRs.
- **Type errors outside `mypy.ini`:** `mypy-ratchet` checks only listed modules; real type errors elsewhere still block.

## Skip

- Anything CI already enforces, generated `dist/` payloads, generated `docs-site/src/content/docs/reference/`, vendored `.specify/` content, lockfiles, `CHANGELOG.md`, and archived `specs/`.

## Style and format

- Style, naming, prose, and refactoring notes are Nit at most; roll minor nits into one summary line and suppress new style nits on re-review.
- Cite `file:line` for every behavior claim; do not post unverified inferences.
- Open the review body with a one-line tally (e.g., `2 important, 3 nits`) or `No blocking issues.`
