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

- Tools depend only on a service's public surface; services never import `tools`.
- A service may depend on another service in its concept, in one direction (schema -> transport).
- A service is one module inside its concept package (`services/<concept>/<name>_service.py`); code with a single consumer stays private to its module, anything with a second consumer becomes a service module of its own. A tool package is one `tool.py` plus its assets, and shared helpers live at the tools root.
- Production code reaches a service only through its package surface; only unit tests may import a service module's internals.
- The composition root imports a service or middleware tier by its package and never reaches a module inside it; tool components it imports one module at a time.
- The composition root owns the DI bindings; a tier's surface exposes the names those bindings need.
- Business settings are the `OTP_MCP_*` variables `fastmcp.json` declares in `deployment.env`; the composition root validates them and the services receive the settings they read.
- `test/*_layering.py` enforces the allowed import sets.
