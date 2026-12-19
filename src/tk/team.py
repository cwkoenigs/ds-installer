#!/usr/bin/env python3
"""First run, administration and scheduled maintenance. No package installation for readers."""

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

import health
import hub
import knowledge as k
import library
import onboard
import portal
from providers import destination, namespace
from safety import safe_origin

ROOT = k.ROOT


def init():
    """Initialize a verified extracted bundle. Never adopt or stage unrelated files."""
    if (ROOT / ".git").exists():
        if Path(k.git(ROOT, "rev-parse", "--show-toplevel")).resolve() != ROOT:
            raise ValueError("Not a standalone knowledge checkout.")
        k.published(ROOT)
        return "Checkout ready"
    if not (ROOT / "PACKAGE.json").is_file():
        raise ValueError("Extract an intact release or use a Git clone.")
    files = package_files(ROOT)
    branch = k.config(ROOT)["knowledge"]["branch"]
    with tempfile.TemporaryDirectory(dir=ROOT) as temp:
        tmp = Path(temp)
        # Match the mode of the extracted command; the staged index becomes this folder's index.
        executable = "team.py" in files and bool((ROOT / "team.py").stat().st_mode & 0o111)
        initial_commit(tmp, files, branch, executable_team=executable)
        if (ROOT / ".git").exists():
            raise ValueError("Another setup has initialized this folder.")
        (tmp / ".git").rename(ROOT / ".git")
    return "Initialized " + branch + " from the verified file list"


def package_files(root, *, checksum=None):
    """Read the exact bytes covered by the installer manifest, never walk the checkout."""
    manifest = root / "PACKAGE.json"
    raw = manifest.read_bytes()
    if manifest.is_symlink() or (checksum and hashlib.sha256(raw).hexdigest() != checksum):
        raise ValueError("Modified package checksum. Rerun the installer.")
    enclosing = next((p for p in root.parents if (p / ".git").exists()), None)
    if enclosing:
        # The Mac installer may itself be a Git checkout. Only its isolated,
        # ignored tool tree is eligible, never a visible folder of tracked code.
        tools = next((p for p in root.parents if p.name == "ds-work"), None)
        if (not tools or enclosing not in tools.parents or not (tools / ".install.lock").is_file()
                or subprocess.run(["git", "-C", str(enclosing), "check-ignore", "--quiet", "--",
                                   str(tools / "releases")], check=False, capture_output=True).returncode
                or k.git(enclosing, "ls-files", "--", str(tools))):
            raise ValueError("Extract outside an existing repository.")
    files = {}
    for name, sha in json.loads(raw)["files"].items():
        path = root / name
        if (
            not re.fullmatch(r"[a-zA-Z0-9_.\-/]+", name)
            or Path(name).is_absolute()
            or ".." in Path(name).parts
            or ".git" in Path(name).parts
            or path.is_symlink()
            or root not in path.resolve().parents
            or not path.is_file()
        ):
            raise ValueError("Release file missing or modified: " + name)
        body = path.read_bytes()
        if hashlib.sha256(body).hexdigest() != sha:
            raise ValueError("Release file missing or modified: " + name)
        files[name] = body
    return files


def initial_commit(tmp, files, branch, *, executable_team=False):
    """Initialize just the supplied starter files in a new, empty staging directory."""
    k.git(tmp, "init", "-q", "--template=", "-b", branch)
    for name, body in files.items():
        f = tmp / name
        f.parent.mkdir(exist_ok=True, parents=True)
        f.write_bytes(body)
    k.git(tmp, "-c", "core.autocrlf=false", "add", "-f", "--", *files)
    scripts = ["Start.command", "Preview.command", "start.sh", "tk", "tools/askpass"]
    if executable_team:
        scripts.append("team.py")
    for script in scripts:
        if script in files:
            k.git(tmp, "update-index", "--chmod=+x", script)
    identity = {f"GIT_{role}_{field}": value for role in ("AUTHOR", "COMMITTER")
                for field, value in (("NAME", "Team Knowledge"), ("EMAIL", "setup@example.invalid"))}
    subprocess.run(
        ["git", "-C", str(tmp), "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
         "commit", "-qm", "Initialize reviewed knowledge bundle"],
        check=True, env={**os.environ, **identity},
    )
    k.check(tmp, "HEAD")


