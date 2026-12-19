# Agent guidance for {{name}}

- Put reusable code in `src/{{pkg}}/`, exploration in `notebooks/`, entry points in `scripts/`.
- Run `uv run pytest` before proposing a change. Keep the smoke tests deterministic.
- Never write credentials into this repository, a notebook output, or `RUNBOOK.md`.
