"""First publication through real local Git; the git shim substitutes only the transport."""

import hashlib
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_operations import clone_layout, commit

import knowledge as k
import providers


class FirstPublish(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.reader = clone_layout(self.home / "private drafts")
        k.dump(self.reader / "work-documents/omit.txt", "Do not upload")
        k.dump(self.reader / "work-draft/local.md", "Not reviewed")
        k.dump(self.reader / "wiki/only-here.md", "Private local content")
        commit(self.reader, "Local history must not ship")
        k.dump(
            self.reader / "knowledge.toml", (self.reader / "knowledge.toml").read_text() + "\n# Local edit\n"
        )
        self.snapshot = k.git(self.reader, "status", "--porcelain")
        self.kit = self.home / "Mac kit"
        self.kit.mkdir()
        self.source = clone_layout(self.kit / "team-knowledge")
        k.dump(self.source / "record.md", "Starter file")
        k.dump(self.source / ".gitlab-ci.yml", "verify: {script: echo test}")
        self.seal()
        k.dump(self.source / "not-in-manifest.txt", "Not part of the public release")
        self.remote = self.home / "empty.git"
        k.git(self.home, "init", "-q", "--bare", "-b", "main", str(self.remote))
        self.url = "https://gitlab.example.test/ops/team/wiki.git"
        self.tools = self.home / "bin"
        self.tools.mkdir()
        self.real = shutil.which("git")
        shim = self.tools / "git"
        shim.write_text(f"""#!/usr/bin/env python3
import os, sys
args = sys.argv[1:]
if 'credential.helper=' in args:
    sys.exit(128)
if '--get-url' not in args and any(x in args for x in ('ls-remote', 'push', 'fetch')):
    args = [os.environ['TEST_REMOTE'] if a == os.environ['TEST_URL'] else a for a in args]
os.execv({self.real!r}, ['git', *args])
""")
        shim.chmod(0o700)
        self.enterContext(
            patch.dict(
                os.environ,
                HOME=str(self.home),
                GITLAB_URL="https://gitlab.example.test",
                GIT_CONFIG_GLOBAL=os.devnull,
                GIT_CONFIG_NOSYSTEM="1",
                GIT_ALLOW_PROTOCOL="file",
                PATH=str(self.tools) + os.pathsep + os.environ["PATH"],
                TEST_REMOTE=str(self.remote),
                TEST_URL=self.url,
            )
        )
        self.enterContext(patch.object(providers, "GITLAB", "https://gitlab.example.test"))
        self.enterContext(patch.object(k, "ROOT", self.reader))
        self.enterContext(patch.object(k, "CODE", self.source))

    def seal(self):
        files = {
            str(p.relative_to(self.source)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in self.source.rglob("*")
            if p.is_file() and ".git" not in p.parts and p.name != "PACKAGE.json"
        }
        manifest = self.source / "PACKAGE.json"
        k.dump(manifest, {"files": files})
        k.dump(
            self.kit / "SHA256SUMS",
            hashlib.sha256(manifest.read_bytes()).hexdigest() + "  team-knowledge/PACKAGE.json\n",
        )

    def setup_wiki(self, answer="PUBLISH", *, machine=False, branch="main"):
        import bootstrap

        with (
            patch("sys.stdin.isatty", return_value=True),
            patch("sys.stdout.isatty", return_value=True),
            patch("builtins.input", return_value=answer) as prompt,
            patch("terminal_ui.labelled"),
        ):
            result = bootstrap.initialize(branch, machine)
            if machine:
                prompt.assert_not_called()
            return result

    def assert_empty(self):
        self.assertEqual(k.git(self.remote, "for-each-ref"), "")

    def register(self):
        import connection

        row = connection.connect(self.url, True)
        self.assertEqual(row["connection"], "pending")
        self.assertIn("tk init", row["owner setup"])
        self.assert_empty()

    def test_confirmed_initialization_does_not_use_reader_history_or_files(self):
        self.register()
        before = k.git(self.reader, "rev-parse", "HEAD")
        result = self.setup_wiki()
        self.assertEqual(result["connection"], "connected")
        self.assertEqual(k.git(self.remote, "rev-list", "--count", "HEAD"), "1")
        self.assertEqual(k.git(self.remote, "for-each-ref", "--format=%(refname)"), "refs/heads/main")
        self.assertEqual(
            k.git(self.remote, "ls-tree", "-r", "--name-only", "HEAD").splitlines(),
            sorted(json.loads((self.source / "PACKAGE.json").read_bytes())["files"]),
        )
        self.assertEqual(k.git(self.reader, "rev-parse", "HEAD"), before)
        self.assertEqual(k.git(self.reader, "status", "--porcelain"), self.snapshot)
        self.assertEqual(k.git(self.reader, "remote"), "")
        with patch.dict(os.environ, GITLAB_URL="https://gitlab.example.test"):
            self.assertEqual(k.check(self.remote, "HEAD"), {"topics": {}, "projects": {}})
        cfg = k.view(self.remote, "HEAD", "knowledge.toml")
        self.assertIn('repository = "ops/team/wiki"', cfg)
        self.assertIn("discover = false", cfg)
        self.assertIn("repositories = []", cfg)
        self.assertNotIn("Local edit", cfg)
        with self.assertRaisesRegex(ValueError, "connected|already"):
            self.setup_wiki()

    def test_no_implicit_publication(self):
        with self.assertRaisesRegex(ValueError, "tk connect"):
            self.setup_wiki()
        self.register()
        self.assertFalse(self.setup_wiki(machine=True)["published"])
        for answer in ("", "yes", "not sure"):
            self.assertFalse(self.setup_wiki(answer)["published"])
        self.assert_empty()

    def test_modified_kit_and_altered_manifest_are_refused(self):
        self.register()
        k.dump(self.source / "record.md", "tampered")
        with self.assertRaisesRegex(ValueError, "modified|damaged"):
            self.setup_wiki()
        k.dump(self.source / "PACKAGE.json", "{}")
        with self.assertRaisesRegex(ValueError, "damaged|checksum|modified"):
            self.setup_wiki()
        self.assert_empty()

    def test_concurrent_initialization_preserves_other_commit(self):
        self.register()

        def race(_):
            k.git(self.reader, "push", "-q", str(self.remote), "main")
            return "PUBLISH"

        import bootstrap

        with (
            patch("sys.stdin.isatty", return_value=True),
            patch("sys.stdout.isatty", return_value=True),
            patch("builtins.input", side_effect=race),
            patch("terminal_ui.labelled"),
            self.assertRaisesRegex(ValueError, "tk connect"),
        ):
            bootstrap.initialize("main", False)
        self.assertEqual(k.git(self.reader, "rev-parse", "HEAD"), k.git(self.remote, "rev-parse", "HEAD"))

    def test_public_destination_refused(self):
        self.register()
        shim = self.tools / "git"
        shim.write_text(shim.read_text().replace("sys.exit(128)", "sys.exit(0)"))
        with self.assertRaisesRegex(ValueError, "Private"):
            self.setup_wiki()
        self.assert_empty()

    def test_wrong_push_destination_refused(self):
        self.register()
        path = self.home / "global-config"
        k.git(
            self.home,
            "config",
            "--file",
            str(path),
            "url.https://other.example.test/.pushInsteadOf",
            self.url,
        )
        with (
            patch.dict(os.environ, GIT_CONFIG_GLOBAL=str(path)),
            self.assertRaisesRegex(ValueError, "rewrote"),
        ):
            self.setup_wiki()
        self.assert_empty()

    def test_github_lost_response_recovers_without_republishing(self):
        import connection

        self.url = "https://github.com/org/handbook.git"
        with patch.dict(os.environ, TEST_URL=self.url):
            self.register()
            with patch.object(connection, "connect", side_effect=ValueError("lost reply")):
                with self.assertRaisesRegex(ValueError, "may have succeeded"):
                    self.setup_wiki()
            self.assertIsNone(connection.saved()["branch"])
            first = k.git(self.remote, "rev-parse", "HEAD")
            with self.assertRaisesRegex(ValueError, "not empty"):
                self.setup_wiki()
            self.assertEqual(connection.connect(None, True)["connection"], "connected")
            self.assertEqual(k.git(self.remote, "rev-parse", "HEAD"), first)

    def test_nonstandard_default_branch(self):
        self.register()
        k.git(self.remote, "symbolic-ref", "HEAD", "refs/heads/trunk")
        self.assertEqual(self.setup_wiki(branch="trunk")["branch"], "trunk")


    def test_nested_kit_needs_a_managed_ignored_tool_directory(self):
        import team

        outer = self.home / "distribution"
        k.git(self.home, "init", "-q", str(outer))
        tools = outer / "ds-work"
        kit = tools / "releases/revision/kit/team-knowledge"
        kit.parent.mkdir(parents=True)
        shutil.copytree(self.source, kit, ignore=shutil.ignore_patterns(".git"))
        with self.assertRaisesRegex(ValueError, "outside"):
            team.package_files(kit)
        (tools / ".install.lock").touch()
        with self.assertRaisesRegex(ValueError, "outside"):
            team.package_files(kit)
        (tools / ".gitignore").write_text("*\n")
        self.assertIn("knowledge.toml", team.package_files(kit))
        k.git(outer, "add", "-f", "ds-work/.gitignore")
        with self.assertRaisesRegex(ValueError, "outside"):
            team.package_files(kit)

    def test_upgrade_between_adoption_and_publication_checks_previous_seal(self):
        import adopt

        clone = self.home / "Already cloned"
        k.git(self.home, "clone", "-q", "--no-local", self.remote, clone)
        k.git(clone, "symbolic-ref", "HEAD", "refs/heads/main")
        k.git(clone, "remote", "set-url", "origin", self.url)
        adopt.checkout(clone)
        ref = k.git(clone, "rev-parse", "HEAD")
        tools = self.home / "ds-work"
        old = tools / "releases/old"
        shutil.copytree(self.kit, old / "Team-Knowledge-Mac")
        k.dump(old / ".installed", "fingerprint")
        k.dump(tools / ".previous.json", {"name": "old", "digest": "fingerprint"})
        self.kit = tools / "releases/new/Team-Knowledge-Mac"
        self.source = self.kit / "team-knowledge"
        shutil.copytree(old / "Team-Knowledge-Mac", self.kit)
        k.dump(self.source / "record.md", "Updated code")
        self.seal()
        k.dump(clone / "work-documents/doc.md", "Keep private")
        with patch.object(k, "ROOT", clone), patch.object(k, "CODE", self.source):
            old_file = old / "Team-Knowledge-Mac/team-knowledge/record.md"
            before = old_file.read_bytes()
            old_file.write_text("Edited")
            with self.assertRaisesRegex(ValueError, "modified"):
                self.setup_wiki()
            self.assert_empty()
            old_file.write_bytes(before)
            self.assertIn("previous installer", self.setup_wiki(machine=True)["includes"])
            self.assert_empty()
            self.assertTrue(self.setup_wiki()["published"])
        self.assertEqual(k.git(self.remote, "rev-parse", "HEAD"), ref)
        self.assertNotIn("work-documents", k.git(self.remote, "ls-tree", "-r", "HEAD"))

    def test_adopted_clone_publishes_the_same_commit_after_confirmation(self):
        import adopt
        import connection

        clone = self.home / "Already cloned"
        k.git(self.home, "clone", "-q", "--no-local", self.remote, clone)
        k.git(clone, "symbolic-ref", "HEAD", "refs/heads/main")
        k.git(clone, "remote", "set-url", "origin", self.url)
        self.assertEqual(adopt.checkout(clone)["connection"], "pending")
        ref = k.git(clone, "rev-parse", "HEAD")
        self.assert_empty()
        k.dump(clone / "README.md", "private edit")
        k.dump(clone / "my-local-notes.txt", "not for publication")
        with patch.object(k, "ROOT", clone):
            self.assertFalse(self.setup_wiki("")["published"])
            self.assert_empty()
            self.assertTrue(self.setup_wiki()["published"])
            self.assertEqual(connection.saved()["branch"], "main")
        self.assertEqual(k.git(self.remote, "rev-parse", "HEAD"), ref)
        self.assertEqual(k.git(clone, "remote", "get-url", "origin"), self.url)
        self.assertEqual((clone / "README.md").read_text(), "private edit")
        self.assertNotIn("my-local-notes", k.git(self.remote, "ls-tree", "-r", "HEAD"))
