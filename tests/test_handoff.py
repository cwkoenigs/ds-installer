"""Mac handoff, using real local Git repositories instead of GitLab transport.

Run python3 -IB -m unittest discover -s tests. The installation test needs uv and
the usual package downloads (or an already populated uv cache).
"""

import json
import os
import pty
import select
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
PUBLIC = "https://github.com/cwkoenigs/ds-installer.git"
TARGET = "https://gitlab.example.invalid/division/team/ds-tools.git"
SSH = "git@lab.example.invalid:division/team/cli.git"


def transport(args):
    # No Git network access or user credentials, even if the selected address is wrong.
    env = dict(
        os.environ,
        GIT_ALLOW_PROTOCOL="file",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_TERMINAL_PROMPT="0",
    )
    home = Path.home()
    if args[0] in ("ls-remote", "push", "clone", "fetch"):
        with (home / "requests").open("a") as out:
            print(*args, file=out)
    real = [env["TEST_GIT"]]
    target = next((u for u in (TARGET, SSH) if u in args), None)
    if args[0] == "clone" and PUBLIC in args and "TEST_PUBLIC" in env:
        args[args.index(PUBLIC)] = Path(env["TEST_PUBLIC"]).as_uri()
        subprocess.run(real + args, env=env, check=True)
        subprocess.run(
            real + ["-C", args[-1], "remote", "set-url", "origin", PUBLIC], env=env, check=True
        )
        sys.exit(0)
    if target and args[0] in ("ls-remote", "push", "clone", "fetch"):
        if (home / "offline").exists() or (args[0] == "push" and (home / "denied").exists()):
            sys.exit(128)
        args[args.index(target)] = (home / "mirror.git").as_uri()
        if args[0] == "push" and (home / "lost-response").exists():
            subprocess.run(real + args, env=env, check=True)
            sys.exit(128)
        if args[0] == "clone":
            subprocess.run(real + args, env=env, check=True)
            subprocess.run(
                real + ["-C", args[-1], "remote", "set-url", "origin", target], env=env, check=True
            )
            sys.exit(0)
    os.execve(real[0], real + args, env)


