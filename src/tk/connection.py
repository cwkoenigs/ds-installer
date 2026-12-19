"""Select a reviewed wiki for this reader only. Never configure a push destination."""
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

import knowledge as k
import providers
import terminal_ui as ui
from safety import safe_origin

KEY = "teamknowledge.reader"
CHECKOUT = "teamknowledge.checkout"


def settings(root=None):
    # --local is shared by linked worktrees, which may serve different audiences.
    directory = Path(k.git(root or k.ROOT, "rev-parse", "--absolute-git-dir"))
    path = directory / "team-knowledge-reader.conf"
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("Invalid workstation reader settings file.")
    return str(path)


def save(record, root=None):
    k.git(root or k.ROOT, "config", "--file", settings(root), KEY, json.dumps(record))


def selected(root=None):
    result = subprocess.run(["git", "config", "--file", settings(root), "--get", CHECKOUT],
                            capture_output=True, text=True, check=False)
    if result.returncode == 1:
        return None
    path = Path(result.stdout.rstrip("\n"))
    if result.returncode or not path.is_absolute():
        raise ValueError("Invalid wiki folder. Use tk disconnect.")
    return path


def route(action):
    """Load the installed reader against the selected folder, without executing that clone's code."""
    if action in ("adopt", "connect", "disconnect", "install") or os.environ.get("TK_SELECTED_FROM"):
        return
    folder = selected()
    if not folder or folder == k.ROOT:
        return
    if (not (folder / ".git").exists() or not (folder / "knowledge.toml").is_file()
            or (folder / "knowledge.toml").is_symlink() or folder.resolve() != folder):
        raise ValueError("Selected wiki is missing or moved. Run tk disconnect, then tk connect PATH.")
    env = dict(os.environ, TK_READER_WORKSPACE=str(folder), TK_SELECTED_FROM=str(k.ROOT))
    os.execve(sys.executable, [sys.executable, "-EsB", str(k.CODE / "cli.py"), *sys.argv[1:]], env)


def saved(root=None):
    result = subprocess.run(
        ["git", "-C", str(root or k.ROOT), "config", "--file", settings(root), "--get", KEY],
        check=False, capture_output=True, text=True,
    )
    if result.returncode == 1:
        return None
    if result.returncode:
        raise ValueError("Cannot read the workstation wiki selection. Check the local wiki checkout.")
    record = json.loads(result.stdout)
    if (not isinstance(record, dict) or not isinstance(record.get("url"), str)
            or "branch" not in record or (record["branch"] is not None and not isinstance(record["branch"], str))):
        raise ValueError("Invalid saved wiki selection. Use tk disconnect to clear it.")
    record["url"] = normalize(record["url"])
    if "prepared" in record:
        import re
        if not isinstance(record["prepared"], str) or not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", record["prepared"]):
            raise ValueError("Invalid prepared revision. Check the local wiki.")
    return record


def normalize(value):
    message = "Paste the wiki's HTTPS clone URL without credentials, query parameters or fragments."
    try:
        if not value.isascii() or not value.isprintable() or "?" in value or "#" in value:
            raise ValueError
        parsed = urlsplit(safe_origin(value, path=True))
        if parsed.port == 0 or parsed.netloc.endswith(":"):
            raise ValueError
        repo = providers.namespace(parsed.path.removeprefix("/").removesuffix(".git"))
        if "/" not in repo or (parsed.hostname == "github.com" and repo.count("/") != 1):
            raise ValueError
    except ValueError:
        raise ValueError(message) from None
    return f"https://{parsed.netloc.lower()}/{repo}.git"


