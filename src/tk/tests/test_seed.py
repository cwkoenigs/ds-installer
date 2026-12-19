"""Seed real temporary Git stores, never personal checkouts or a live Git service."""

import base64
import hashlib
import os
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

from test_operations import clone_layout, commit

import guide
import hub
import knowledge as k
import library
import providers
import seed


class Seed(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.wiki = clone_layout(self.base / "wiki")
        self.recipe = self.base / "seed.toml"
        self.project = self.base / "sources/forecast"
        self.book = self.base / "handbook"
        for repo in (self.project, self.book):
            repo.mkdir(parents=True)
            k.git(repo, "init", "-qb", "main")
        k.dump(self.book / "guides/retries.md", "---\nstatus: accepted\n---\n# Retries\n\nUse a stable key.")
        k.dump(self.book / "guides/private/draft.md", "Never share this")
        k.dump(self.book / "guides/SKILL.md", "Never execute this")
        k.dump(self.book / "guides/README.txt", "A second reference.")
        commit(self.book, "Write handbook")
        k.dump(self.project / "docs/notes/weather.md", "# Meteorology\n\nCheck frozen stations.")
        commit(self.project, "Write project lesson")
        self.local = """version = 1
[wiki]
projects = ["forecast"]
[[references]]
label = "handbook"
checkout = "handbook"
paths = ["guides"]
"""
        self.recipe.write_text(self.local)

    def preview(self):
        return seed.run(self.wiki, self.recipe).split("--apply ")[-1]

    def test_review_first_then_noop_and_scoped_followup(self):
        root = self.wiki
        other = self.base / "sources/unselected"
        other.mkdir()
        k.git(other, "init", "-qb", "not-a-default")
        (self.project / "docs/notes/weather.md").write_text("Not committed")
        (root / "unrelated.txt").write_text("Leave alone")
        prior = k.git(root, "show-ref")
        token = self.preview()
        self.assertRegex(token, "^[a-f0-9]{16}$")
        self.assertEqual(k.git(root, "show-ref"), prior)
        self.assertFalse(library.catalog(root, "main"))
        branch = "seed/" + token
        self.assertIn(branch, seed.run(root, self.recipe, token))
        first = k.git(root, "rev-parse", branch)
        seed.run(root, self.recipe, token)
        self.assertEqual(k.git(root, "rev-parse", branch), first)
        self.assertEqual(k.git(root, "status", "--porcelain"), "?? unrelated.txt")
        self.assertEqual(k.git(root, "branch", "--show-current"), "main")
        self.assertEqual(len(library.catalog(root, branch)), 2)
        data = k.check(root, branch)
        self.assertEqual(list(data["projects"]), ["forecast"])
        self.assertEqual(next(iter(data["topics"].values()))["summary"], "Check frozen stations.")
        self.assertNotIn(str(self.base), k.git(root, "diff", "main", branch))
        self.assertFalse(k.rules(root, branch))
        self.assertFalse(guide.review({"scaffold": "analysis", "purpose": "Retries"}, root)["references"])
        k.git(root, "merge", "--ff-only", branch)
        self.assertIn("Already seeded", seed.run(root, self.recipe))
        self.assertIn("No document changes", hub.sync(root))
        result = guide.review({"scaffold": "analysis", "purpose": "Retries Meteorology"}, root)
        self.assertEqual(result["references"][0]["status"], "accepted")
        self.assertFalse(result["accepted"])
        self.assertEqual(len(result["topics"]), 1)
        k.dump(self.book / "guides/retries.md", "# Retries\n\nPrefer a batch key.")
        commit(self.book, "Update one reference")
        updated = self.preview()
        seed.run(root, self.recipe, updated)
        files = k.git(root, "diff", "--name-only", "main", "seed/" + updated).splitlines()
        self.assertEqual(len(files), 1)
        self.assertTrue(files[0].startswith("library/handbook-retries-"))

    def test_changed_source_and_failed_partial_seed_leave_no_review(self):
        token = self.preview()
        k.dump(self.book / "guides/new.md", "# A new entry")
        commit(self.book, "Change while reviewing")
        with self.assertRaisesRegex(ValueError, "Preview again"):
            seed.run(self.wiki, self.recipe, token)
        k.dump(self.project / "docs/notes/key.md", "password: " + "x" * 20)
        commit(self.project, "Suspected credential")
        with self.assertRaisesRegex(ValueError, "suspected secret"):
            seed.run(self.wiki, self.recipe, token)
        self.assertFalse(k.git(self.wiki, "branch", "--list", "seed/*"))
        self.assertFalse(library.catalog(self.wiki, "main"))

    def test_code_only_repository_is_indexed_without_inventing_a_finding(self):
        code = self.base / "sources/empty"
        code.mkdir()
        k.git(code, "init", "-qb", "trunk")
        k.dump(code / "app.py", "raise RuntimeError('cannot run imported code')")
        commit(code, "No documents yet")
        self.recipe.write_text('version = 1\n[wiki]\nprojects = ["empty"]\n')
        token = self.preview()
        seed.run(self.wiki, self.recipe, token)
        data = k.check(self.wiki, "seed/" + token)
        self.assertFalse(data["topics"])
        self.assertEqual(data["projects"]["empty"]["branch"], "trunk")
        k.git(self.wiki, "merge", "--ff-only", "seed/" + token)
        k.dump(code / "docs/notes/late.md", "Not selected by the next recipe")
        commit(code, "Future change")
        self.recipe.write_text(self.local)
        followup = self.preview()
        seed.run(self.wiki, self.recipe, followup)
        next_data = k.check(self.wiki, "seed/" + followup)
        self.assertEqual(next_data["projects"]["empty"], data["projects"]["empty"])
        self.assertEqual(len(next_data["topics"]), 1)

    def test_bad_scope_and_unknown_fields_fail_before_any_branch(self):
        for contents in [
            self.local.replace("projects =", "project ="),
            self.local.replace("guides", "../private"),
            self.local.replace("forecast", "missing"),
            self.local.replace("handbook", "wiki"),
            self.local.replace("guides", "guides/private"),
            self.local.replace("guides", "guides/*"),
            self.local + self.local[self.local.index("[[references]]") :],
        ]:
            self.recipe.write_text(contents)
            with self.subTest(contents=contents), self.assertRaises(ValueError):
                self.preview()
        self.assertFalse(k.git(self.wiki, "branch", "--list", "seed/*"))

    def test_wrong_gitlab_host_never_uses_a_credential(self):
        self.recipe.write_text(
            'version = 1\n[wiki]\nprovider="gitlab"\ngitlab_url="https://team.invalid"\nrepository="team/wiki"\nprojects=["team/sales"]\n'
        )
        with (
            patch.dict(os.environ, GITLAB_URL="https://wrong.invalid"),
            patch.object(providers.Host, "request") as request,
            self.assertRaisesRegex(ValueError, "No credentials sent"),
        ):
            self.preview()
        request.assert_not_called()

    @patch.dict(os.environ, KNOWLEDGE_SOURCE_TOKEN="fixture", GIT_ALLOW_PROTOCOL="file")
    def test_hosted_seed_and_next_refresh_on_both_providers(self):
        for provider in ("github", "gitlab"):
            with self.subTest(provider=provider):
                root = clone_layout(self.base / provider)
                org = "qa" if provider == "github" else "qa/analytics"
                self.recipe.write_text(f'''version = 1
[wiki]
provider = "{provider}"
repository = "{org}/knowledge"
projects = ["{org}/forecast"]
[[references]]
label = "shared"
repository = "{org}/handbook"
paths = ["standards"]
''')
                blob = b"# Batch key\n\nUse a durable ID.\n"
                oid = hashlib.sha1(b"blob " + str(len(blob)).encode() + b"\0" + blob).hexdigest()

                def api(host, path, payload=None, *, org=org, oid=oid, blob=blob):
                    self.assertIsNone(payload)
                    self.assertEqual(host.role, "source")
                    name = org + ("/forecast" if "forecast" in path else "/handbook")
                    if "/branches/" in path:
                        return {"commit": {"sha": "a" * 40, "id": "a" * 40}}
                    if "/tree" in path:
                        project = "forecast" in path or "/projects/1/" in path
                        rows = [
                            {
                                "path": "docs/notes/batch.md" if project else "standards/replay.md",
                                "mode": "100644",
                                "type": "blob",
                                "sha": oid,
                                "id": oid,
                            }
                        ]
                        if not project:
                            rows.append(dict(rows[0], path="not-selected.md", sha="b" * 40, id="b" * 40))
                        return {"tree": rows} if host.github else rows
                    if "/blobs/" in path:
                        self.assertTrue(path.endswith(oid))
                        return {"encoding": "base64", "content": base64.b64encode(blob).decode()}
                    return {
                        "full_name": name,
                        "path_with_namespace": name,
                        "id": 1 if "forecast" in name else 2,
                        "default_branch": "main",
                    }

                with patch.object(providers.Host, "request", api):
                    token = seed.run(root, self.recipe).split("--apply ")[-1]
                    seed.run(root, self.recipe, token)
                    branch = "seed/" + token
                    cfg = tomllib.loads(k.view(root, branch, "knowledge.toml"))
                    self.assertEqual(cfg["reference_sources"], {"shared": org + "/handbook"})
                    self.assertEqual(cfg["collection"]["repositories"], [org + "/forecast"])
                    self.assertEqual(len(k.check(root, branch)["topics"]), 1)
                    k.git(root, "merge", "--ff-only", branch)
                    self.assertIn("Already seeded", seed.run(root, self.recipe))
                    self.assertEqual(library.refresh(cfg, library.catalog(root, "main")), {})
                    self.assertIn("No document changes", hub.sync(root))
                    self.assertFalse(k.git(root, "remote"))
