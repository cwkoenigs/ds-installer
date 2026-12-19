"""A developer needs no write token. A protected wiki runner opens one scoped review."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from test_operations import clone_layout, commit

import knowledge as k
import onboard
import providers
import team


class Registration(unittest.TestCase):
    def test_handoff_to_protected_runner(self):
        for provider in ("github", "gitlab"):
            with self.subTest(provider=provider), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp).resolve()
                with patch.dict(os.environ, GIT_CONFIG_GLOBAL=str(base / "gitconfig"),
                                GIT_CONFIG_NOSYSTEM="1", GIT_ALLOW_PROTOCOL="file"):
                    self.exercise(base, provider)

    def exercise(self, base, provider):
        gh = provider == "github"
        home = providers.GITHUB if gh else "https://gitlab.example.com"
        scope = "example" if gh else "example/data"
        name, target = scope + "/weekly", scope + "/wiki"
        root = clone_layout(base / "wiki")
        source = base / "renamed-clone"
        source.mkdir()
        k.git(source, "init", "-qb", "main")
        k.git(source, "remote", "add", "origin", f"git@{urlsplit(home).netloc}:{name}.git")
        k.dump(source / "README.md", "No wiki files or receipt.")
        commit(source, "Existing source")
        original = k.git(source, "rev-parse", "HEAD")
        k.dump(root / "knowledge.toml",
               f'[knowledge]\ntitle="QA"\nrepository="{target}"\nbranch="main"\nurl=""\n'
               f'[collection]\nprovider="{provider}"\nnamespace="{scope}"\nrepositories = []\n')
        workflow = ".github/workflows/knowledge.yml" if gh else ".gitlab-ci.yml"
        k.dump(root / workflow, (k.ROOT / workflow).read_text())
        commit(root, "Configure the protected branch")
        base_ref = k.published(root)
        remote = base / "remote.git"
        k.git(base, "clone", "-q", "--bare", "--no-local", str(root), str(remote))
        k.git(base, "config", "--global", "url." + remote.as_uri() + ".insteadOf", home + "/" + target + ".git")
        reviews = []
        private, readable, protected = True, True, True

        def api(host, path, payload=None):
            if host.role == "source":
                self.assertIsNone(payload)
                if not readable:
                    raise RuntimeError("source reader denied")
                if "/branches/" in path:
                    return {"commit": {"sha": original, "id": original}}
                if "/tree" in path:
                    return {"tree": [], "truncated": False} if gh else []
                return {"id": 7, "full_name": name, "path_with_namespace": name, "private": private,
                        "visibility": "private" if private else "public", "default_branch": "main"}
            self.assertEqual(host.role, "review")
            if payload is not None:
                self.assertIn(name, payload["title"])
                reviews.append({"html_url": "PR1", "web_url": "MR1"})
                return reviews[-1]
            if "/pulls?" in path or "/merge_requests?" in path:
                return reviews
            if "/branches/" in path:
                return {"protected": protected, "commit": {"sha": base_ref, "id": base_ref}}
            return {"full_name": target, "path_with_namespace": target, "default_branch": "main",
                    "private": True, "visibility": "private"}

        with patch.object(providers, "GITLAB", home), patch.object(providers.Host, "request", api):
            with patch.dict(os.environ, KNOWLEDGE_REVIEW_TOKEN="", KNOWLEDGE_SOURCE_TOKEN=""):
                status = onboard.status(source, root=root)
                self.assertEqual(status["state"], "Not registered")
                link = status["registration"]
                self.assertEqual(link["source"], name)
                self.assertEqual(link["wiki"], target)
                url = urlsplit(link["url"])
                self.assertEqual(url.netloc, urlsplit(home).netloc)
                if gh:
                    self.assertEqual(url.path, f"/{target}/actions/workflows/knowledge.yml")
                else:
                    self.assertEqual(parse_qs(url.query), {"ref": ["main"], "var[KNOWLEDGE_REGISTER_SOURCE]": [name]})
                self.assertFalse(reviews)
            with (
                patch.dict(os.environ, KNOWLEDGE_HOST=provider, KNOWLEDGE_REPO=target,
                           KNOWLEDGE_REVIEW_TOKEN="test", KNOWLEDGE_SOURCE_TOKEN="test"),
                patch.object(team, "ROOT", root),
                patch.object(onboard, "verified_revision", side_effect=AssertionError("No workstation Git credentials in CI")),
            ):
                def submit():
                    return team.maintain(True, register_source=name)

                with self.assertRaises(ValueError):
                    team.maintain(False, register_source=name)
                for other in ("other/scope", target, "--help", name + ";echo", " "):
                    with self.assertRaises(ValueError):
                        team.maintain(True, register_source=other)
                protected = False
                with self.assertRaises(ValueError):
                    submit()
                protected, readable = True, False
                with self.assertRaises(RuntimeError):
                    submit()
                readable, private = True, False
                with self.assertRaises(ValueError):
                    submit()
                self.assertFalse(reviews)
                self.assertFalse(k.git(remote, "branch", "--list", "register/*"))
                private = True
                self.assertEqual(submit(), "PR1" if gh else "MR1")
                self.assertEqual(submit(), "PR1" if gh else "MR1")
                self.assertEqual(len(reviews), 1)
                branch = k.git(remote, "for-each-ref", "--format=%(refname:short)", "refs/heads/register")
                self.assertTrue(branch.startswith("register/"))
                self.assertEqual(k.git(remote, "diff", "--name-only", "main..." + branch), "knowledge.toml")
                self.assertEqual(k.git(remote, "rev-parse", "main"), base_ref)
                self.assertEqual(k.git(source, "rev-parse", "HEAD"), original)
                self.assertFalse(k.git(source, "status", "--porcelain"))
            self.assertEqual(onboard.status(source, root=root)["state"], "Not registered")
            k.git(root, "fetch", "-q", str(remote), branch)
            k.git(root, "merge", "--ff-only", "FETCH_HEAD")
            k.git(root, "push", "-q", str(remote), "main")
            self.assertEqual(onboard.status(source, root=root)["state"], "Awaiting collection")
