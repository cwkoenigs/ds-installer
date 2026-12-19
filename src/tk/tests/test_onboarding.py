"""Exercise both providers over disposable Git remotes. No live writes or accounts."""

import base64
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_operations import clone_layout, commit

import creator
import guide
import hub
import knowledge as k
import onboard
import providers


class Onboarding(unittest.TestCase):
    @patch.dict(
        os.environ,
        GIT_ALLOW_PROTOCOL="file",
        GIT_CONFIG_NOSYSTEM="1",
        KNOWLEDGE_REVIEW_TOKEN="test",
        KNOWLEDGE_SOURCE_TOKEN="test",
        KNOWLEDGE_CREATE_TOKEN="test",
    )
    def test_new_team_project_to_independent_reader(self):
        for provider in ("github", "gitlab"):
            with (
                self.subTest(provider=provider),
                tempfile.TemporaryDirectory() as td,
                patch.dict(
                    os.environ,
                    GIT_CONFIG_GLOBAL=str(Path(td) / "gitconfig"),
                    KNOWLEDGE_CREATE_PROVIDER=provider,
                ),
            ):
                self.exercise(provider, Path(td).resolve())

    def exercise(self, provider, base):
        gh = provider == "github"
        home = providers.GITHUB if gh else providers.GITLAB
        scope = "acme" if gh else "acme/data"
        wiki = scope + "/knowledge"
        project = scope + "/batch-report"
        root = clone_layout(base / "wiki")
        shutil.copytree(k.ROOT / "templates", root / "templates")
        (root / "knowledge.toml").write_text(
            f'[knowledge]\nbranch="main"\nrepository="{wiki}"\nurl=""\n[collection]\nnamespace="{scope}"\nprovider="{provider}"\nrepositories = []\n[creation]\ndirectory="../projects"\ngithub_owner="{scope}"\ngitlab_namespace="{scope}"\n'
        )
        commit(root, "Set up host")
        server = base / "host"
        knowledge = server / (wiki + ".git")
        repo = server / (project + ".git")
        knowledge.parent.mkdir(parents=True)
        k.git(base, "config", "--global", "url." + server.as_uri() + "/.insteadOf", home + "/")
        k.git(base, "clone", "-q", "--no-local", "--bare", str(root), str(knowledge))
        reader = base / "reader"
        k.git(base, "clone", "-q", "--no-local", str(knowledge), str(reader))
        creates = []
        attempts = []
        approvals = []

        def api(host, path, payload=None):
            if host.role == "create":
                if payload is None:
                    return {"full_path": scope, "id": 37}
                self.assertFalse(creates)
                self.assertTrue(payload["private"] if gh else payload["visibility"] == "private")
                creates.append(payload)
                k.git(base, "init", "--bare", "-q", "-b", "main", str(repo))
                return {
                    "full_name": project,
                    "path_with_namespace": project,
                    "private": True,
                    "visibility": "private",
                }
            if host.role == "review":
                if payload is not None:
                    attempts.append(payload)
                    if len(attempts) == 1:
                        raise TimeoutError("Connection lost opening the registration review")
                    approvals.append(
                        {"html_url": "https://example.invalid/pr", "web_url": "https://example.invalid/mr"}
                    )
                    return approvals[-1]
                if "/pulls?" in path or "/merge_requests?" in path:
                    return approvals
                if "/branches/" in path:
                    rev = k.git(knowledge, "rev-parse", "main")
                    return {"protected": True, "commit": {"id": rev, "sha": rev}}
                return {
                    "private": True,
                    "visibility": "private",
                    "full_name": wiki,
                    "path_with_namespace": wiki,
                    "default_branch": "main",
                }
            self.assertEqual(host.role, "source")
            self.assertIsNone(payload)
            if "/branches/" in path:
                rev = k.git(repo, "rev-parse", "main")
                return {"commit": {"id": rev, "sha": rev}}
            if "/tree" in path:
                entries = []
                for row in k.git(repo, "ls-tree", "-r", "main").splitlines():
                    meta, name = row.split("\t")
                    mode, kind, oid = meta.split()
                    entries.append({"path": name, "mode": mode, "type": kind, "id": oid, "sha": oid})
                return {"tree": entries} if gh else entries
            if "/blobs/" in path:
                blob = subprocess.check_output(
                    ["git", "-C", str(repo), "cat-file", "blob", path.split("/")[-1]]
                )
                return {"encoding": "base64", "content": base64.b64encode(blob).decode()}
            return {"id": 55, "default_branch": "main", "full_name": project, "path_with_namespace": project}

        with (
            patch.object(providers.Host, "request", api),
            patch.object(creator, "ROOT", root),
            patch.object(creator, "config", lambda: k.config(root)),
        ):
            req = {
                "type": "analysis",
                "name": "batch-report",
                "owner": "QA",
                "purpose": "Check deliveries",
                "team": True,
                "provider": provider,
            }
            plan = creator.plan(req)
            self.assertFalse(creates)
            result = creator.create_project(dict(req, confirm=project, digest=plan["digest"]))
            self.assertIn("Resume registration only", result["warning"])
            self.assertEqual(k.git(repo, "rev-parse", "main"), result["commit"])
            source = Path(result["folder"])
            self.assertEqual(onboard.status(source, root=reader)["state"], "Not registered")
            branch = k.git(knowledge, "for-each-ref", "--format=%(refname:short)", "refs/heads/register")
            pushed = k.git(knowledge, "rev-parse", branch)
            self.assertEqual(k.git(knowledge, "diff", "--name-only", "main..." + branch), "knowledge.toml")
            resumed = creator.resume_registration("batch-report")
            self.assertIn("https://", resumed["registration"])
            self.assertNotIn("warning", creator.inspect_project("batch-report")["result"])
            self.assertIn("https://", onboard.register(project, submit=True, root=root))
            self.assertEqual(len(creates), 1)
            self.assertEqual(len(approvals), 1)
            self.assertEqual(k.git(knowledge, "rev-parse", branch), pushed)
            k.git(root, "fetch", "-q", str(knowledge), branch)
            k.git(root, "merge", "--ff-only", "FETCH_HEAD")
            k.git(root, "push", "-q", str(knowledge), "main")
            self.assertIn("Already in collection", onboard.register(project, submit=True, root=root))
            self.assertEqual(onboard.status(source, root=reader)["state"], "Awaiting collection")
            k.dump(
                source / "docs/notes/roster.md",
                "# Missing sites\n\nUse a separate roster to detect a silent warehouse.\n",
            )
            commit(source, "Document a finding beside the work")
            k.git(source, "push", "-q", "origin", "main")
            before = k.git(repo, "rev-parse", "main")
            proposal = hub.sync(root)
            self.assertEqual(len(k.check(root, proposal)["topics"]), 1)
            query = {"scaffold": "analysis", "purpose": "missing sites"}
            self.assertFalse(guide.review(query, reader)["topics"])
            k.git(root, "merge", "--ff-only", proposal)
            k.git(root, "push", "-q", str(knowledge), "main")
            current = guide.review(query, reader)
            self.assertIn("separate roster", current["topics"][0]["summary"])
            self.assertFalse(current["accepted"])
            self.assertEqual(onboard.status(source, root=reader)["state"], "Published")
            k.git(source, "remote", "set-url", "origin", f"git@{home.split('//')[1]}:{project}.git")
            self.assertEqual(onboard.status(source, root=reader)["revision"], before)
            for url in (f"https://elsewhere.invalid/{project}.git", f"{home}/other/{project}.git",
                        f"https://user:secret@{home.split('//')[1]}/{project}.git"):
                k.git(source, "remote", "set-url", "origin", url)
                state = onboard.status(source, root=reader)
                self.assertNotIn("secret", str(state))
                self.assertNotIn("revision", state)
            k.git(source, "remote", "set-url", "origin", f"{home}/{project}.git")
            with (
                patch.object(creator, "ROOT", reader),
                patch.object(creator, "config", lambda: k.config(reader)),
            ):
                future = creator.plan(dict(req, team=False, name="second-report", purpose="Missing sites"))
                self.assertIn("Missing sites", future["files"]["docs/wiki.md"])
                self.assertFalse(future["meta"]["standards"])
            self.assertIn("No document changes", hub.sync(root))
            self.assertEqual(k.git(repo, "rev-parse", "main"), before)