class Handoff(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.area = self.home / "Work files"
        self.area.mkdir()
        self.repo = self.area / "tools clone"
        self.mirror = self.home / "mirror.git"
        self.bin = self.home / ".local/bin"
        self.bin.mkdir(parents=True)
        self.env = dict(
            HOME=str(self.home),
            PATH=str(self.bin) + ":/usr/bin:/bin:/usr/sbin:/sbin",
            TEST_GIT=shutil.which("git"),
            DS_INSTALL_ROOT=str(self.area),
            GIT_AUTHOR_NAME="QA",
            GIT_AUTHOR_EMAIL="test@example.invalid",
            GIT_COMMITTER_NAME="QA",
            GIT_COMMITTER_EMAIL="test@example.invalid",
            LANG="en_US.UTF-8",
        )
        for k in ("UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR", "UV_OFFLINE"):
            if k in os.environ:
                self.env[k] = os.environ[k]
        if shutil.which("uv"):
            (self.bin / "uv").symlink_to(shutil.which("uv"))
        shim = self.bin / "git"
        shim.write_text(
            f'#!/bin/sh\nexec "{sys.executable}" -IB "{Path(__file__).resolve()}" --git "$@"\n'
        )
        shim.chmod(0o700)
        self.repo.mkdir()
        for name in (
            "install.py",
            "install.sh",
            "update.py",
            "launch.sh",
            "handoff.py",
            "Team-Knowledge-Mac.zip",
            "Team-Knowledge-Mac.zip.sha256",
        ):
            shutil.copyfile(SOURCE / name, self.repo / name)
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.git("commit", "-qm", "Installer")
        self.commit = self.git("rev-parse", "HEAD")
        self.git("remote", "add", "origin", PUBLIC)
        self.git("update-ref", "refs/remotes/origin/main", self.commit)
        self.git("branch", "--set-upstream-to=origin/main")
        self.git("init", "-q", "--bare", "-b", "main", str(self.mirror))

    def cmd(self, *args, cwd=None, ok=True):
        result = subprocess.run(
            args,
            cwd=cwd or self.area,
            env=self.env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=100,
        )
        self.assertEqual(result.returncode == 0, ok, result.stdout[-1100:])
        self.assertNotIn("Traceback", result.stdout)
        return result.stdout.strip()

    def git(self, *args):
        return self.cmd("git", *args, cwd=self.repo)

    def preview(self, url=TARGET, ok=True):
        return self.cmd(sys.executable, "-IB", self.repo / "handoff.py", "--dry-run", url, ok=ok)

    def move(self, url=TARGET, answer="MOVE", ok=True):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        with subprocess.Popen(
            [sys.executable, "-IB", self.repo / "handoff.py", url],
            env=self.env,
            cwd=self.area,
            stdin=slave,
            stdout=slave,
            stderr=slave,
        ) as process:
            os.close(slave)
            output = b""
            sent = False
            end = time.monotonic() + 100
            try:
                while time.monotonic() < end:
                    if not select.select([master], [], [], 1)[0]:
                        if process.poll() is not None:
                            break
                        continue
                    try:
                        data = os.read(master, 4096)
                    except OSError:
                        break
                    if not data:
                        break
                    output += data
                    if not sent and b"Type MOVE" in output:
                        os.write(master, (answer + "\n").encode())
                        sent = True
                self.assertEqual(process.wait(timeout=4) == 0, ok, output.decode()[-1200:])
                self.assertTrue(sent, output)
            finally:
                if process.poll() is None:
                    process.kill()
        return output.decode()

    @unittest.skipUnless(shutil.which("uv"), "needs Mac installer dependencies")
    def test_bootstrap_adopts_custom_clone_once_and_keeps_it_on_update(self):
        self.env["TEST_PUBLIC"] = str(self.repo)
        wiki = self.area / "Operations wiki"
        self.cmd("git", "init", "-q", "-b", "trunk", wiki)
        remote = "git@lab.example.invalid:team/notes.git"
        self.cmd("git", "-C", wiki, "remote", "add", "origin", remote)
        setup = [sys.executable, "-IB", self.repo / "update.py", "setup"]
        self.cmd(*setup, wiki.name)
        state = json.loads(self.cmd("tk", "status", "--json"))
        self.assertEqual(state["wiki"], str(wiki))
        self.assertEqual(state["repository"], "https://lab.example.invalid/team/notes.git")
        self.assertEqual(state["branch"], "trunk")
        self.assertEqual(state["connection"], "pending")
        self.assertFalse((self.area / "team-knowledge").exists())
        self.assertFalse((wiki / "team-knowledge").exists())
        self.cmd(*setup, ".", cwd=wiki)
        self.assertEqual((self.home / "requests").read_text().count("clone -q"), 1)
        self.assertEqual(self.cmd("git", "-C", wiki, "remote", "get-url", "origin"), remote)
        with (self.repo / "launch.sh").open("a") as f:
            f.write("\n# updated runtime\n")
        self.git("commit", "-qam", "New release")
        self.cmd("tk", "update")
        self.assertEqual(json.loads(self.cmd("tk", "status", "--json")), state)
        self.assertFalse((self.area / "team-knowledge").exists())
        self.assertNotIn("push ", (self.home / "requests").read_text())

    @unittest.skipUnless(shutil.which("uv"), "needs Mac installer dependencies")
    def test_first_install_creates_requested_folder_but_never_takes_over_a_project(self):
        other = self.area / "Unrelated"
        other.mkdir()
        notes = other / "notes.txt"
        notes.write_text("Keep this.")
        command = ["sh", self.repo / "install.sh", "--wiki"]
        self.assertIn("tk ingest", self.cmd(*command, other.name, ok=False))
        self.assertEqual(notes.read_text(), "Keep this.")
        self.assertFalse((other / ".git").exists())
        self.cmd(*command, "New wiki")
        self.assertEqual(
            json.loads(self.cmd("tk", "status", "--json"))["wiki"], str(self.area / "New wiki")
        )
        self.assertFalse((self.area / "team-knowledge").exists())

    def test_preview_cancel_and_denied_push_preserve_origin(self):
        self.assertIn("preview only", self.preview())
        self.assertIn("cancelled", self.move(answer=""))
        (self.home / "denied").touch()
        self.assertIn("Push not confirmed", self.move(ok=False))
        self.assertEqual(self.git("remote", "get-url", "origin"), PUBLIC)
        self.assertFalse(self.git("-C", str(self.mirror), "for-each-ref"))

    def test_lost_response_does_not_repush(self):
        (self.home / "lost-response").touch()
        self.assertIn("Push not confirmed", self.move(ok=False))
        self.assertEqual(self.git("remote", "get-url", "origin"), PUBLIC)
        self.assertIn("already copied", self.preview())
        self.assertEqual(self.git("-C", str(self.mirror), "rev-parse", "main"), self.commit)
        self.assertEqual((self.home / "requests").read_text().count("push --no-follow-tags"), 1)

    def test_reject_unsafe_or_modified_checkout(self):
        for bad in (
            PUBLIC,
            "https://name:" + "not-for-logs@lab.invalid/group/tools",
            TARGET + "?key=not-for-logs",
            "file:///tmp/other",
            "git@host:team/team-knowledge.git",
        ):
            self.assertNotIn("not-for-logs", self.preview(bad, ok=False))
        self.git(
            "config", "url.https://other.invalid/.pushInsteadOf", "https://gitlab.example.invalid/"
        )
        self.assertIn("rewrote", self.preview(ok=False))
        self.git("config", "--unset", "url.https://other.invalid/.pushInsteadOf")
        self.git("config", "remote.origin.pushurl", PUBLIC)
        self.assertIn("push settings", self.preview(ok=False))
        self.git("config", "--unset", "remote.origin.pushurl")
        (self.repo / "notes.txt").write_text("Private")
        self.assertIn("clean", self.preview(ok=False))
        self.assertFalse((self.home / "requests").exists())

    def test_empty_wiki_and_existing_project_are_not_destinations(self):
        wiki = self.area / "team-knowledge"
        self.git("init", "-q", str(wiki))
        self.git(
            "-C",
            str(wiki),
            "remote",
            "add",
            "origin",
            "https://lab.example.invalid/division/team/cli.git",
        )
        self.assertIn("selected wiki", self.preview(SSH, ok=False))
        self.git("push", str(self.mirror), "HEAD:refs/heads/existing")
        self.assertIn("not empty", self.preview(ok=False))
        self.assertEqual(self.git("remote", "get-url", "origin"), PUBLIC)

    @unittest.skipUnless(shutil.which("uv"), "needs Mac installer dependencies")
    def test_workstation_and_teammate_use_gitlab_only(self):
        self.cmd("sh", self.repo / "install.sh")
        wiki = self.area / "team-knowledge"
        state = self.cmd("tk", "status", "--json")
        note = wiki / "work-documents/local.md"
        note.parent.mkdir(exist_ok=True)
        note.write_text("Never transfer")
        self.assertIn("ready", self.move(SSH))
        self.assertEqual(self.git("remote", "get-url", "origin"), SSH)
        self.assertEqual(self.git("remote", "get-url", "--push", "origin"), SSH)
        self.assertEqual(self.git("-C", str(self.mirror), "rev-parse", "HEAD"), self.commit)
        self.assertEqual(self.cmd("tk", "status", "--json"), state)
        self.assertEqual(note.read_text(), "Never transfer")
        self.assertIn("already copied", self.preview(SSH))
        self.assertIn(
            "already copied", self.cmd(sys.executable, "-IB", self.repo / "handoff.py", "--dry-run")
        )
        self.assertIn(
            "another update source",
            self.cmd("sh", self.repo / "install.sh", "--rollback", ok=False),
        )
        for tool in ("ck", "tk"):
            self.assertIn(SSH, self.cmd(tool, "where"))
        self.assertIn("Already up to date", self.cmd("tk", "update", cwd=wiki))
        current = self.area / "ds-work/current"
        before = current.resolve()
        with (self.repo / "launch.sh").open("a") as script:
            script.write("\n# team release 2\n")
        self.git("commit", "-qam", "Release two")
        self.git("push", str(self.mirror), "main")
        self.assertIn("Updated ck and tk", self.cmd("ck", "update", cwd=wiki))
        self.assertNotEqual(current.resolve(), before)
        self.assertIn("team release 2", (current / "tk").read_text())
        self.assertIn(SSH, self.cmd("tk", "where"))
        self.assertEqual(self.cmd("tk", "status", "--json"), state)
        self.assertEqual(note.read_text(), "Never transfer")
        (self.home / "offline").touch()
        self.assertIn("Cannot read", self.cmd("ck", "update", ok=False))
        self.assertNotIn("github.com", (self.home / "requests").read_text())
        self.assertIn(SSH, self.cmd("tk", "where"))
        (self.home / "offline").unlink()
        other = self.home / "Teammate"
        other.mkdir()
        self.cmd("git", "clone", "-q", SSH, "tools", cwd=other)
        self.cmd("sh", "tools/install.sh", "--local", cwd=other)
        self.assertIn(SSH, self.cmd(other / "ds-work/bin/tk", "where"))
        (other / "ds-work/current/update-source").unlink()
        self.assertIn(
            "Missing update source", self.cmd(other / "ds-work/bin/tk", "update", ok=False)
        )
        self.assertNotIn("github.com", (self.home / "requests").read_text())
        self.cmd("sh", "tools/install.sh", "--local", cwd=other)
        self.assertIn(SSH, self.cmd(other / "ds-work/bin/tk", "where"))
        self.assertEqual(
            json.loads(self.cmd(other / "ds-work/bin/tk", "status", "--json"))["wiki"],
            str(other / "team-knowledge"),
        )


if __name__ == "__main__":
    if sys.argv[1:2] == ["--git"]:
        transport(sys.argv[2:])
    else:
        unittest.main()
