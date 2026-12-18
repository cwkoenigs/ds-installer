"""Transfer a clean installer clone, not a project or wiki, to a private GitLab origin."""

import argparse
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import update

ROOT = update.HERE
MAIN = "refs/heads/main"


def show(label, value):
    value = str(value)
    if value.startswith(str(Path.home()) + "/"):
        value = "~/" + value[len(str(Path.home())) + 1 :]
    print(
        textwrap.fill(
            value,
            width=80,
            initial_indent=f"  {label:<13}",
            subsequent_indent=" " * 15,
            break_on_hyphens=False,
        ),
        flush=True,
    )


def git(*args, env=None, optional=False, cwd=ROOT):
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    if optional and result.returncode == 1:
        return ""
    if result.returncode:
        raise ValueError(
            f"Git {args[0]} failed. Check the tools clone, VPN and GitLab permissions."
        )
    return result.stdout.rstrip("\n")


def checkout():
    if (
        not (ROOT / ".git").is_dir()
        or (ROOT / ".git").is_symlink()
        or git("remote") != "origin"
    ):
        raise ValueError(
            "Use a fresh installer clone with only origin. No other remotes will be removed."
        )
    if (
        git("symbolic-ref", "-q", "HEAD") != MAIN
        or git("rev-parse", "--is-shallow-repository") != "false"
        or git("rev-parse", "--symbolic-full-name", "@{u}") != "refs/remotes/origin/main"
        or git("rev-parse", "HEAD") != git("rev-parse", "refs/remotes/origin/main")
        or git("status", "--porcelain")
    ):
        raise ValueError(
            "Use a clean, full installer clone on main with no unpublished edits or commits."
        )
    origin = git("config", "--local", "--get-all", "remote.origin.url")
    if (
        git("remote", "get-url", "--all", "origin") != origin
        or git("remote", "get-url", "--push", "--all", "origin") != origin
        or git(
            "config",
            "--get-regexp",
            r"^(remote\.origin\.(pushurl|push|mirror)|remote\.pushdefault|branch\.main\.pushremote)$",
            optional=True,
        )
    ):
        raise ValueError("Unexpected fetch or push settings. Use a fresh installer clone.")
    return origin, git("rev-parse", "HEAD")


def wiki_targets(folder):
    """Only inspect local workstation routing. A pending wiki may also be empty."""
    if not (folder / ".git").exists():
        return
    settings = (
        Path(git("rev-parse", "--absolute-git-dir", cwd=folder)) / "team-knowledge-reader.conf"
    )
    origin = git("config", "--local", "--get", "remote.origin.url", cwd=folder, optional=True)
    if origin:
        yield origin
    if settings.is_file():
        for key in ("reader", "checkout"):
            value = git(
                "config",
                "--file",
                str(settings),
                "--get",
                "teamknowledge." + key,
                optional=True,
            )
            if value and key == "reader":
                yield json.loads(value)["url"]
            elif value and (Path(value) / ".git").exists():
                yield git(
                    "config", "--local", "--get", "remote.origin.url", cwd=value, optional=True
                )


def project_key(url):
    # SSH and HTTPS can point to the same project. Do not contact a wiki to check.
    return (
        url.split("://")[-1]
        .split("@")[-1]
        .replace(":", "/", 1)
        .rstrip("/")
        .removesuffix(".git")
        .lower()
    )


def destination(url, env, commit):
    update.check_route(url, ROOT, env)
    refs = git("ls-remote", "--refs", url, env=env)
    if not refs:
        return "empty"
    if refs == f"{commit}\t{MAIN}":
        return "already copied"
    raise ValueError(
        "GitLab is not empty. Use a separate blank tools project, without a README."
    )