def configure(args):
    k.published(ROOT)
    if k.git(ROOT, "status", "--porcelain", "--", "knowledge.toml"):
        raise ValueError(
            "Existing configuration edits have not been committed. Review them before configuring again."
        )
    old = k.config(ROOT)
    repo = namespace(args.repo)
    scope = namespace(args.namespace or repo.rsplit("/", 1)[0])
    if args.provider == "github" and "/" in scope:
        raise ValueError("Expected a GitHub organization or user.")
    if args.provider == "gitlab" and args.personal:
        raise ValueError("Use a GitLab group or subgroup.")
    if args.discover and args.source:
        raise ValueError("Select explicit sources or discovery, not both.")
    tracking = {}
    refs = library.catalog(ROOT, k.published(ROOT))
    labels = {r["source"] for r in refs.values()}
    for pair in args.track:
        label, sep, origin = pair.partition("=")
        if not sep or label not in labels or label in tracking:
            raise ValueError("Use --track LABEL=namespace/repo once per existing imported label.")
        tracking[label] = namespace(origin)
    if not args.discover and not args.source and not tracking:
        raise ValueError("Supply --source, --track or explicitly choose --discover.")
    if args.site:
        safe_origin(args.site, path=True)
    if not re.fullmatch(r"[\w .·&-]{1,80}", args.title):
        raise ValueError("Invalid team title")
    branch = args.branch or old["knowledge"]["branch"]
    if args.provider == "gitlab":
        safe_origin(os.getenv("GITLAB_URL", "https://gitlab.com"))
    content = hosted_settings(args, repo, scope, branch, tracking, old.get("review", {}).get("stale_days", 180))
    cfg = tomllib.loads(content)
    k.validate_config(cfg)
    if set(args.source) & set(args.exclude):
        raise ValueError("A source cannot be both included and excluded.")
    if subprocess.run(
        ["git", "check-ref-format", "--branch", branch], capture_output=True, check=False
    ).returncode:
        raise ValueError("Invalid branch")
    with tempfile.NamedTemporaryFile(mode="w", dir=ROOT, delete=False) as f:
        f.write(content)
    os.replace(f.name, ROOT / "knowledge.toml")
    return "Prepared knowledge.toml. Review and commit it on the matching branch before enabling CI. Nothing pushed."


def hosted_settings(args, repo, scope, branch, tracking, stale_days=180):
    """Render the same configuration for first publication and later admin changes."""
    q = json.dumps
    content = f"""[knowledge]
title = {q(args.title)}
branch = {q(branch)}
repository = {q(repo)}
gitlab_url = {q(os.getenv("GITLAB_URL", "https://gitlab.com").rstrip("/") if args.provider == "gitlab" else "")}
url = {q(args.site.rstrip("/"))}

[collection]
provider = {q(args.provider)}
kind = {q("user" if args.personal else "org")}
namespace = {q(scope)}
repositories = {q(sorted(set(args.source)))}
exclude = {q(sorted(set(args.exclude)))}
discover = {str(args.discover).lower()}
max_file_bytes = 524288

[creation]
directory = "../projects"
github_owner = {q(scope if args.provider == "github" else "")}
github_kind = {q("user" if args.personal else "org")}
gitlab_namespace = {q(scope if args.provider == "gitlab" else "")}

[review]
stale_days = {stale_days}
"""
    if tracking:
        content += "\n[reference_sources]\n" + "".join(
            f"{q(label)} = {q(origin)}\n" for label, origin in sorted(tracking.items())
        )
    return content


