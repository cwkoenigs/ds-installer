"""Provider boundary. Read-only discovery, review creation and provisioning use separate tokens."""

import base64
import json
import os
import re
import subprocess
import time
from http.client import IncompleteRead, RemoteDisconnected
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

GITLAB = os.getenv("GITLAB_URL", "https://gitlab.com").rstrip("/")
GITHUB = "https://github.com"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def namespace(name):
    if not name or not all(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", part) for part in name.split("/")):
        raise ValueError("Choose a valid organization or namespace.")
    return name


def encoded(name):
    return quote(str(name), safe="")


class Host:
    def __init__(self, provider, role):
        if provider not in ("github", "gitlab"):
            raise ValueError("Expected github or gitlab.")
        self.github = provider == "github"
        self.home = GITHUB if self.github else GITLAB
        if not re.fullmatch(r"https://[a-zA-Z0-9.-]+(:[0-9]+)?", self.home):
            raise ValueError("Use an HTTPS GitLab host.")
        self.api = "https://api.github.com" if self.github else self.home + "/api/v4"
        self.role = role
        self.env = "KNOWLEDGE_" + role.upper() + "_TOKEN"
        self.token = os.getenv(self.env)
        if not self.token:
            raise ValueError(f"{self.env} is not configured for this service.")

    def request(self, path, payload=None):
        if self.role == "source" and payload is not None:
            raise ValueError("Source connections are read-only.")
        headers = {
            "Authorization": "Bearer " + self.token,
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        req = Request(
            self.api + path, headers=headers, data=None if payload is None else json.dumps(payload).encode()
        )
        for attempt in range(3):
            try:
                with build_opener(NoRedirect).open(req, timeout=20) as res:
                    return json.load(res)
            except HTTPError as err:
                retry = err.code in (408, 429, 500, 502, 503, 504) or (
                    err.code == 403 and err.headers.get("Retry-After")
                )
                code = f"HTTP {err.code}"
                wait = err.headers.get("Retry-After", "")
                delay = int(wait) if wait.isdigit() else 2**attempt
            except (URLError, TimeoutError, RemoteDisconnected, IncompleteRead) as err:
                retry, code, delay = True, type(err).__name__, 2**attempt
            if not retry or attempt == 2 or payload is not None or delay > 15:
                raise RuntimeError(
                    f"{code} from {urlparse(self.home).hostname}: {path.split('?')[0]}; check access or retry later."
                ) from None
            time.sleep(delay)

    def pages(self, path, **params):
        page = 1
        while True:
            batch = self.request(path + "?" + urlencode(dict(params, per_page=100, page=page)))
            if not isinstance(batch, list):
                raise TypeError("Incomplete repository listing.")
            yield from batch
            if len(batch) < 100:
                break
            page += 1

    def projects(self, scope, kind="org", allowed=None, skip=None, *, private_only=False):
        scope = namespace(scope)
        if allowed:
            # Explicit registration should work with a repository-scoped reader.
            rows = (
                self.request(
                    ("/repos/" + namespace(name)) if self.github else "/projects/" + encoded(namespace(name))
                )
                for name in sorted(allowed)
            )
        elif self.github:
            if "/" in scope:
                raise ValueError("GitHub expects one organization or account name.")
            if kind == "user":
                if self.request("/user")["login"].lower() != scope.lower():
                    raise ValueError("Use the authenticated GitHub account for personal discovery.")
                rows = self.pages("/user/repos", affiliation="owner")
            else:
                rows = self.pages("/orgs/" + scope + "/repos", type="all")
        else:
            rows = self.pages(
                "/groups/" + encoded(scope) + "/projects", include_subgroups="true", with_shared="false"
            )
        for r in rows:
            name = namespace(r["full_name" if self.github else "path_with_namespace"])
            if (
                not name.lower().startswith(scope.lower() + "/")
                or (allowed and name not in allowed)
                or (skip and name in skip)
                or r.get("archived")
                or r.get("fork")
                or r.get("forked_from_project")
            ):
                continue
            if private_only and not (r.get("private") is True if self.github else r.get("visibility") == "private"):
                raise ValueError("Registration requires a private source visible to the collector.")
            branch = r.get("default_branch")
            if not branch or r.get("empty_repo"):
                continue
            if self.github and r.get("size") == 0 and not self.request(f"/repos/{name}/branches?per_page=1"):
                continue
            endpoint = f"/repos/{name}" if self.github else f"/projects/{r['id']}"
            if self.github:
                sha = self.request(endpoint + "/branches/" + encoded(branch))["commit"]["sha"]
            else:
                sha = self.request(endpoint + "/repository/branches/" + encoded(branch))["commit"]["id"]
            yield name, branch, sha, endpoint

    def tree(self, endpoint, sha):
        if self.github:
            obj = self.request(f"{endpoint}/git/trees/{sha}?recursive=1")
            if obj.get("truncated"):
                raise ValueError("GitHub returned a partial tree. No deletions will be inferred.")
            rows = obj["tree"]
        else:
            rows = self.pages(endpoint + "/repository/tree", ref=sha, recursive="true")
        return {
            r["path"]: r["sha" if self.github else "id"]
            for r in rows
            if r["type"] == "blob" and r["mode"] in ["100644", "100755"]
        }

    def blob(self, endpoint, oid, limit=524288):
        obj = self.request(endpoint + ("/git/blobs/" if self.github else "/repository/blobs/") + oid)
        if obj["encoding"] != "base64":
            raise ValueError("Unexpected blob encoding")
        if obj.get("size", 0) > limit or len(obj["content"]) > limit * 2 + 128:
            raise ValueError("Oversized document from host: " + oid)
        data = base64.b64decode("".join(obj["content"].split()), validate=True)
        if len(data) > limit or len(data) != obj.get("size", len(data)):
            raise ValueError("Incorrect or oversized blob: " + oid)
        import hashlib

        raw = b"blob " + str(len(data)).encode() + b"\0" + data
        if hashlib.new("sha256" if len(oid) == 64 else "sha1", raw).hexdigest() != oid:
            raise ValueError("Source blob did not match its Git object ID: " + oid)
        return data.decode("utf-8")

    def _git(self, repo, *args):
        if self.role not in ("review", "create"):
            raise ValueError("No write access.")
        env = {k: v for k, v in os.environ.items() if not k.startswith("KNOWLEDGE_") or k == self.env}
        env.update(
            GIT_TERMINAL_PROMPT="0",
            LC_ALL="C",
            GIT_ASKPASS=str(Path(__file__).resolve().parent / "tools/askpass"),
            KNOWLEDGE_GIT_USER="x-access-token" if self.github else "oauth2",
            KNOWLEDGE_GIT_ROLE=self.env,
        )
        return subprocess.check_output(
            [
                "git",
                "-C",
                str(repo),
                "-c",
                "credential.helper=",
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "http.followRedirects=false",
                *args,
            ],
            env=env,
            timeout=90,
            text=True,
            stderr=subprocess.PIPE,
        ).strip()

    def push(self, repo, remote, branch, ref="HEAD"):
        url = self.home + "/" + namespace(remote) + ".git"
        self._git(repo, "push", url, ref + ":refs/heads/" + branch)

    def review(self, remote, head, base, title, body):
        namespace(remote)
        if self.github:
            return self.request(
                "/repos/" + remote + "/pulls", {"title": title, "head": head, "base": base, "body": body}
            )["html_url"]
        return self.request(
            "/projects/" + encoded(remote) + "/merge_requests",
            {
                "title": title,
                "source_branch": head,
                "target_branch": base,
                "description": body,
                "remove_source_branch": True,
            },
        )["web_url"]

    def provision(self, owner, name, visibility, description, kind="org"):
        namespace(owner)
        if visibility != "private":
            raise ValueError("Invalid visibility.")
        if self.github:
            endpoint = "/orgs/" + owner + "/repos"
            if kind == "user":
                if self.request("/user")["login"].lower() != owner.lower():
                    raise ValueError("GitHub account mismatch.")
                endpoint = "/user/repos"
            created = self.request(
                endpoint,
                {
                    "name": name,
                    "private": visibility == "private",
                    "description": description,
                    "auto_init": False,
                },
            )
            if created.get("private") is not True:
                raise ValueError("Provider did not confirm a private project. Nothing pushed.")
            return created["full_name"]
        group = self.request("/namespaces/" + encoded(owner))
        if group["full_path"] != owner:
            raise ValueError("GitLab namespace mismatch.")
        created = self.request(
            "/projects",
            {
                "name": name,
                "path": name,
                "namespace_id": group["id"],
                "description": description,
                "visibility": visibility,
                "initialize_with_readme": False,
            },
        )
        if created.get("visibility") != "private":
            raise ValueError("Provider did not confirm a private project. Nothing pushed.")
        return created["path_with_namespace"]

    def open_review(self, remote, base):
        namespace(remote)
        if self.github:
            rows = self.pages("/repos/" + remote + "/pulls", state="open", base=base)
        else:
            rows = self.pages(
                "/projects/" + encoded(remote) + "/merge_requests", state="opened", target_branch=base
            )
        for row in rows:
            if self.github:
                if (row["head"].get("repo") or {}).get("full_name") != remote:
                    continue
            elif row.get("source_project_id") != row.get("target_project_id"):
                continue
            branch = row["head"]["ref"] if self.github else row["source_branch"]
            if branch.startswith(("curate/", "repair/", "import/")):
                return row["html_url" if self.github else "web_url"]
        return None

    def pending(self, remote, head, base):
        namespace(remote)
        if self.github:
            endpoint = (
                "/repos/"
                + remote
                + "/pulls?"
                + urlencode({"state": "all", "head": remote.split("/")[0] + ":" + head, "base": base})
            )
        else:
            endpoint = (
                "/projects/"
                + encoded(remote)
                + "/merge_requests?"
                + urlencode({"state": "all", "source_branch": head, "target_branch": base})
            )
        found = self.request(endpoint)
        if found:
            row = found[0]
            if row.get("state") in ("closed", "merged"):
                raise ValueError(
                    "This exact review was already closed. Inspect it instead of reopening automatically."
                )
            return row["html_url" if self.github else "web_url"]
        return None

    def submit(self, root, remote, head, base, title, *, message=None):
        # A previous job may have pushed successfully and lost its review API response.
        # Reuse only identical snapshots against the same parent, never force-push.
        from knowledge import git

        url = self.home + "/" + namespace(remote) + ".git"
        ref = "refs/heads/" + head
        matches = self._git(root, "ls-remote", "--refs", url, ref).split()
        if matches:
            sha = matches[0]
            if not re.fullmatch("[a-f0-9]{40,64}", sha) or matches[1:] != [ref]:
                raise ValueError("Unexpected remote reference.")
            self._git(root, "fetch", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head", url, ref)
            for suffix in ("^{tree}", "^"):
                if git(root, "rev-parse", sha + suffix) != git(root, "rev-parse", ref + suffix):
                    raise ValueError("Review branch already has different contents. Inspect before retrying.")
        else:
            self.push(root, remote, head, ref)
        return self.review(
            remote,
            head,
            base,
            title,
            message
            or "Review sources, audience, scope and affected pages. Only a protected default-branch merge publishes this change.",
        )


def destination(cfg, *, pages=False):
    provider = cfg["collection"]["provider"]
    if provider == "local":
        raise ValueError("Configure the host before publishing.")
    remote = cfg["knowledge"]["repository"]
    host = Host(provider, "review")
    endpoint = "/repos/" + remote if host.github else "/projects/" + quote(remote, safe="")
    status = host.request(endpoint)
    name = status.get("full_name" if host.github else "path_with_namespace")
    if name != remote or not (status.get("private") if host.github else status.get("visibility") == "private"):
        raise ValueError("Refusing a public or mismatched knowledge repository.")
    branch = cfg["knowledge"]["branch"]
    if status.get("default_branch") != branch:
        raise ValueError("Default branch mismatch.")
    row = host.request(
        endpoint + ("/branches/" if host.github else "/repository/branches/") + quote(branch, safe="")
    )
    if not row.get("protected"):
        raise ValueError("Protect the knowledge default branch before enabling publication.")
    if pages and (
        provider != "gitlab"
        or os.getenv("CI_PROJECT_PATH") != name
        or status.get("pages_access_level") != "private"
    ):
        raise ValueError("GitLab Pages must be restricted to project members. No deployment.")
    return host, remote, row["commit"]["sha" if host.github else "id"]