def target(url, branch):
    parts = urlsplit(url)
    host = "https://" + parts.netloc
    repo = parts.path[1:].removesuffix(".git")
    provider = "github" if host == providers.GITHUB else "gitlab"
    if provider == "gitlab":
        if os.environ.get("GITLAB_URL", host).rstrip("/") != host:
            raise ValueError("GITLAB_URL selects another host. Check it before connecting. No credentials sent.")
        # Trust only the origin entered on this machine, never a host from fetched content.
        os.environ["GITLAB_URL"] = providers.GITLAB = host
    result = {
        "knowledge": {"branch": branch, "repository": repo, "url": "",
                      "gitlab_url": host if provider == "gitlab" else ""},
        "collection": {"provider": provider, "namespace": repo.rsplit("/", 1)[0]},
    }
    k.validate_config(result)
    return result


def activate():
    """Called only by readers, not the installer, private drafts or a maintenance job."""
    record = saved()
    if not record:
        if os.environ.get("TK_SELECTED_FROM") or os.environ.get("TK_READER_WORKSPACE"):
            import tomllib

            import adopt

            raw = tomllib.loads((k.ROOT / "knowledge.toml").read_text())
            if raw["collection"]["provider"] == "local":
                return None
            url = adopt.origin(k.ROOT)
            if url:
                target(url, "main")
            local = k.config()
            if os.environ.get("TK_SELECTED_FROM"):
                if not url or url != k.repository_url(local) + ".git":
                    raise ValueError("The wiki no longer matches its origin. Run tk disconnect.")
                k.READER = target(url, local["knowledge"]["branch"])
        return None
    cfg = target(record["url"], record["branch"] or "main")
    local = k.config()
    if record.get("prepared"):
        import adopt
        if adopt.origin(k.ROOT) != record["url"] or k.repository_url(local) + ".git" != record["url"]:
            raise ValueError("The prepared wiki destination changed. Check the clone's origin.")
        k.PREPARED = record["prepared"]
    if local["collection"]["provider"] != "local":
        if (k.repository_url(local) != k.repository_url(cfg)
                or (record["branch"] and local["knowledge"]["branch"] != record["branch"])):
            raise ValueError("This checkout now selects another wiki. Review it and use tk disconnect.")
        return record
    if record["branch"]:
        k.READER = cfg
    return record


