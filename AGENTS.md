# AGENTS.md

Guidance for AI coding agents working in this repository.

## Rule 1 — Keep this file succinct

- AGENTS.md must remain succinct, human reviewable; prefer point form and capture the idea at high level without a list of cases.

## Rule 2 — Code represents the current moment

- Comments, docstrings, and naming describe the code **as it is now** — never the history of how it got that way.
- Avoid wording that anchors the code to its own history; history belongs in commit messages, PRs, and docs.
- Bad — references code that no longer exists; meaningless to a fresh reader:

  ```python
  # ...with 405, so no custom method-override middleware is needed.
  ```

- Exception — historical context is allowed only when needed for future maintenance (upstream-bug workarounds, protocol constraints, pending upgrades), and must state a removal/change condition:

  ```python
  # Workaround: <upstream bug>. Drop this when <condition>.
  ```

## Rule 3 — Type with the highest precision

- The whole project must be typed with the highest precision possible; `Any` is prohibited.

## Rule 4 — Verify typing with the type checker

- Run the type checker through the project environment (`uv run --with pyright pyright`; settings live in `[tool.pyright]`) after typing-relevant changes and before committing; fix new type errors or justify them explicitly.

## Layering — tools and services

- Tools depend only on the public surface of the `services` package (`open_targets_platform_mcp.services.graphql` re-exports the injectable contracts and their concrete classes).
- Services never import `tools`; graph and subschema helpers shared by the schema service live under `services/graphql/helper/`.
- Only the composition root (`create_server.py`) and unit tests may deep-import service internals such as the transport plumbing in `services/graphql/client.py`.
