"""Owner-only first publication. No worktree files or previous commits are uploaded."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

import connection
import knowledge as k
import team
import terminal_ui as ui


def starter(cfg, *, local_branch=None, kit=None):
    """Build from the clean installed release, not from the wiki the reader has edited."""
    kit = kit or k.CODE
    seal = kit.parent / "SHA256SUMS"
    if (not local_branch and k.CODE == k.ROOT) or not seal.is_file() or seal.is_symlink():
        raise ValueError("Use tk init from the Mac installer, not a project or wiki checkout.")
    pins = [
        line.split("  ")[0]
        for line in seal.read_text().splitlines()
        if line.endswith("  team-knowledge/PACKAGE.json")
    ]
    if len(pins) != 1 or len(pins[0]) != 64:
        raise ValueError("Missing starter checksum. Rerun the installer.")
    files = team.package_files(kit, checksum=pins[0])
    if json.loads(files["state/manifest.json"]) != {"projects": {}, "topics": {}} or any(
        name.startswith(("work-documents/", "work-draft/", "library/", "recipes/", ".sources/"))
        or (name.startswith("standards/") and name != "standards/README.md")
        or (
            name.startswith("wiki/")
            and name not in ("wiki/index.md", "wiki/log.md", "wiki/project-sources.md")
        )
        or name == "seed.toml"
        for name in files
    ):
        raise ValueError("First publication requires a clean starter without team content.")
    if cfg is None:
        content = files["knowledge.toml"].decode().replace('branch = "main"', 'branch = ' + json.dumps(local_branch), 1)
        k.validate_config(tomllib.loads(content))
        files["knowledge.toml"] = content.encode()
        return files
    wiki, opts = cfg["knowledge"], cfg["collection"]
    args = argparse.Namespace(
        provider=opts["provider"],
        title="Team Knowledge",
        site="",
        personal=False,
        source=[],
        exclude=[],
        discover=False,
    )
    content = team.hosted_settings(args, wiki["repository"], opts["namespace"], wiki["branch"], {})
    k.validate_config(tomllib.loads(content))
    files["knowledge.toml"] = content.encode()
    return files


def first_commit(folder, files, branch):
    team.initial_commit(folder, files, branch)
    # Reject extra files and Git filters that change the selected bytes.
    tree = k.git(folder, "ls-tree", "-r", "HEAD").splitlines()
    if len(tree) != len(files):
        raise ValueError("Unexpected starter files. Nothing pushed.")
    for line in tree:
        meta, path = line.split("\t", 1)
        mode, kind, oid = meta.split()
        body = files[path]
        expected = hashlib.new("sha256" if len(oid) == 64 else "sha1", f"blob {len(body)}\0".encode() + body)
        if kind != "blob" or mode not in ("100644", "100755") or oid != expected.hexdigest():
            raise ValueError("Git changed a starter file. Nothing pushed.")
    return k.git(folder, "rev-parse", "HEAD")


def check_destination(repo, url):
    """Check the exact push route and reject visibly public repos. Failure to read is not proof of privacy."""
    k.git(repo, "remote", "add", "first", url)
    if (
        k.git(repo, "remote", "get-url", "--push", "--all", "first") != url
        or k.git(k.ROOT, "ls-remote", "--get-url", url) != url
    ):
        raise ValueError("Git rewrote the destination. Check your Git configuration. Nothing pushed.")
    # No credential helpers, account config, .netrc or interactive login on this probe.
    anonymous = {
        "HOME": str(repo),
        "PATH": os.environ["PATH"],
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ALLOW_PROTOCOL": "https",
    }
    public = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "credential.helper=",
            "-c",
            "http.followRedirects=false",
            "ls-remote",
            url,
        ],
        env=anonymous,
        capture_output=True,
        check=False,
        timeout=25,
    )
    if public.returncode == 0:
        raise ValueError(
            "This repository is readable without signing in. Set it to Private before running tk init."
        )


def previous_starter(cfg, branch, tree):
    """An update between adoption and first publication must not require replacing the clone."""
    releases = k.CODE.parent.parent.parent
    receipt = releases.parent / ".previous.json"
    if releases.name != "releases" or releases.parent.name != "ds-work" or not receipt.is_file() or receipt.is_symlink():
        return None
    record = json.loads(receipt.read_bytes())
    previous = releases / record["name"]
    if previous.parent != releases or previous.is_symlink() or previous.resolve() != previous:
        return None
    kit = previous / "Team-Knowledge-Mac/team-knowledge"
    if kit.resolve() != kit or (previous / ".installed").read_text().strip() != record["digest"]:
        return None
    # Never run the old code or use the clone's files to construct a release.
    files = starter(cfg, kit=kit)
    with tempfile.TemporaryDirectory() as tmp:
        first_commit(Path(tmp), files, branch)
        if k.git(tmp, "rev-parse", "HEAD^{tree}") == tree:
            return files
    return None


def initialize(branch, machine):
    record = connection.saved()
    if not record:
        raise ValueError("First run tk connect with the empty private wiki's HTTPS clone URL.")
    prepared = record.get("prepared")
    if prepared:
        import adopt
        connection.target(record["url"], "main")
        if adopt.origin(k.ROOT) != record["url"]:
            raise ValueError("The clone's origin changed. No files pushed.")
        branch = branch or k.config()["knowledge"]["branch"]
    branch = branch or "main"
    if record["branch"] or (not prepared and k.config()["collection"]["provider"] != "local"):
        raise ValueError("A team wiki is already configured. Run tk status.")
    url = record["url"]
    cfg = connection.target(url, branch)
    if connection.default_branch(url):
        raise ValueError("Repository is not empty. Run tk connect to verify it instead.")
    files = starter(cfg)
    preview = {
        "repository": url,
        "branch": branch,
        "includes": f"Empty wiki and CI templates ({len(files)} files). No sources selected.",
        "excluded": "Your work documents, drafts, projects and Git history.",
        "published": False,
    }
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        oid = first_commit(repo, files, branch)
        if prepared:
            if k.published(k.ROOT) != prepared or k.git(k.ROOT, "rev-list", "--count", prepared) != "1":
                raise ValueError("Prepared starter changed. Nothing pushed.")
            tree = k.git(k.ROOT, "rev-parse", prepared + "^{tree}")
            if tree != k.git(repo, "rev-parse", "HEAD^{tree}"):
                prior = previous_starter(cfg, branch, tree)
                if not prior:
                    raise ValueError("Prepared starter does not match the current or previous installer. Nothing pushed.")
                preview["includes"] = f"Verified empty wiki from the previous installer ({len(prior)} files). No sources selected."
            subprocess.run(["git", "-C", str(repo), "fetch", "-q", "--no-tags", "--no-recurse-submodules",
                            str(k.ROOT), prepared], check=True, capture_output=True,
                           env={**os.environ, "GIT_ALLOW_PROTOCOL": "file"})
            oid = prepared
        check_destination(repo, url)
        if machine or not (sys.stdin.isatty() and sys.stdout.isatty()):
            return {**preview, "next": "Owner: run tk init in Terminal to review and confirm."}
        for label, value in preview.items():
            if label != "published":
                ui.labelled(label, value)
        ui.labelled("check", "Verify the repository is Private on the host. Git cannot verify visibility.")
        if input(ui.prompt("Type PUBLISH to create the private wiki. Enter cancels:")).strip() != "PUBLISH":
            return {"published": False, "cancelled": "Nothing pushed.", "next": "Run tk init when ready."}
        if (
            record != connection.saved()
            or connection.default_branch(url)
            or k.git(repo, "remote", "get-url", "--push", "--all", "first") != url
        ):
            raise ValueError("The destination changed. Nothing pushed. Run tk connect.")
        try:
            # This is one parentless commit in a fresh repository. An existing, different
            # commit can never fast-forward to it. Do not force, push tags or retry a write.
            subprocess.run(
                [
                    "git",
                    "-C",
                    str(repo),
                    "-c",
                    "http.followRedirects=false",
                    "push",
                    "--no-follow-tags",
                    url,
                    f"{oid}:refs/heads/{branch}",
                ],
                env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
                check=True,
                capture_output=True,
                timeout=90,
            )
            result = connection.connect(url, True, expected=(branch, oid))
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
            raise ValueError(
                "Could not confirm first publication. It may have succeeded. Run tk connect before retrying. "
                "Check write access and the host's default branch."
            ) from exc
    return {
        **result,
        "published": True,
        "next": "Run tk open. Review branch protection before adding team sources.",
    }
