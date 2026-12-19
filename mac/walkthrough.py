"""Exercise the installed tools against a disposable wiki, never the user's live projects."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from canon_lib import ui_style as ui

KIT = Path(__file__).resolve().parent
OUT = ui.console(color="NO_COLOR" not in os.environ)
RULE = "Compare expected warehouses with reports before treating a missing delivery as zero."


def step(number: int, title: str, action: str) -> None:
    """Explain the next action before running it."""
    OUT.print()
    OUT.print(ui.labelled(f"{number} of 5", title, style="accent"))
    OUT.print(ui.hint(action))
    if sys.stdin.isatty() and "--auto" not in sys.argv:
        input("  Press Return to continue or Ctrl-C to stop ")


def require(condition: object, message: str) -> None:
    """Stop instead of narrating a result that did not happen."""
    if not condition:
        raise SystemExit(message)


def exercise(home: Path) -> None:
    """Use only the sealed kit files and local Git, with isolated settings and no credentials."""
    wiki = home / "wiki"
    source = KIT / "team-knowledge"
    manifest = (source / "PACKAGE.json").read_bytes()
    files = json.loads(manifest)["files"]
    for name, digest in files.items():
        path = source / name
        require(not path.is_symlink() and path.resolve().is_relative_to(source.resolve()), "Unexpected kit path")
        body = path.read_bytes()
        require(hashlib.sha256(body).hexdigest() == digest, "Use a fresh kit for the walkthrough: " + name)
        dest = wiki / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(body)
    (wiki / "PACKAGE.json").write_bytes(manifest)
    (wiki / "tk").chmod(0o700)
    env = {
        "HOME": str(home), "LANG": "en_US.UTF-8", "PATH": f"{Path(sys.executable).parent}:/usr/bin:/bin",
        "GIT_ALLOW_PROTOCOL": "file", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_AUTHOR_NAME": "Workshop", "GIT_COMMITTER_NAME": "Workshop", "UV_OFFLINE": "1",
        "GIT_AUTHOR_EMAIL": "demo@example.invalid", "GIT_COMMITTER_EMAIL": "demo@example.invalid",
        "DS_TK": str(wiki / "tk"),
    }

    def run(*args: str, cwd: Path = wiki) -> str:
        """Run one literal command inside the workshop."""
        job = subprocess.run(args, env=env, cwd=cwd, capture_output=True, text=True, timeout=45, check=False)
        require(not job.returncode, job.stderr or job.stdout)
        return job.stdout.strip()

    def ds(*args: str, cwd: Path = home) -> dict:
        """Read the same command result an agent sees."""
        return json.loads(run("ds-preview", "--json", *args, cwd=cwd))["data"]

    def admin(*args: str) -> str:
        """Prepare a local review, never a hosted submission."""
        return run(sys.executable, "-B", "team.py", *args)

    def merge(branch: str) -> None:
        """Simulate a separate reviewer in this disposable wiki only."""
        run("git", "merge", "--ff-only", branch)

    step(1, "Start a forecast project", "West sent no rows. Does that mean zero deliveries?")
    admin("init")
    projects = wiki / ".sources"
    run(sys.executable, "-B", "tools/seed.py", str(projects))
    merge(admin("maintain"))
    create = ["--type", "ml", "--purpose", "Missing warehouse deliveries", "--no-install", "--dir", str(projects)]
    first = ds("create", "daily-forecast", *create)
    project = projects / "daily-forecast"
    require(not first["knowledge"]["standards"], "Expected a clean policy baseline")
    state = ds("check", cwd=project)["collection"]["state"]
    require(state == "Awaiting collection", "The new project should not be published yet")
    OUT.print(ui.outcome("ok", "ds create", "daily-forecast · no accepted standards"))
    OUT.print(ui.labelled("ds check", state))

    merge(admin("maintain"))
    step(2, "Record the discovery", "The project owner saves one note. The wiki should not see it yet.")
    missing = {"East", "West"} - {"East"}
    note = ds("record", "Roster check", "--finding", "A roster catches a warehouse missing from every report.",
              "--evidence", "Replay: expected East and West, got East. Missing: " + ", ".join(missing),
              "--limits", "Daily feeds with a known roster", cwd=project / "src")
    require(note["written"] and not ds("find", "roster")["results"], "Unexpected early publication")
    local = ds("check", cwd=project)["collection"]
    path = "docs/notes/roster-check.md"
    require(local["state"] == "Published" and path in local["notes"]["local"], "Expected a local note only")
    OUT.print(ui.outcome("ok", "ds record", "West is missing"))
    OUT.print(ui.labelled("ds check", "project published · this note is still local"))
    OUT.print(ui.labelled("ds find", "no published results for roster"))

    step(3, "Review the evidence", "Simulate merging the project note, then a separate wiki review.")
    run("git", "add", "docs/notes/roster-check.md", cwd=project)
    run("git", "commit", "-qm", "Document the roster replay", cwd=project)
    review = admin("maintain")
    require(not ds("find", "roster")["results"], "Unmerged findings must stay private")
    require(path in ds("check", cwd=project)["collection"]["notes"]["committed"], "Missing pending note")
    OUT.print(ui.labelled("ds check", "committed in the project · not indexed by the wiki"))
    merge(review)
    require(path in ds("check", cwd=project)["collection"]["notes"]["collected"], "Missing published note")
    OUT.print(ui.labelled("ds check", "this exact note is now indexed"))
    hit = ds("find", "roster")["results"][0]
    require(hit["authority"] == "project evidence", "Expected evidence, not policy")
    OUT.print(ui.outcome("ok", "ds find", hit["authority"] + " · " + hit["title"]))
    OUT.print(ui.hint(hit["excerpt"]))

    step(4, "Propose a team rule", "Use the note and an independent data contract. A proposal is not policy.")
    merge(admin("propose", "expected-sites", "--type", "ml-pipeline", "--title", "Expected warehouses",
                "--rule", RULE, "--evidence", "daily-forecast:docs/notes/roster-check.md",
                "--evidence", "order-forecast:docs/contracts/daily-units.md"))
    before = ds("create", "next-forecast", *create, "--dry-run")
    require(not before["knowledge"]["standards"], "A proposal was treated as policy")
    OUT.print(ui.outcome("ok", "proposed", "still no accepted standard in the next project preview"))
    OUT.print(ui.hint(RULE))

    step(5, "Accept in a separate review", "Simulate approval and repeat the exact same preview.")
    merge(run(sys.executable, "-B", "hub.py", "propose", "expected-sites"))
    after = ds("create", "next-forecast", *create, "--dry-run")
    receipt = after["knowledge"]
    require(receipt["standards"] == {"expected-sites": 1} and RULE in after["guidance"][0][1],
            "The new project missed the rule")
    ds("create", "next-forecast", *create, "--knowledge-revision", receipt["knowledge_revision"])
    require(json.loads((projects / "next-forecast/standards.json").read_text()) == receipt, "Receipt mismatch")
    current = ds("check", cwd=project)
    require(current["collection"]["state"] == "Published" and current["changes"][0]["after"] == 1
            and not run("git", "status", "--porcelain", cwd=project),
            "The original project must report the change without a rewrite")
    OUT.print(ui.outcome("ok", "next-forecast", after["guidance"][0][1]))
    OUT.print(ui.outcome("ok", "daily-forecast", "new rule detected · original files unchanged"))


if __name__ == "__main__":
    OUT.print(ui.labelled("Local demo", "Synthetic data and simulated reviews. Nothing will be published."))
    try:
        with tempfile.TemporaryDirectory() as tmp:
            exercise(Path(tmp).resolve())
    except KeyboardInterrupt:
        sys.exit(130)
    OUT.print(ui.hint("Demo removed. Use ./ds-preview / to explore your own workspace."))