def doctor(*, repair=False, online=False, site=False):
    cfg = k.config(ROOT)
    ref = k.published(ROOT)
    data = k.check(ROOT, ref)
    refs = library.catalog(ROOT, ref)
    report = {
        "branch": cfg["knowledge"]["branch"],
        "revision": ref,
        "provider": cfg["collection"]["provider"],
        "references": len(refs),
        "reference_flags": {
            key: v for key, v in library.flags(refs, cfg.get("review", {}).get("stale_days", 180)).items() if v
        },
        "accepted": sum(r["status"] == "accepted" for r in k.rules(ROOT, ref).values()),
        "projects": len(data["projects"]),
        "topics": len(data["topics"]),
    }
    bad = hub.damaged(ROOT, ref, data)
    report["index_issues"] = bad
    if bad and repair:
        report["repair_branch"] = hub.repair()
    if online:
        revision = k.verified_revision(ROOT)
        if revision != ref:
            raise ValueError("Local default branch is behind or divergent. Update the trusted checkout.")
        if cfg["collection"]["provider"] != "local":
            destination(cfg)
            report["destination"] = "private; protected default branch"
        projects, changes = hub.scan(cfg, ROOT, data["projects"])
        report.update(
            reachable_projects=len(projects),
            changed_documents=len(changes),
            tracked_libraries=len(cfg.get("reference_sources", {})),
            changed_references=len(library.refresh(cfg, refs)),
        )
    if site:
        output = ROOT / "public"
        if not health.valid(output, ref) and repair and not bad:
            portal.build(ref=ref)
            report["rebuilt_site"] = True
        report["site_valid"] = health.valid(output, ref)
    return report


def maintain(submit=False, *, register_source=None):
    if register_source is not None and not submit:
        raise ValueError("Use the protected wiki workflow for registration or team.py register for a local plan.")
    cfg = k.config(ROOT)
    if k.git(ROOT, "status", "--porcelain", "--", "knowledge.toml"):
        raise ValueError("Commit the reviewed configuration before collecting.")
    if submit:
        if (
            not cfg["knowledge"].get("repository")
            or os.environ.get("KNOWLEDGE_REPO") != cfg["knowledge"]["repository"]
            or os.environ.get("KNOWLEDGE_HOST") != cfg["collection"]["provider"]
        ):
            raise ValueError("CI host or target does not match the reviewed configuration.")
        if cfg["collection"]["provider"] == "local":
            raise ValueError("Local profile cannot publish.")
        if k.git(ROOT, "rev-parse", "HEAD") != k.published(ROOT):
            raise ValueError("Run CI on the verified default commit only.")
        if register_source is not None:
            return onboard.register(register_source, submit=True, root=ROOT, from_ci=True)
        host, remote, sha = destination(cfg)
        if sha != k.published(ROOT):
            raise ValueError("Knowledge branch advanced; rerun on the current revision.")
        pending = host.open_review(remote, cfg["knowledge"]["branch"])
        if pending:
            return "Existing review: " + pending
    # Never guess past an invalid policy or lost source. Fix mechanical drift separately.
    action = hub.repair(ROOT, submit=submit)
    if action:
        return action
    if cfg.get("reference_sources"):
        base = k.published(ROOT)
        selected = library.refresh(cfg, library.catalog(ROOT, base))
        if selected:
            # Check the full source scope before opening any review.
            hub.scan(cfg, ROOT, k.read(ROOT, base, "state/manifest.json")["projects"])
            return library.stage(ROOT, base, selected, submit)
    return hub.sync(ROOT, submit=submit)


def launcher(path):
    """Render a trusted workstation path as one shell word inside a Markdown code span."""
    path = Path(path)
    if (not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK)
            or not str(path).isprintable() or "`" in str(path)):
        raise ValueError("Use an absolute executable path without control characters or backticks.")
    return shlex.quote(str(path))


def managed_skill(previous, text, command):
    """Only re-pin an exact installer-generated skill, never a customized instruction."""
    if not command.startswith("env DS_TK="):
        return False
    marker = "Prefix the examples below with `"
    _, found, suffix = previous.partition(marker)
    old = suffix.partition("`")[0]
    if not found or not old or previous != text.replace(command, old, 1):
        return False
    try:
        parts = shlex.split(old)
    except ValueError:
        return False
    if len(parts) != 4 or parts[0] != "env" or parts[-1] != "--json":
        return False
    path = Path(parts[2])
    return (path.is_absolute() and path.parts[-3:] == ("ds-work", "current", "ds-preview")
            and parts[1] == "DS_TK=" + str(path.with_name("tk")))


