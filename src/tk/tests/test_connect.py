"""Workstation URL registration against local Git transport, never a real Git host."""
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.request import ProxyHandler, build_opener

import knowledge as k
from test_operations import clone_layout, commit


class ReaderConnection(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.reader = clone_layout(self.home / "local wiki")
        self.remote = self.home / "central.git"
        self.url = "https://gitlab.example.test:9443/engineering/data/wiki.git"
        self.env = dict(HOME=str(self.home), PATH=os.environ["PATH"], GIT_ALLOW_PROTOCOL="file",
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                        TK_READER_WORKSPACE=str(self.reader))
        k.git(self.home, "init", "-q", "--bare", "-b", "trunk", str(self.remote))
        self.redirect()
        self.local = k.git(self.reader, "rev-parse", "HEAD")
        self.note = self.reader / "work-draft/private.md"
        k.dump(self.note, "Private draft")
        (self.reader / "wiki/index.md").write_text("Work in progress")
        self.before = k.git(self.reader, "status", "--porcelain")

    def redirect(self):
        k.git(self.reader, "config", "url." + self.remote.as_uri() + ".insteadOf", self.url)

    def tk(self, *args, code=0):
        result = subprocess.run([sys.executable, "-B", str(k.CODE / "cli.py"), *args, "--json"],
                                cwd=self.home, capture_output=True, stdin=subprocess.DEVNULL, text=True,
                                env=self.env, check=False, timeout=15)
        self.assertEqual(result.returncode, code, (result.stdout, result.stderr))
        self.assertNotIn("Traceback", result.stderr)
        return json.loads(result.stdout)

    def publish(self, github=False):
        self.author = clone_layout(self.home / "author")
        k.git(self.author, "branch", "-m", "trunk")
        provider = "github" if github else "gitlab"
        repo = "ops/wiki" if github else "engineering/data/wiki"
        host = "" if github else "https://gitlab.example.test:9443"
        k.dump(self.author / "knowledge.toml",
               f'[knowledge]\ntitle="Lab"\nbranch="trunk"\nrepository="{repo}"\ngitlab_url="{host}"\n'
               f'[collection]\nprovider="{provider}"\nnamespace="{repo.rsplit("/", 1)[0]}"\nrepositories=[]\n')
        self.standard = self.author / "standards/accepted/duty.md"
        k.dump(self.standard, '+++\nversion=1\napplies_to=["analysis"]\n+++\n# Duty window\n\nUse HarborClock.')
        commit(self.author, "Publish wiki")
        k.git(self.author, "push", "-q", str(self.remote), "trunk")

    def test_register_empty_retry_join_refresh_and_disconnect(self):
        empty = self.tk("connect", self.url.removesuffix(".git"))
        self.assertEqual(empty["connection"], "pending")
        self.assertIn("tk connect", empty["teammates"])
        self.assertIn("tk init", empty["owner setup"])
        self.assertEqual(k.git(self.remote, "for-each-ref"), "")
        self.assertEqual(self.tk("status")["provider"], "local")
        self.assertEqual(self.tk("status")["connection"], "pending")
        self.publish()
        self.assertEqual(self.tk("connect")["connection"], "connected")
        self.assertEqual(self.tk("connect", self.url)["branch"], "trunk")
        status = self.tk("status")
        self.assertEqual(status["provider"], "gitlab")
        self.assertEqual(status["revision"], k.git(self.remote, "rev-parse", "HEAD"))
        self.assertEqual(self.tk("check", "--type", "analysis")["accepted"][0]["version"], 1)
        self.assertEqual(self.tk("find", "HarborClock")["results"][0]["authority"], "accepted standard")
        self.standard.unlink()
        commit(self.author, "Remove rule")
        k.git(self.author, "push", "-q", str(self.remote), "trunk")
        self.assertFalse(self.tk("find", "HarborClock")["results"])
        self.remote.rename(self.home / "unavailable")
        self.assertIn("Cannot fetch", self.tk("status", code=2)["error"])
        self.assertIn("Cannot fetch", self.tk("connect", code=2)["error"])
        self.assertEqual(self.tk("disconnect")["connection"], "local")
        self.assertEqual(self.tk("status")["revision"], self.local)
        self.assertEqual(k.git(self.reader, "remote"), "")
        self.assertEqual(k.git(self.reader, "status", "--porcelain"), self.before)
        self.assertEqual(self.note.read_text(), "Private draft")

    def test_wrong_target_and_new_remote_identity_are_rejected(self):
        self.publish()
        bad = "https://gitlab.example.test:9443/other/wiki.git"
        k.git(self.reader, "config", "--add", "url." + self.remote.as_uri() + ".insteadOf", bad)
        self.assertIn("match", self.tk("connect", bad, code=2)["error"])
        self.assertEqual(self.tk("status")["provider"], "local")
        self.tk("connect", self.url)
        self.assertIn("disconnect", self.tk("connect", bad, code=2)["error"])
        p = self.author / "knowledge.toml"
        p.write_text(p.read_text().replace("data/wiki", "data/another"))
        commit(self.author, "Changed repository")
        k.git(self.author, "push", "-q", str(self.remote), "trunk")
        self.assertIn("match", self.tk("find", "HarborClock", code=2)["error"])
        self.tk("disconnect")

    def test_github_and_no_change_to_repository_or_team_settings(self):
        self.url = "https://github.com/ops/wiki.git"
        self.redirect()
        self.publish(github=True)
        before = k.git(self.remote, "for-each-ref")
        self.assertEqual(self.tk("connect", self.url)["provider"], "github")
        self.assertEqual(self.tk("status")["branch"], "trunk")
        self.assertEqual(k.git(self.remote, "for-each-ref"), before)
        self.assertEqual(k.git(self.reader, "status", "--porcelain"), self.before)
        self.assertEqual(k.git(self.reader, "rev-parse", "HEAD"), self.local)

    def test_no_secret_echo_and_nonwiki_is_not_empty(self):
        for url in ("http://site/group/repo", "git@host:group/repo.git",
                    "https://user:never-display@host/group/repo", "https://host/group/repo?secret=never-display",
                    "https://host/group/repo/-/tree/main", "file:///local/repo", "https://github.com/a/b/c"):
            result = self.tk("connect", url, code=2)
            self.assertNotIn("never-display", str(result))
        self.tk("connect", code=2)
        project = self.home / "unrelated"
        project.mkdir()
        k.git(project, "init", "-q", "-b", "trunk")
        k.dump(project / "README.md", "Not a team wiki")
        commit(project, "First")
        k.git(project, "push", "-q", str(self.remote), "trunk")
        self.assertIn("Team Knowledge", self.tk("connect", self.url, code=2)["error"])
        self.assertEqual(self.tk("status")["provider"], "local")

    def test_conflicting_self_managed_host_fails_before_connection(self):
        self.env["GITLAB_URL"] = "https://other.example.test"
        self.assertIn("GITLAB_URL", self.tk("connect", self.url, code=2)["error"])
        self.assertEqual(self.tk("status")["provider"], "local")

    def test_linked_worktrees_do_not_change_each_others_selection(self):
        other = self.home / "other team"
        k.git(self.reader, "worktree", "add", "-q", "--detach", str(other))
        self.publish()
        self.tk("connect", self.url)
        self.env["TK_READER_WORKSPACE"] = str(other)
        self.assertEqual(self.tk("status")["provider"], "local")
        self.tk("disconnect")
        self.env["TK_READER_WORKSPACE"] = str(self.reader)
        self.assertEqual(self.tk("status")["provider"], "gitlab")

    @unittest.skipUnless(shutil.which("zensical"), "needs the site renderer")
    def test_connected_website_excludes_local_reviews_and_stops_on_disconnect(self):
        self.publish()
        shutil.copytree(k.CODE / "web", self.reader / "web")
        k.git(self.reader, "branch", "proposal/private-local-name")
        self.tk("connect", self.url)
        proc = subprocess.Popen([sys.executable, "-B", str(k.CODE / "server.py"), "--port", "0", "--json"],
                                env=self.env, cwd=self.home, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            self.assertTrue(select.select([proc.stdout], [], [], 45)[0])
            line = proc.stdout.readline()
            self.assertTrue(line, proc.stderr.read()[-600:] if not line else "")
            address = json.loads(line)["url"]
            http = build_opener(ProxyHandler({}))
            with http.open(address + "search.json", timeout=10) as response:
                index = response.read().decode()
            self.assertIn("HarborClock", index)
            self.assertNotIn("private-local-name", index)
            self.tk("disconnect")
            with self.assertRaises(HTTPError) as exc:
                http.open(address + "search.json", timeout=10)
            self.assertIn("Restart tk open", exc.exception.read().decode())
        finally:
            proc.terminate()
            proc.communicate(timeout=10)
