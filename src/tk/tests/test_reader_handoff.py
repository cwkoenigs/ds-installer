"""Replay a project-to-wiki change from a different Git clone with a running Zensical reader."""

import json
import os
import select
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler, build_opener

from test_operations import clone_layout, commit

import hub
import knowledge as k
import sources


@unittest.skipUnless(shutil.which("zensical"), "needs the site renderer")
class ReaderHandoff(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.enterContext(patch.dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                                     GIT_ALLOW_PROTOCOL="file", GITLAB_URL="https://gitlab.example.com"))
        self.author = clone_layout(base / "maintainer")
        self.reader = base / "reader"
        self.project = base / "source"
        k.git(base, "init", "-qb", "main", str(self.project))
        self.note = self.project / "docs/notes/cutoff.md"
        k.dump(self.project / "README.md", "# Night shift\n\nAssign incoming loads to a duty day.\n\nOwner: Dispatch")
        k.dump(self.note, "# Shift boundary\n\nUse AmberClock for the closeout.")
        commit(self.project, "Establish the original convention")
        for path in k.ROOT.glob("*.py"):
            shutil.copy2(path, self.author / path.name)
        for name in ("record.md", "DEPLOY.md", "OPERATIONS.md", ".gitignore"):
            shutil.copy2(k.ROOT / name, self.author / name)
        shutil.copytree(k.ROOT / "web", self.author / "web")
        k.dump(self.author / "knowledge.toml", '[knowledge]\ntitle="Field pilot"\nbranch="main"\n'
               'repository="ops/data/wiki"\n[collection]\nprovider="gitlab"\nnamespace="ops/data"\n'
               'repositories=["ops/data/shifts"]\n')
        commit(self.author, "Select a private project")
        # Use real Git trees, blobs and commits. Substitute the transport only.
        host = self.enterContext(patch.object(sources, "Host")).return_value
        host.home = os.environ["GITLAB_URL"]
        host.projects.side_effect = lambda *args: [
            ("ops/data/shifts", "main", k.git(self.project, "rev-parse", "main"), self.project)
        ]
        host.tree.side_effect = sources.local_tree
        host.blob.side_effect = lambda repo, oid, limit: k.git(repo, "cat-file", "blob", oid)
        self.publish()
        k.git(base, "clone", "-q", "--no-local", str(self.author), str(self.reader))
        k.git(self.reader, "config", f"url.{self.author.as_uri()}.insteadOf",
              "https://gitlab.example.com/ops/data/wiki.git")
        self.original = k.published(self.reader)
        self.http = build_opener(ProxyHandler({}))
        self.proc = subprocess.Popen([sys.executable, "-B", "server.py", "--json", "--port", "0"],
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=self.reader)
        self.addCleanup(self.stop)
        ready, _, _ = select.select([self.proc.stdout], [], [], 45)
        self.assertTrue(ready, "local wiki did not start")
        line = self.proc.stdout.readline()
        self.assertTrue(line, self.proc.stderr.read()[-500:] if not line else "")
        self.url = json.loads(line)["url"]

    def stop(self):
        self.proc.terminate()
        self.proc.communicate(timeout=10)

    def publish(self, branch=None):
        k.git(self.author, "merge", "--ff-only", branch or hub.sync(self.author))
        return k.published(self.author)

    def page(self, route):
        with self.http.open(self.url + route, timeout=30) as response:
            return response.read().decode()

    def published_markdown(self):
        # No Python client, project hook, writable wiki checkout or DS needed by a reader.
        k.git(self.reader, "fetch", "-q", "--no-tags", "--no-recurse-submodules", "origin", "refs/heads/main")
        return k.git(self.reader, "rev-parse", "--verify", "FETCH_HEAD^{commit}")

    def static_search(self, ref):
        subprocess.run([sys.executable, "-B", "team.py", "build"], cwd=self.author, check=True,
                       env={**os.environ, "CI": "true"}, capture_output=True, text=True, timeout=60)
        output = self.author / "public"
        self.assertEqual(json.loads((output / "build-info.json").read_text())["revision"], ref)
        return (output / "search.json").read_text()

    def test_directory_is_reviewed_not_a_copy_of_the_readers_configuration(self):
        def inventory():
            return self.page("projects/")

        self.assertIn("Assign incoming loads to a duty day.", inventory())
        self.assertIn("Dispatch", inventory())
        trail = k.view(self.reader, self.original, "wiki/project-sources.md")
        self.assertIn("Owner: Dispatch", trail)
        self.assertIn("Assign incoming loads", trail)
        config = self.author / "knowledge.toml"
        config.write_text(config.read_text().replace('["ops/data/shifts"]', '["ops/data/shifts","ops/data/pickups"]'))
        commit(self.author, "Approve a source not yet collected")
        page = inventory()
        self.assertIn("ops/data/pickups", page)
        self.assertIn("Awaiting first collection", page)
        self.assertNotIn("pickups", (self.reader / "knowledge.toml").read_text())

        k.dump(self.project / "README.md", "# Night shift\n\nReconcile the nightly route.")
        commit(self.project, "Replace the description and remove the old owner")
        config.write_text(config.read_text().replace(',"ops/data/pickups"', ""))
        commit(self.author, "Remove the uncollected pilot registration")
        branch = hub.sync(self.author)
        self.assertIn("Dispatch", inventory())
        updated = self.publish(branch)
        page = inventory()
        self.assertIn("Reconcile the nightly route.", page)
        self.assertNotIn("Dispatch", page)
        self.assertNotIn("ops/data/pickups", page)
        self.assertNotIn("Dispatch", k.view(self.reader, updated, "wiki/project-sources.md"))

    def test_archived_instruction_does_not_leak_into_the_site_or_search(self):
        k.dump(self.note, "---\nstatus: retired\n---\n# Old cutoff\n\nUse YellowClock at noon.")
        commit(self.project, "Retire the original cutoff")
        ref = self.publish()
        self.assertFalse("YellowClock" in self.static_search(ref), "Hosted search exposed retired advice")
        for route in ("", "wiki/", "search.json"):
            self.assertFalse("YellowClock" in self.page(route), route)
        self.assertIn("Historical", self.page("health/"))
        self.assertIn("YellowClock", k.view(self.reader, ref, "wiki/" + next(
            key for key, item in k.read(self.reader, ref, "state/manifest.json")["topics"].items()
            if item["title"] == "Old cutoff") + ".md"))

    def test_search_is_current_without_a_homepage_reload(self):
        topics = k.read(self.reader, "HEAD", "state/manifest.json")["topics"]
        key = next(key for key, item in topics.items() if item["title"] == "Shift boundary")
        route = "wiki/" + key + "/"
        self.assertIn("AmberClock", self.static_search(self.original))
        self.assertIn("AmberClock", self.page(route))
        self.assertIn("AmberClock", self.page("search.json"))
        k.dump(self.note, "# Shift boundary\n\nUse VioletClock for the closeout.")
        self.assertIn("No document changes", hub.sync(self.author))
        commit(self.project, "Correct the cutoff")
        review = hub.sync(self.author)
        self.assertNotIn("VioletClock", self.page("search.json"))
        self.assertEqual(self.published_markdown(), self.original)
        corrected = self.publish(review)
        index = self.page("search.json")  # no preceding HTML request
        self.assertTrue("VioletClock" in index and "AmberClock" not in index, "Search served the old cutoff")
        self.assertIn("VioletClock", self.page(route))
        self.assertEqual(self.published_markdown(), corrected)
        self.assertIn("VioletClock", k.view(self.reader, corrected, "wiki/" + key + ".md"))
        static = self.static_search(corrected)
        self.assertTrue("VioletClock" in static and "AmberClock" not in static)
        self.assertEqual(json.loads(self.page("build-info.json"))["revision"], corrected)

        # Simulate lost read access. A failed refresh must not quietly serve old search data.
        self.author.rename(self.author.with_name("unreachable"))
        try:
            with self.assertRaises(HTTPError) as unavailable:
                self.page("search.json")
            self.assertEqual(unavailable.exception.code, 500)
            self.assertNotIn(b"VioletClock", unavailable.exception.read())
        finally:
            self.author.with_name("unreachable").rename(self.author)
        self.assertIn("VioletClock", self.page("search.json"))

        self.note.unlink()
        commit(self.project, "Withdraw the cutoff")
        review = hub.sync(self.author)
        self.assertIn("VioletClock", self.page("search.json"))
        withdrawn = self.publish(review)
        self.assertNotIn("VioletClock", self.page("search.json"))
        with self.assertRaises(HTTPError) as blocked:
            self.page(route)
        self.assertEqual(blocked.exception.code, 404)
        self.assertEqual(self.published_markdown(), withdrawn)
        self.assertNotIn(key, k.view(self.reader, withdrawn, "wiki/index.md"))
        self.assertFalse(k.git(self.reader, "ls-tree", "--name-only", withdrawn, "--", "wiki/" + key + ".md"))
        self.assertNotIn("VioletClock", self.static_search(withdrawn))
        self.assertFalse((self.author / "public" / route / "index.html").exists())
        # Fetching a verified revision must not reset the second developer's checkout.
        self.assertEqual(k.published(self.reader), self.original)
        self.assertFalse(k.git(self.reader, "status", "--porcelain"))
        self.assertFalse(k.git(self.project, "status", "--porcelain"))
