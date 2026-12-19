"""Local checkout selection and adoption: no remote calls or worktree replacement."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_operations import clone_layout, commit

import knowledge as k


class AdoptCheckout(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.workspace = clone_layout(self.home / "default")
        self.empty = self.home / "blank.git"
        self.clone = self.home / "Developer" / "Our team wiki"
        k.git(self.home, "init", "-q", "--bare", "-b", "trunk", self.empty)
        k.git(self.home, "clone", "-q", "--no-local", self.empty, self.clone)
        k.git(self.clone, "symbolic-ref", "HEAD", "refs/heads/trunk")
        self.env = dict(
            HOME=str(self.home),
            PATH=os.environ["PATH"],
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_CONFIG_NOSYSTEM="1",
            GIT_ALLOW_PROTOCOL="file",
            LANG="en_US.UTF-8",
            TK_READER_WORKSPACE=str(self.workspace),
        )
        # A minimal sealed test kit separate from both user checkouts.
        self.app = self.home / "kit/team-knowledge"
        self.app.mkdir(parents=True)
        for f in k.CODE.glob("*.py"):
            shutil.copy2(f, self.app)
        for name in [
            "state/manifest.json",
            "wiki/index.md",
            "wiki/log.md",
            "knowledge.toml",
            ".gitignore",
            "standards/README.md",
            "record.md",
            "templates/portable.json",
        ]:
            path = self.app / name
            path.parent.mkdir(parents=True, exist_ok=True)
            source = self.workspace / name
            shutil.copy2(source if source.is_file() else k.CODE / name, path)
        k.dump(self.app / "knowledge.toml", '[knowledge]\ntitle = "Test"\nbranch = "main"\nurl = ""\n'
               '[collection]\nprovider = "local"\ndirectory = ".sources"\n[creation]\ndirectory = "../projects"\n')
        package = self.app / "PACKAGE.json"
        files = {
            str(f.relative_to(self.app)): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in self.app.rglob("*")
            if f.is_file()
        }
        k.dump(package, {"files": files})
        k.dump(
            self.app.parent / "SHA256SUMS",
            hashlib.sha256(package.read_bytes()).hexdigest() + "  team-knowledge/PACKAGE.json\n",
        )

    def tk(self, *args, cwd=None, ok=True):
        p = subprocess.run(
            [sys.executable, "-B", self.app / "cli.py", *args, "--json"],
            env=self.env,
            cwd=cwd or self.home,
            text=True,
            capture_output=True,
            check=False,
            timeout=15,
            stdin=subprocess.DEVNULL,
        )
        self.assertEqual(p.returncode == 0, ok, (p.stdout, p.stderr))
        self.assertNotIn("Traceback", p.stderr)
        return json.loads(p.stdout)

    def test_adopt_detects_empty_hosted_clone_and_reuses_it(self):
        url = "git@lab.example.test:ops/our-wiki.git"
        k.git(self.clone, "remote", "set-url", "origin", url)
        first = self.tk("adopt", cwd=self.clone)
        self.assertEqual(first["wiki"], str(self.clone))
        self.assertEqual(first["repository"], "https://lab.example.test/ops/our-wiki.git")
        self.assertEqual(first["connection"], "pending")
        self.assertEqual(first["branch"], "trunk")
        revision = self.tk("status")["revision"]
        self.tk("adopt", ".", cwd=self.clone)
        self.assertEqual(self.tk("status")["revision"], revision)
        self.assertEqual(k.git(self.clone, "remote", "get-url", "origin"), url)
        self.assertFalse(k.git(self.clone, "status", "--porcelain"))

    def test_adopt_new_folder_and_refuse_project(self):
        other = self.home / "project"
        other.mkdir()
        (other / "notes.md").write_text("Keep this")
        self.assertIn("tk ingest", self.tk("adopt", "project", ok=False)["error"])
        self.assertFalse((other / ".git").exists())
        self.tk("adopt", "https://lab.example.test/g/wiki.git", ok=False)
        self.tk("adopt", "workspace-child", cwd=self.workspace, ok=False)
        self.assertFalse((self.workspace / "workspace-child").exists())
        self.tk("adopt", "New wiki")
        self.assertEqual(self.tk("status")["wiki"], str(self.home / "New wiki"))
        self.assertEqual((other / "notes.md").read_text(), "Keep this")

    def test_empty_clone_in_place_and_repeated_use(self):
        old = self.tk("status")["revision"]
        origin = k.git(self.clone, "remote", "get-url", "origin")
        config = (self.clone / ".git/config").read_bytes()
        answer = self.tk("connect", ".", cwd=self.clone)
        self.assertEqual(answer["wiki"], str(self.clone))
        self.assertEqual(answer["branch"], "trunk")
        self.assertTrue((self.clone / "knowledge.toml").is_file())
        self.assertFalse((self.clone / "team-knowledge").exists())
        self.assertEqual(k.git(self.clone, "remote", "get-url", "origin"), origin)
        self.assertEqual((self.clone / ".git/config").read_bytes(), config)
        self.assertEqual(k.git(self.clone, "status", "--porcelain"), "")
        self.assertEqual(k.git(self.empty, "for-each-ref"), "")
        ref = k.git(self.clone, "rev-parse", "HEAD")
        self.assertEqual(self.tk("status")["revision"], ref)
        self.assertEqual(self.tk("check", "--type", "analysis")["revision"], ref)
        self.assertEqual(self.tk("preview", "--prompt")["folder"], str(self.clone))
        self.tk("connect", "~/Developer/Our team wiki")
        self.assertEqual(k.git(self.clone, "rev-parse", "HEAD"), ref)
        self.tk("disconnect")
        self.assertEqual(self.tk("status")["revision"], old)
        self.assertEqual(k.git(self.clone, "rev-parse", "HEAD"), ref)

    def test_existing_wiki_does_not_run_its_launcher_or_read_unpublished_work(self):
        wiki = clone_layout(self.home / "normal")
        k.dump(
            wiki / "standards/accepted/window.md",
            '+++\nversion=1\napplies_to=["analysis"]\n+++\n# Window\n\nUse TideClock.',
        )
        commit(wiki, "Publish test standard")
        k.git(wiki, "switch", "-qc", "draft")
        k.dump(wiki / "standards/accepted/window.md", "Unpublished")
        k.dump(wiki / "tk", "#!/bin/sh\ntouch BAD\n")
        (wiki / "tk").chmod(0o700)
        before = k.git(wiki, "status", "--porcelain")
        self.tk("connect", "normal")
        self.assertEqual(self.tk("status")["wiki"], str(wiki))
        self.assertEqual(len(self.tk("find", "TideClock")["results"]), 1)
        self.assertFalse((self.home / "BAD").exists())
        self.assertEqual(k.git(wiki, "status", "--porcelain"), before)
        self.assertEqual(k.git(wiki, "branch", "--show-current"), "draft")
        wiki.rename(self.home / "moved")
        self.assertIn("disconnect", self.tk("status", ok=False)["error"])
        self.tk("disconnect")
        self.assertEqual(self.tk("status")["wiki"], str(self.workspace))

    def test_nonempty_and_nested_directories_are_not_adopted(self):
        (self.clone / "notes.txt").write_text("my draft")
        self.tk("connect", str(self.clone), ok=False)
        self.assertEqual((self.clone / "notes.txt").read_text(), "my draft")
        self.assertFalse((self.clone / "knowledge.toml").exists())
        commit(self.clone, "A non-wiki repository")
        self.tk("connect", ".", cwd=self.clone, ok=False)
        self.assertEqual(self.tk("status")["wiki"], str(self.workspace))
        self.assertEqual(k.git(self.empty, "for-each-ref"), "")
        self.assertEqual(self.tk("connect", ".", cwd=self.workspace / "wiki")["wiki"], str(self.workspace))

    def test_empty_folder_can_become_a_local_wiki(self):
        folder = self.home / "My empty folder"
        folder.mkdir()
        self.tk("connect", str(folder))
        self.assertTrue((folder / ".git").is_dir())
        self.assertEqual(self.tk("status")["wiki"], str(folder))
        self.assertEqual(k.git(folder, "remote"), "")

    def test_an_existing_empty_clone_keeps_its_https_origin_pending(self):
        url = "https://code.example.test/group/wiki.git"
        k.git(self.clone, "remote", "set-url", "origin", url)
        self.assertEqual(self.tk("connect", ".", cwd=self.clone)["connection"], "pending")
        state = self.tk("status")
        self.assertEqual(state["wiki"], str(self.clone))
        self.assertEqual(state["repository"], url)
        self.assertEqual(state["connection"], "pending")
        self.assertEqual(k.git(self.clone, "remote", "get-url", "origin"), url)
        self.assertEqual(k.git(self.clone, "rev-list", "--count", "HEAD"), "1")
        self.assertEqual(k.git(self.clone, "status", "--porcelain"), "")

    def test_exact_folder_even_with_trailing_space(self):
        spaced = self.clone.with_name(self.clone.name + " ")
        k.git(self.home, "init", "-q", "-b", "main", spaced)
        self.tk("connect", ".", cwd=spaced)
        self.assertTrue((spaced / "knowledge.toml").is_file())
        self.assertFalse((self.clone / "knowledge.toml").exists())

    def test_adopted_default_clone_keeps_preparation_and_rejects_divergent_history(self):
        url = "https://gitlab.example.test/group/wiki.git"
        k.git(self.clone, "remote", "set-url", "origin", url)
        k.git(self.clone, "config", "url." + self.empty.as_uri() + ".insteadOf", url)
        self.tk("connect", str(self.clone))
        self.env["TK_READER_WORKSPACE"] = str(self.clone)
        self.assertEqual(self.tk("disconnect")["connection"], "pending")
        before = self.tk("status")
        self.assertEqual(before["connection"], "pending")
        other = clone_layout(self.home / "unrelated")
        k.git(other, "branch", "-m", "trunk")
        (other / "knowledge.toml").write_bytes((self.clone / "knowledge.toml").read_bytes())
        commit(other, "Unrelated first commit")
        k.git(other, "push", "-q", self.empty, "trunk")
        self.assertIn("different history", self.tk("connect", ok=False)["error"])
        self.assertEqual(self.tk("status")["revision"], before["revision"])
        self.assertEqual(self.tk("status")["connection"], "pending")
