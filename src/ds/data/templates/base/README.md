# {{name}}

{{description}}

## Try it locally

Run these commands in the folder containing this README. If setup already
created `.venv`, you can skip `uv sync`.

```sh
uv sync
uv run pytest -q
{{example}}
```

{{expected}}

## Return to this project

With the Mac installer, run `ck` from this folder.
Choose `/run` to review a local command or `/edit` to open the project in your
editor and return to your shell. Neither the menu nor an editor is required to run the commands above.

To save the test command in `RUNBOOK.md` without running it, then replay it:

```sh
ck run --add --no-run --alias tests -- uv run pytest -q
ck run tests
```

For a standalone DS installation, substitute your usual DS launcher.
