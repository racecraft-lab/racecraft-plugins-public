# Repository Agent Instructions

Public Claude Code and Codex marketplace shipping two plugins:
- `speckit-pro/`: skills (`skills/`), agents (`agents/`), hooks (`hooks/`), Python runner (`speckit_pro_runner/`), installed from `dist/`.
- `typesafe-jev/`: Go MCP server (`cmd/evaluate/`) and shipped plugin (`plugin/`), no generated payload.
- `tests/speckit-pro/`: repository-only test suite (layers declared in `suite-manifest.json`).
- `docs-site/`: Starlight docs site (Node >= 22.12, pnpm).

## Verification Commands (run from repository root)

| Check | Command |
| --- | --- |
| Full CI suite (layers 1, 4, 5, 6, 7) | `python3 scripts/run-ci-suite.py` |
| Quick suite (layers 1, 4, 5; `--layer 1|4|5|6`) | `python3 tests/speckit-pro/run-all.py` |
| Go checks (`typesafe-jev`) | `python3 scripts/check-go-module.py check` |
| Python lint & type ratchet | `python3 scripts/run-python-lint.py run ruff` and `run mypy` |
| Generated-artifact drift (commit first) | `python3 scripts/refresh-release-artifacts.py --check` |
| Docs reference drift | `pnpm --dir docs-site reference:check` |
| Architecture & quality gate (when `ripwire` is installed) | `python3 scripts/check-ripwire-quality.py` |

## Generated Artifacts (regenerate, never hand-edit)

- Plugin source, runner `.py`, or manifest changes: `python3 scripts/refresh-release-artifacts.py`
- Rendered Codex skill or agent instruction changes: `python3 scripts/refresh-codex-instruction-inventory.py`
- Reference input or `tests/speckit-pro/` changes: `pnpm --dir docs-site reference:generate`
- Commit generated outputs alongside their source changes.

## Hard Repo Constraints (Not Caught By Every Local Check)

- **Ask first** before running `scripts/refresh-local-plugin.py` (modifies user-scope plugin installs).
- **Single-source host skills:** edit `speckit-pro/skills/` with `<!-- host:claude|codex: reason -->` blocks (`host_skills.py`); never duplicate a skill into `codex-skills/` or hand-edit `codex-agents/*.toml` or `dist/`.
- **Single-owner runner helpers:** put each new helper in its own module under `speckit-pro/speckit_pro_runner/helpers/` and add it to `mypy.ini`.
- **Fail closed:** missing, unreadable, or unparseable evidence yields failure or explicit unknown, never a pass.
- **Third-party evaluation tools (Jev):** advisory only; never send secrets or local paths.
- **Pull requests:** open every PR with `gh-stack` (`gh stack submit --auto`), validate title `<type>(<lowercase-scope>): <description>` with `python3 scripts/check-pr-title.py '<title>'`, fill the `release-note` fence for `feat`/`fix` PRs, merge multi-PR stacks with `gh stack merge <pr> --yes` and 1-PR stacks with `gh pr merge --squash`.
- **Phase lock:** only take `ready-for-agent` issues; never remove `phase-locked` by hand.
