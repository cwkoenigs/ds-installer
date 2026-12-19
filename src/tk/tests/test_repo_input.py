"""Temporary Git fixtures only: no host, credentials, or project checkout required."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_operations import commit

import repo_input
from knowledge import dump, git


class RepoInput(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.repo = self.base / "forecast"
        self.repo.mkdir()
        env = patch.dict(
            os.environ,
            HOME=str(self.base),
            GIT_CONFIG_GLOBAL=str(self.base / "gitconfig"),
            GIT_CONFIG_NOSYSTEM="1",
            GIT_ALLOW_PROTOCOL="file",
        )
        env.start()
        self.addCleanup(env.stop)
        git(self.repo, "init", "-qb", "main")
        dump(self.repo / "README.md", "Committed\n")
        commit(self.repo, "Initial documentation")
        self.first = git(self.repo, "rev-parse", "HEAD")

    def read(self):
        return repo_input.read(str(self.repo))

    def test_committed_default_only_and_no_writes(self):
        for name in (
            "docs/private/x.md",
            "docs/drafts/y.md",
            "docs/.hidden.md",
            "docs/CLAUDE.md",
            "docs/SKILL.md",
            "docs/nested/agents.md",
            "docs/image.png",
            "src/code.py",
            "other.md",
        ):
            dump(self.repo / name, "password = synthetic_secret_for_exclusions")
        (self.repo / "docs/link.md").symlink_to(self.base / "not-a-document")
        dump(self.repo / "docs/nested/notes.txt", "Notes\n")
        dump(self.repo / "docs/rules.rst", "Rules\n")
        commit(self.repo, "Example filters")
        default = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "switch", "-qc", "feature")
        dump(self.repo / "README.md", "Feature")
        commit(self.repo, "Unreviewed")
        dump(self.repo / "README.md", "Dirty")
        dump(self.repo / "docs/untracked.md", "Not committed")

        def tree():
            return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.repo.rglob("*") if p.is_file()}

        before = tree()
        result = self.read()
        self.assertEqual(tree(), before)
        self.assertEqual(
            result,
            {
                "name": "forecast",
                "branch": "main",
                "revision": default,
                "ignored": 8,
                "files": {
                    "README.md": b"Committed\n",
                    "docs/nested/notes.txt": b"Notes\n",
                    "docs/rules.rst": b"Rules\n",
                },
            },
        )

    def test_remote_head_wins_over_local_changes_and_replacements(self):
        git(self.repo, "update-ref", "refs/remotes/origin/stable", self.first)
        git(self.repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/stable")
        dump(self.repo / "README.md", "Not published")
        commit(self.repo, "Unpublished")
        git(self.repo, "replace", self.first, "HEAD")
        result = self.read()
        self.assertEqual((result["branch"], result["revision"]), ("stable", self.first))
        self.assertEqual(result["files"]["README.md"], b"Committed\n")

    def test_custom_or_ambiguous_default_and_invalid_checkout(self):
        git(self.repo, "branch", "-m", "release/stable")
        self.assertEqual(self.read()["branch"], "release/stable")
        git(self.repo, "branch", "feature")
        with self.assertRaisesRegex(ValueError, "default branch"):
            self.read()
        git(self.repo, "branch", "trunk")
        self.assertEqual(self.read()["branch"], "trunk")
        git(self.repo, "update-ref", "refs/remotes/origin/main", self.first)
        self.assertEqual(self.read()["branch"], "main")
        (self.base / "link").symlink_to(self.repo)
        for path in (self.base, self.base / "link", self.repo / ".git"):
            with self.assertRaises(ValueError):
                repo_input.read(str(path))

    def test_origin_without_symbolic_default_never_prefers_unpushed_local_main(self):
        git(self.repo, "update-ref", "refs/remotes/origin/stable", self.first)
        dump(self.repo / "README.md", "Unpublished")
        commit(self.repo, "Local only")
        self.assertEqual(self.read()["revision"], self.first)
        git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        with self.assertRaisesRegex(ValueError, "default branch"):
            self.read()

    def test_no_empty_inputs(self):
        dump(self.repo / "README.md", "")
        dump(self.repo / "docs/guide.md", "  \n")
        commit(self.repo, "Placeholders")
        with self.assertRaisesRegex(ValueError, "nonempty"):
            self.read()
        dump(self.repo / "docs/guide.md", "Text")
        commit(self.repo, "Write guide")
        self.assertEqual(self.read()["files"], {"docs/guide.md": b"Text"})

    def test_limits_and_untrusted_content(self):
        for name in ("MAX_DOCS", "MAX_TOTAL", "MAX_FILE"):
            with patch.object(repo_input, name, 0), self.assertRaisesRegex(ValueError, "250|512 KiB"):
                self.read()
        for payload in (b"password = do_not_log_this_secret", b"binary\0", b"bad byte \xff"):
            (self.repo / "README.md").write_bytes(payload)
            commit(self.repo, "Invalid document")
            with self.assertRaises(ValueError) as error:
                self.read()
            self.assertNotIn("do_not_log", str(error.exception))
        (self.repo / "README.md").unlink()
        commit(self.repo, "No documents")
        with self.assertRaisesRegex(ValueError, "No eligible"):
            self.read()

    def test_https_uses_one_shallow_bare_clone_and_cleans_up(self):
        url = "https://gitlab.example.invalid/group/nested/example.git"
        git(self.repo, "branch", "-m", "stable")
        dump(self.repo / "README.md", "Default")
        commit(self.repo, "Second revision")
        original = subprocess.run
        clones = []

        def offline(command, **kwargs):
            if "clone" in command:
                self.assertEqual(command[-2], url)
                self.assertEqual(kwargs["env"]["GIT_ALLOW_PROTOCOL"], "https")
                self.assertIn("http.followRedirects=false", command)
                for arg in ("--bare", "--depth=1", "--single-branch", "--no-tags", "--no-recurse-submodules"):
                    self.assertIn(arg, command)
                clones.append(Path(kwargs["cwd"]) / command[-1])
                command[-2] = self.repo.as_uri()
                kwargs["env"]["GIT_ALLOW_PROTOCOL"] = "file"
            else:
                self.assertEqual(kwargs["env"]["GIT_ALLOW_PROTOCOL"], "")
            return original(command, **kwargs)

        with patch.dict(os.environ, GIT_ALLOW_PROTOCOL="https"), patch("subprocess.run", side_effect=offline):
            result = repo_input.read(url.removesuffix(".git"))
        self.assertEqual(len(clones), 1)
        self.assertFalse(clones[0].exists())
        self.assertEqual((result["name"], result["branch"]), ("example", "stable"))
        self.assertEqual(result["files"], {"README.md": b"Default"})
        self.assertNotIn("gitlab", str(result))

    def test_rejects_credentials_rewrites_and_git_error_text(self):
        url = "https://github.com/org/forecast.git"
        for source in (
            "https://user:" + "SECRET@github.com/org/project",
            url + "?token=SECRET",
            "git@host:org/repo",
        ):
            with self.assertRaises(ValueError) as error:
                repo_input.read(source)
            self.assertNotIn("SECRET", str(error.exception))
        git(self.repo, "config", "--global", "url.https://other.invalid/.insteadOf", "https://github.com/")
        with self.assertRaisesRegex(ValueError, "rewrote"):
            repo_input.read(url)
        failure = subprocess.CalledProcessError(1, [url], stderr=b"SECRET")
        with patch("subprocess.run", side_effect=failure), self.assertRaises(ValueError) as error:
            repo_input.read(url)
        self.assertNotIn("SECRET", str(error.exception))
        self.assertNotIn("github.com", str(error.exception))