def install_agent(ds=None, *, repin=False):
    # Local, opt-in, per-user only. Never symlink a changing checkout into an instruction path.
    if not k.published(ROOT):
        raise ValueError("No knowledge branch")
    if ds is None:
        command = launcher(ROOT / "tk") + " --json"
        scope = "use `check --type TYPE --purpose 'task'` for the relevant project type"
        create = ("Preview `new TYPE NAME --owner TEAM --purpose 'task'`. Verify the destination "
                  "and scope before adding `--create` for authorized local work.")
    else:
        reader = launcher(os.environ.get("DS_TK") or ROOT / "tk")
        command = f"env DS_TK={reader} {launcher(ds)} --json"
        scope = "check the applicable rules in the creation preview or search by project type and topic"
        create = ("For new work use `create NAME --type TYPE --dir . --purpose 'task' --dry-run` "
                  "with the appropriate template (see `templates list`). Review the destination, "
                  "rules and files. For authorized creation replace `--dry-run` with "
                  "`--knowledge-revision SHA` from `data.knowledge.knowledge_revision`. "
                  "Use `--no-install` for offline work and `--no-git` when Git initialization "
                  "isn't authorized. If the revision changes, preview again.")
    fields = {"COMMAND": command, "SCOPE": scope, "CREATE": create}
    text = re.sub(r"\{\{(\w+)\}\}", lambda m: fields[m[1]], (ROOT / "agent" / "SKILL.md").read_text())
    roots = [
        Path.home() / ".agents/skills",
        Path(os.getenv("CLAUDE_CONFIG_DIR", str(Path.home() / ".claude"))) / "skills",
    ]
    # Preflight both clients before creating either skill. Keep customized copies untouched.
    targets = []
    for base in roots:
        if not base.is_absolute():
            raise ValueError("CLAUDE_CONFIG_DIR must be an absolute path.")
        dest = base / "team-knowledge"
        skill = dest / "SKILL.md"
        if any(existing == dest for existing, _ in targets):
            continue
        if dest.is_symlink() or skill.is_symlink() or (dest.exists() and not skill.is_file()):
            raise ValueError("Different team skill already present. Nothing overwritten: " + str(dest))
        previous = skill.read_bytes().decode() if dest.exists() else None
        if previous == text:
            continue
        if previous is not None and not (repin and managed_skill(previous, text, command)):
            raise ValueError("Different team skill already present. Nothing overwritten: " + str(dest))
        targets.append((dest, previous))
    for dest, _ in targets:
        dest.parent.mkdir(parents=True, exist_ok=True)
    changes = []
    try:
        for dest, previous in targets:
            with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
                staged = Path(tmp) / "SKILL.md"
                staged.write_text(text)
                inode = staged.stat().st_ino
                skill = dest / "SKILL.md"
                if previous is None:
                    dest.mkdir()
                    try:
                        os.link(staged, skill)
                    except OSError:
                        dest.rmdir()
                        raise
                else:
                    if dest.is_symlink() or skill.is_symlink() or skill.read_bytes() != previous.encode():
                        raise ValueError("Team skill changed during setup. Retry.")
                    os.replace(staged, skill)
                changes.append((dest, inode, previous))
    except BaseException:
        for dest, inode, previous in reversed(changes):
            skill = dest / "SKILL.md"
            if not dest.is_symlink() and skill.is_file() and skill.lstat().st_ino == inode and skill.read_text() == text:
                if previous is None:
                    skill.unlink()
                    if not any(dest.iterdir()):
                        dest.rmdir()
                else:
                    skill.write_text(previous)
        raise
    return "Installed team-knowledge for Codex and Claude Code. Start a new session."


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="action", required=True)
    for name in ("init", "check", "build", "check-pages"):
        sub.add_parser(name)
    agent = sub.add_parser("install-agent", help="Install the team skill for this user.")
    agent.add_argument("--ds", type=Path, help="Pair this wiki with a trusted absolute DS launcher.")
    agent.add_argument("--repin", action="store_true", help="Update only unmodified Mac installer skills.")
    seed_cmd = sub.add_parser("seed", help="Preview an onboarding recipe, or create one local review branch.")
    seed_cmd.add_argument("recipe", type=Path, nargs="?", default=Path("seed.toml"))
    seed_cmd.add_argument(
        "--apply", metavar="PREVIEW_ID", help="Stage exactly the previewed snapshot without publishing it."
    )
    proposal = sub.add_parser("propose", help="Prepare a draft standard for a separate review.")
    proposal.add_argument("id")
    proposal.add_argument("--title", required=True)
    proposal.add_argument("--rule", required=True)
    proposal.add_argument("--type", action="append", required=True, choices=[*k.TYPES, "python", "*"])
    proposal.add_argument("--evidence", action="append", default=[])
    proposal.add_argument("--reference")
    proposal.add_argument("--submit", action="store_true")
    review = sub.add_parser("check-review", help="Check the policy changes from a trusted base commit to HEAD.")
    review.add_argument("base")
    conf = sub.add_parser("configure")
    conf.add_argument("provider", choices=["github", "gitlab"])
    conf.add_argument("repo", help="Full knowledge repository name, e.g. group/team-knowledge")
    conf.add_argument("--source", action="append", default=[])
    conf.add_argument("--exclude", action="append", default=[])
    conf.add_argument(
        "--track",
        action="append",
        default=[],
        metavar="LABEL=namespace/repository",
        help="Refresh only previously imported paths in this handbook repository.",
    )
    conf.add_argument("--namespace")
    conf.add_argument("--title", default="Team Knowledge")
    conf.add_argument("--branch")
    conf.add_argument("--site", default="")
    conf.add_argument("--discover", action="store_true")
    conf.add_argument("--personal", action="store_true", help="Authenticated GitHub personal namespace")
    imp = sub.add_parser("ingest", help="Import committed documents as reference material on a review branch.")
    imp.add_argument("repo", type=Path)
    imp.add_argument("label")
    imp.add_argument("paths", nargs="+", help="Literal relative .md/.rst/.txt files or directories")
    imp.add_argument("--branch")
    imp.add_argument("--submit", action="store_true")
    doc = sub.add_parser("doctor")
    for flag in ("online", "repair", "site"):
        doc.add_argument("--" + flag, action="store_true")
    run = sub.add_parser("maintain")
    run.add_argument("--submit", action="store_true")
    run.add_argument("--register-source", help="Only request registration of this private project from CI.")
    reg = sub.add_parser("register")
    reg.add_argument("source")
    reg.add_argument("--submit", action="store_true")
    args = cli.parse_args()
    if args.action == "init":
        print(init())
    elif args.action == "seed":
        import seed

        print(seed.run(ROOT, args.recipe, args.apply))
    elif args.action == "check-pages":
        _, _, live = destination(k.config(ROOT), pages=True)
        if live != k.git(ROOT, "rev-parse", "HEAD"):
            raise ValueError("Stale deployment; wait for the latest push.")
        print("Restricted Pages target verified.")
    elif args.action == "propose":
        print(
            hub.suggest(
                args.id, args.title, args.rule, args.type, args.evidence, args.reference, ROOT, args.submit
            )
        )
    elif args.action == "check-review":
        if not re.fullmatch("[a-f0-9]{40,64}", args.base):
            raise ValueError("Provide the full target commit ID.")
        hub.check_review(ROOT, args.base, "HEAD")
        print("Policy change verified.")
    elif args.action == "configure":
        print(configure(args))
    elif args.action == "install-agent":
        print(install_agent(args.ds, repin=args.repin))
    elif args.action == "register":
        print(onboard.register(args.source, submit=args.submit))
    elif args.action == "ingest":
        selected = library.gather(args.repo, args.label, args.paths, args.branch)
        print(library.stage(ROOT, k.published(ROOT), selected, args.submit))
    elif args.action == "doctor":
        report = doctor(repair=args.repair, online=args.online, site=args.site)
        print(json.dumps(report, indent=2))
        if report["index_issues"] or report.get("site_valid") is False:
            return 2
    elif args.action == "maintain":
        print(maintain(args.submit, register_source=args.register_source))
    else:
        ref = k.git(ROOT, "rev-parse", "HEAD") if os.getenv("CI") else k.published(ROOT)
        data = k.check(ROOT, ref)
        bad = hub.damaged(ROOT, ref, data)
        if bad:
            raise ValueError("Derived index drift. Run team.py doctor --repair and review the repair branch.")
        print("Verified " + ref)
        if args.action == "build":
            print(portal.build(ref=ref))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, KeyError, TypeError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        print(f"Team Knowledge stopped safely: {exc}", file=sys.stderr)
        sys.exit(1)