def main():
    parser = argparse.ArgumentParser(prog="sh install.sh --gitlab", description=__doc__)
    parser.add_argument("url", nargs="?", help="GitLab tools clone URL, HTTPS or SSH")
    parser.add_argument(
        "--dry-run", action="store_true", help="check the clone and destination only"
    )
    args = parser.parse_args()
    origin, commit = checkout()
    print("  GitLab handoff · tools only")
    target = args.url
    if not target and update.tool_url(origin) != update.SOURCE:
        target = origin
    if not target:
        print("  Already cloned the wiki? Cancel and run tk adopt . inside it.")
        if not sys.stdin.isatty():
            raise ValueError("Supply the GitLab tools project URL, not the wiki.")
        target = input("  Blank GitLab tools project URL (Return cancels):\n  ").strip()
        if not target:
            print("  cancelled · nothing changed")
            return
    url = update.tool_url(target)
    if (
        url == update.SOURCE
        or url.removesuffix(".git").split("/")[-1].lower() == "team-knowledge"
    ):
        raise ValueError(
            "Use a separate private GitLab tools repository, not GitHub or the wiki."
        )
    if origin != url and update.tool_url(origin) != update.SOURCE:
        raise ValueError(
            "This clone has another owner. Start from a clean public installer clone."
        )
    # Reuse the active installation. For a first install use the caller's actual folder.
    base = update.locate(optional=True)
    workspace = base.parent if base else Path(os.environ["DS_INSTALL_ROOT"])
    release = update.active(base) if base else None
    if release and update.source_for(release) not in (update.SOURCE, url):
        raise ValueError(
            "This installation belongs to another tools repository. Check tk where."
        )
    wiki = release / "team-knowledge" if release else workspace / "team-knowledge"
    if any(project_key(url) == project_key(target) for target in wiki_targets(wiki)):
        raise ValueError("That is the selected wiki. Use a separate private tools repository.")
    env = update.private_env(url)
    state = destination(url, env, commit)
    show("tools", ROOT)
    show("GitLab", url)
    show("destination", state)
    show("workspace", workspace)
    print("  transfer     installer main and its history, not your projects or wiki")
    print("  updates      ck and tk will use this GitLab project instead of GitHub")
    if args.dry_run:
        print("  preview only · nothing changed")
        return
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ValueError("Use an interactive Terminal to confirm the handoff.")
    if (
        input("  Confirm the project is private. Type MOVE or press Return to cancel: ").strip()
        != "MOVE"
    ):
        print("  cancelled · nothing changed")
        return
    if checkout() != (origin, commit) or destination(url, env, commit) != state:
        raise ValueError("The source or destination changed. Review it again.")
    if state == "empty":
        try:
            git("push", "--no-follow-tags", url, f"{commit}:{MAIN}", env=env)
        except (ValueError, subprocess.TimeoutExpired):
            raise ValueError(
                "Push not confirmed. Check GitLab and retry the same command; origin is unchanged."
            ) from None
    if destination(url, env, commit) != "already copied" or checkout() != (
        origin,
        commit,
    ):
        raise ValueError(
            "Could not verify main. Inspect GitLab before retrying. No local switch."
        )
    if origin != url:
        git("remote", "set-url", "origin", url)
    if checkout() != (url, commit):
        raise ValueError("Check git remote -v before making further changes.")
    print(
        "  verified     main is on GitLab · origin now fetches and pushes there",
        flush=True,
    )
    settings = dict(os.environ)
    settings.pop("DS_UPDATE_FROM", None)
    if release:
        settings["DS_UPDATE_FROM"] = str(release)
        settings["DS_HANDOFF_TO"] = url
    command = ["sh", str(ROOT / "install.sh")]
    if release:
        command.append("--local")
    try:
        show("setup", "checking both commands · keeping wiki files and projects")
        # Keep dependency resolution noise out of the handoff. Preserve setup guidance.
        installed = subprocess.run(
            command, cwd=workspace, env=settings, text=True, capture_output=True
        )
        if installed.returncode:
            print("\n".join(installed.stderr.splitlines()[-5:]), file=sys.stderr)
            raise ValueError
        if not release:
            for line in installed.stdout.splitlines():
                if line.startswith(
                    ("Open a new Terminal", "Use in this tab:", "Add this line", "Your agent")
                ):
                    print(line)
    except (OSError, ValueError):
        raise ValueError(
            "GitLab has the tools, but setup failed. Fix the error and rerun --gitlab before updating."
        ) from None
    if update.source_for(update.active(workspace / "ds-work")) != url:
        raise ValueError("Check tk where. The installed source could not be verified.")
    print("  ready        GitLab now supplies ck and tk updates")
    print("  next         tk where checks the tools · tk status checks the wiki")


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        sys.exit("Handoff interrupted. Check git remote -v and tk where before retrying.")
    except (KeyError, TypeError):
        sys.exit("Handoff stopped: check your wiki selection with tk status.")
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        sys.exit(f"Handoff stopped: {error}")