def default_branch(url):
    try:
        refs = subprocess.check_output(
            ["git", "-C", str(k.ROOT), "-c", "http.followRedirects=false", "ls-remote", "--symref", url],
            text=True, timeout=25, stderr=subprocess.PIPE, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except (subprocess.SubprocessError, OSError):
        raise ValueError("Cannot fetch the wiki. Check the HTTPS clone URL, VPN and Git read access, then retry tk connect.") from None
    if not refs.strip():
        return None
    for line in refs.splitlines():
        if line.startswith("ref: refs/heads/") and line.endswith("\tHEAD"):
            return line[len("ref: refs/heads/"):-len("\tHEAD")]
    raise ValueError("No readable default branch. Ask the wiki maintainer to check the repository's default branch.")


def adopt_folder(value, machine):
    import adopt

    here = Path.cwd()
    default = selected() or k.ROOT
    if value is None and ((here / "knowledge.toml").is_file() or
                          ((here / ".git").exists() and adopt.blank(here))):
        value = "."
    path = adopt.choose(value, default, interactive=not machine and sys.stdin.isatty())
    if not path.exists():
        if selected() or saved():
            raise ValueError("Another wiki is selected. Run tk disconnect before creating a new one.")
        path.mkdir(mode=0o700)
    return connect(str(path), machine)


def connect(url, machine, *, expected=None):
    prior = saved()
    folder = selected()
    if not url and folder:
        if not folder.is_dir():
            raise ValueError("Selected wiki moved. Run tk disconnect before choosing another folder.")
        if (saved(folder) or {}).get("prepared"):
            route("retry")
        url = str(folder)
    if not url and prior:
        url = prior["url"]
    if not url and not machine and sys.stdin.isatty():
        ui.labelled("team wiki", "Enter . for this checkout, a folder, or the wiki HTTPS URL. No uploads.")
        url = input(ui.prompt("Folder or HTTPS URL (no token)")).strip()
        if not url:
            return {"connection": "cancelled", "next": "No changes made."}
    if not url:
        raise ValueError("Use tk connect . inside your wiki or tk connect HTTPS_CLONE_URL.")
    if "://" not in url and not url.startswith("git@"):
        import adopt
        if not Path(url).expanduser().is_dir():
            raise ValueError("Wiki folder not found. Run tk connect . inside the wiki or supply its HTTPS URL.")
        root = adopt.root_for(url)
        if (folder and folder != root) or (prior and root != k.ROOT
                and (not (root / ".git").exists() or adopt.origin(root) != prior["url"])):
            raise ValueError("Another wiki is selected. Run tk disconnect first.")
        result = adopt.checkout(root)
        if root != k.ROOT:
            k.git(k.ROOT, "config", "--file", settings(), CHECKOUT, str(root))
        return result
    if folder:
        raise ValueError("A wiki folder is selected. Run tk disconnect first.")
    url = normalize(url)
    if prior and prior["url"] != url:
        raise ValueError("Another wiki is registered. Use tk disconnect first to avoid mixing audiences.")
    target(url, "main")
    if k.config()["collection"]["provider"] != "local" and not (prior and prior.get("prepared")):
        raise ValueError("This checkout already has a team configuration. Use tk status to check it.")
    branch = default_branch(url)
    if prior and prior["branch"] and branch != prior["branch"]:
        raise ValueError("The wiki default branch changed. Check with its owner before reconnecting.")
    if branch and prior and prior.get("prepared") and branch != k.config()["knowledge"]["branch"]:
        raise ValueError("Published branch does not match the prepared checkout. Check the host before reconnecting.")
    if expected and branch != expected[0]:
        raise ValueError("The host did not select the new default branch.")
    result = {"repository": url, "connection": "pending"}
    if branch:
        cfg = target(url, branch)
        ref = k.fetch_revision(k.ROOT, cfg)
        if prior and prior.get("prepared") and subprocess.run(
            ["git", "-C", str(k.ROOT), "merge-base", "--is-ancestor", prior["prepared"], ref],
            capture_output=True, check=False,
        ).returncode:
            raise ValueError("The remote has different history from your starter. Review the two checkouts before proceeding.")
        if expected and ref != expected[1]:
            raise ValueError("The published commit changed before verification.")
        try:
            k.check(k.ROOT, ref)
        except (KeyError, TypeError, ValueError, subprocess.SubprocessError):
            raise ValueError("Invalid Team Knowledge snapshot. Ask the maintainer to check the wiki.") from None
        result.update(connection="connected", provider=cfg["collection"]["provider"], branch=branch,
                      next="Run tk open to read the team wiki. No local drafts were uploaded.")
    else:
        result.update(pending_steps())
    if branch or not prior:
        save({"url": url, "branch": branch})
    return result


def pending_steps():
    return {
        "state": "URL saved. No published branch yet. Your wiki is still local.",
        "owner setup": "Run tk init to review and publish the empty wiki.",
        "teammates": "Run tk connect again after the owner publishes.",
    }


def disconnect():
    if selected():
        k.git(k.ROOT, "config", "--file", settings(), "--unset-all", CHECKOUT)
        return {"connection": "default", "wiki": str(k.ROOT), "next": "Run tk status. The clone was not changed."}
    if (saved() or {}).get("prepared"):
        return {"connection": "pending", "next": "Already local. The original clone and unpublished starter are unchanged."}
    result = subprocess.run(["git", "-C", str(k.ROOT), "config", "--file", settings(), "--unset-all", KEY],
                            capture_output=True, check=False)
    if result.returncode not in (0, 5):
        raise ValueError("Could not clear the workstation wiki selection.")
    return {"connection": "local" if k.config()["collection"]["provider"] == "local" else "configured",
            "next": "Run tk status. No wiki files or Git remotes were changed."}
