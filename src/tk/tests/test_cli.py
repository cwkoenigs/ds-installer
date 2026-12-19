"""Exercise tk like a user or agent: distinct wiki, project and home directories."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_operations import clone_layout, commit

import creator
import hub
import knowledge as k
import library
import work


class EverydayCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.parent = Path(tmp.name).resolve()
        self.root = clone_layout(self.parent / "team knowledge")
        self.home = self.parent / "clean home"
        self.bin = self.home / ".local/bin"
        self.bin.mkdir(parents=True)
        (self.bin / "python3.12").symlink_to(sys.executable)
        self.env = {
            "HOME": str(self.home),
            "PATH": os.pathsep.join([str(self.bin), str(Path(shutil.which("git")).parent), "/usr/bin", "/bin"]),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_ALLOW_PROTOCOL": "file",
            "LANG": "en_US.UTF-8",
        }
        for file in [*k.ROOT.glob("*.py"), k.ROOT / "tk", k.ROOT / "WORK-SEED.md", k.ROOT / ".gitignore"]:
            shutil.copy2(file, self.root / file.name)
        shutil.copytree(k.ROOT / "templates", self.root / "templates")
        self.executable = self.root / "tk"
        self.project = self.parent / "sources" / "returns"
        self.project.mkdir(parents=True)
        k.git(self.project, "init", "-qb", "main")
        k.dump(self.project / "README.md", "# Returns\n\nUse a separate roster for missing locations.")
        commit(self.project, "First project")
        commit(self.root, "Add command and templates")

    def tk(self, *args, cwd=None, code=0):
        result = subprocess.run(
            [str(self.executable), *args, "--json"],
            cwd=cwd or self.root,
            check=False,
            env=self.env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=12,
        )
        self.assertEqual(result.returncode, code, (result.stdout, result.stderr))
        self.assertNotIn("Traceback", result.stderr)
        return json.loads(result.stdout)

    def test_color_and_readable_citations_keep_machine_output_plain(self):
        work.prepare(self.root)
        (self.root / work.INPUT / "weekly.txt").write_text("The cutoff is 07:30 Central.")
        ident = next(iter(work.inventory(self.root)[0]))
        (self.root / work.DRAFT / "cutoff.md").write_text(
            f"# What is the cutoff?\nKind: question\n\nIt is **07:30 Central**. [{ident}: Weekly, section 1]\n\n## Check first\n\nConfirm with Planning. [{ident}: Weekly, section 1]\n"
        )
        cmd = [str(self.executable), "find", "cutoff", "--draft", "--full"]

        def output(*args, **env):
            return subprocess.check_output([*cmd, *args], cwd=self.root, text=True, env={**self.env, **env})

        plain = output()
        self.assertNotIn("\033", plain)
        self.assertIn("07:30 Central", plain)
        self.assertNotIn("**", plain)
        self.assertNotIn("##", plain)
        self.assertNotIn(ident, plain)
        self.assertEqual(plain.count("Weekly / section 1"), 1)
        self.assertIn("open question", plain)
        ansi = output("--color", "always")
        self.assertIn("\033[", ansi)
        self.assertEqual(re.sub(r"\x1b\[[0-9;]*m", "", ansi), plain)
        dark = output("--color=always", COLORTERM="truecolor")
        self.assertIn("38;2;", dark)
        self.assertNotEqual(dark, output("--color=always", COLORTERM="truecolor", DS_THEME="light"))
        self.assertEqual(output("--color=never"), plain)
        machine = output("--color=always", "--json")
        self.assertNotIn("\033", machine)
        self.assertIn(ident, json.loads(machine)["results"][0]["body"])
        self.assertEqual(json.loads(machine), json.loads(output("--json")))

    def test_installed_command_uses_callers_project_and_reviewed_knowledge(self):
        self.tk("install")
        self.tk("install")
        self.executable = "tk"
        folder = self.project / "src"
        folder.mkdir()
        initial = self.tk("status", cwd=folder)
        self.assertEqual(initial["project"], str(self.project))
        self.assertEqual(initial["collection"]["state"], "Awaiting collection")
        args = (
            "record",
            "Silent stores",
            "--finding",
            "Use a stable sentinel for silent locations.",
            "--evidence",
            "Replay 42 failed.",
            "--limits",
            "Daily feeds only.",
        )
        trial = self.tk(*args, "--dry-run", cwd=folder)
        self.assertFalse(Path(trial["path"]).exists())
        start = k.git(self.project, "rev-parse", "HEAD")
        note = self.tk(*args, cwd=folder)
        self.assertEqual(Path(note["path"]), self.project / "docs/notes/silent-stores.md")
        self.assertEqual(Path(note["path"]).read_text(), trial["markdown"])
        self.assertEqual(start, k.git(self.project, "rev-parse", "HEAD"))
        self.assertFalse(k.git(self.project, "diff", "--cached", "--name-only"))
        self.assertIn("exists", self.tk(*args, cwd=folder, code=2)["error"])
        commit(self.project, "Publish source lesson")
        branch = hub.sync(self.root)
        self.assertFalse(self.tk("find", "sentinel", cwd=folder)["results"])
        k.git(self.root, "merge", "--ff-only", branch)
        self.assertEqual(self.tk("status", cwd=folder)["collection"]["state"], "Published")
        self.assertFalse((self.project / "standards.json").exists())
        info = self.tk("find", "sentinel", "--full", cwd=folder)
        self.assertEqual(info["revision"], k.published(self.root))
        self.assertEqual(info["results"][0]["authority"], "project evidence")
        self.assertIn("Replay 42 failed", info["results"][0]["body"])
        self.assertFalse(k.git(self.root, "status", "--porcelain"))

    def test_new_reader_can_use_existing_wiki_without_replacing_it(self):
        source = self.root
        k.git(source, "merge", "--ff-only", hub.sync(source))
        start = k.git(source, "rev-parse", "HEAD")
        (source / "work-documents").mkdir()
        doc = source / "work-documents" / "private.txt"
        doc.write_text("private draft")
        self.env["TK_READER_WORKSPACE"] = str(source)
        self.executable = k.ROOT / "tk"
        self.assertEqual(self.tk("status", cwd=self.project)["revision"], start)
        self.assertEqual(self.tk("status", cwd=self.project)["wiki"], str(source))
        self.assertTrue(self.tk("find", "roster", cwd=self.project)["results"])
        self.assertEqual(doc.read_text(), "private draft")
        self.assertEqual(k.git(source, "rev-parse", "HEAD"), start)

    def test_short_case_id_finds_only_the_reviewed_exact_identifier(self):
        for case in ("R-42", "R-420"):
            k.dump(self.project / f"docs/notes/{case.lower()}.md",
                   f"# Replay {case}\n\nReject ambiguous rows for {case}.")
        commit(self.project, "Add two distinct case reports")
        branch = hub.sync(self.root)
        self.assertEqual(self.tk("find", "R-42")["results"], [])
        k.git(self.root, "merge", "--ff-only", branch)
        hits = self.tk("find", "r-42", "--full")["results"]
        # The source directory can also match because it lists both file names.
        topics = [h for h in hits if h["path"].startswith("wiki/")]
        self.assertEqual([h["title"] for h in topics], ["Replay R-42"])
        self.assertIn("Reject ambiguous rows", topics[0]["body"])
        self.assertEqual(topics[0]["authority"], "project evidence")

    def test_project_publication_does_not_imply_note_publication(self):
        p = self.project
        k.git(self.root, "merge", "--ff-only", hub.sync(self.root))
        name = "docs/notes/roster.md"
        k.dump(p / name, "# Roster\n\nCheck expected sites.")
        k.dump(p / "docs/notes/private/internal.md", "Never enumerate me.")
        k.dump(p / "docs/notes/drafts/draft.md", "Private draft")
        k.dump(p / "docs/notes/test.csv", "not,knowledge")

        def check(state):
            before = k.git(p, "status", "--porcelain")
            report = self.tk("status", cwd=p)["collection"]
            self.assertEqual(report["notes"], {"local": [], "committed": [], "collected": [], state: [name]})
            self.assertNotIn("expected sites", str(report))
            self.assertNotIn("internal", str(report))
            self.assertEqual(before, k.git(p, "status", "--porcelain"))
            return report

        self.assertEqual(check("local")["state"], "Published")
        k.git(p, "add", name)
        check("local")
        commit(p, "Review the note")
        check("committed")
        review = hub.sync(self.root)
        check("committed")
        k.git(self.root, "merge", "--ff-only", review)
        check("collected")
        k.dump(p / "other.txt", "not a wiki document")
        commit(p, "Unrelated change")
        check("collected")
        k.dump(p / name, "# Roster\n\nChanged note.")
        check("local")
        commit(p, "Change a published note")
        check("committed")

    def test_collection_identity_is_not_a_project_name_or_an_unmerged_branch(self):
        p = self.project
        k.dump(p / "standards.json", {"scaffold": "analysis", "standards": {}, "project": "anything"})
        commit(p, "Add the project receipt")
        def check(folder):
            return self.tk("check", cwd=folder)["collection"]

        self.assertEqual(check(p)["state"], "Awaiting collection")
        branch = hub.sync(self.root)
        self.assertEqual(check(p)["state"], "Awaiting collection")
        k.git(self.root, "merge", "--ff-only", branch)
        self.assertEqual(check(p)["state"], "Published")
        self.assertEqual(check(p)["revision"], k.git(p, "rev-parse", "HEAD"))
        k.dump(p / "docs/notes/new.md", "# Changed")
        commit(p, "Move source ahead")
        self.assertEqual(check(p)["state"], "Published; local revision differs")
        other = self.parent / "unrelated" / p.name
        shutil.copytree(p, other)
        self.assertEqual(check(other)["state"], "Outside collection")
        self.assertNotIn("collection", self.tk("check", "--type", "analysis"))

    def test_project_creation_and_scoped_check_in_subdirectory(self):
        req = (
            "new",
            "ml-pipeline",
            "daily-plan",
            "--owner",
            "Analytics",
            "--purpose",
            "Estimate returns",
            "--provider",
            "gitlab",
        )
        preview = self.tk(*req)
        folder = Path(preview["folder"])
        self.assertEqual(folder, self.parent / "projects/daily-plan")
        self.assertFalse(folder.exists())
        self.assertIn(".gitlab-ci.yml", preview["files"])
        self.assertFalse(preview["created"])
        result = self.tk(*req, "--create")
        self.assertTrue(result["created"])
        self.assertEqual(k.git(folder, "remote"), "")
        self.assertEqual(self.tk("check", cwd=folder / "src")["changes"], [])
        k.dump(
            self.root / "standards/accepted/replay.md",
            '+++\nversion=1\napplies_to=["ml-pipeline"]\n+++\n# Replay\n\nKeep batch keys stable.\n',
        )
        commit(self.root, "Publish standard for test")
        current = self.tk("check", cwd=folder / "src")
        self.assertEqual(current["changes"][0]["change"], "New")
        self.assertFalse(self.tk("check", "--type", "analysis")["accepted"])
        self.assertEqual(self.tk("find", "batch")["results"][0]["authority"], "accepted standard")
        self.assertIn("already exists", self.tk(*req, "--create", code=2)["error"])
        self.assertIn("supply", self.tk("new", code=2)["error"])

    def test_installed_projects_use_launcher_folder_not_selected_wiki_or_cwd(self):
        projects = self.parent / "Work Mac" / "My Projects"
        self.env.update(TK_READER_WORKSPACE=str(self.root), DS_PROJECTS_DIR=str(projects))
        self.executable = k.CODE / "tk"
        req = ("new", "analysis", "daily-plan", "--owner", "Analytics", "--purpose", "Estimate returns")
        expected = projects / "daily-plan"
        preview = self.tk(*req, cwd=self.project)
        self.assertEqual(preview["folder"], str(expected))
        display = subprocess.check_output([self.executable, *req], cwd=self.project, env=self.env, text=True)
        # The terminal wraps long paths; JSON above preserves the exact spaces.
        self.assertIn("preview" + "".join(str(expected).split()), "".join(display.split()))
        self.assertFalse(projects.exists())
        result = self.tk(*req, "--create", cwd=self.project)
        self.assertEqual(result["folder"], str(expected))
        self.assertEqual(k.git(expected, "rev-parse", "HEAD"), result["commit"])
        self.assertEqual(self.tk("status", cwd=self.project)["project"], str(self.project))
        self.assertFalse((self.parent / "projects").exists())
        self.env["DS_PROJECTS_DIR"] = "relative"
        self.assertIn("absolute", self.tk(*req, cwd=self.project, code=2)["error"])

    def test_web_preview_pins_project_folder_even_when_files_are_identical(self):
        projects = self.parent / "My Projects"
        other = self.parent / "Other Projects"
        data = dict(type="analysis", name="daily-plan", owner="Analytics", purpose="Estimate returns")
        with (
            patch.object(creator, "ROOT", self.root),
            patch.object(creator, "config", lambda: k.config(self.root)),
            patch.dict(os.environ, DS_PROJECTS_DIR=str(projects)),
        ):
            self.assertEqual(creator.catalog()["folder"], str(projects))
            preview = creator.plan(data)
            self.assertEqual(preview["folder"], str(projects / data["name"]))
            with patch.dict(os.environ, DS_PROJECTS_DIR=str(other)):
                self.assertEqual(creator.plan(data)["files"], preview["files"])
                with self.assertRaisesRegex(ValueError, "Preview again"):
                    creator.create_project(dict(data, digest=preview["digest"]))
            self.assertFalse(other.exists())
            result = creator.create_project(dict(data, digest=preview["digest"]))
            self.assertEqual(result["folder"], preview["folder"])
            self.assertEqual(creator.catalog()["projects"], [data["name"]])
            self.assertEqual(creator.inspect_project(data["name"])["folder"], preview["folder"])

    def test_nested_and_non_git_projects_do_not_borrow_receipts_or_write_upward(self):
        k.dump(self.project / "standards.json", {"scaffold": "analysis", "standards": {}})
        for base in (self.parent, self.project):
            child = base / "inner"
            folder = child / "src"
            folder.mkdir(parents=True)
            k.dump(child / "pyproject.toml", '[project]\nname="inner"\n')
            self.assertIn("no project receipt", self.tk("check", cwd=folder, code=2)["error"])
            k.dump(child / "standards.json", {"scaffold": "ml-pipeline", "standards": {}})
            self.assertEqual(self.tk("check", cwd=folder)["type"], "ml-pipeline")
            self.assertEqual(self.tk("status", cwd=folder)["project"], str(child))
        note = self.tk("record", "Child note", "--finding", "Local fact", "--evidence", "Replay", cwd=folder)
        self.assertEqual(Path(note["path"]), child / "docs/notes/child-note.md")
        self.assertFalse((self.project / "docs/notes/child-note.md").exists())

    def test_drafts_never_leak_into_published_find(self):
        work.prepare(self.root)
        self.assertIn("WORK-SEED.md", self.tk("preview", "--prompt")["prompt"])
        self.assertIn(str(self.root), self.tk("preview", "--prompt", cwd=self.project)["prompt"])
        self.assertIsNone(self.tk("preview", "--check", code=1)["review"])
        doc = self.root / work.INPUT / "guide.txt"
        doc.write_text("Keep the original delivery reference.")
        key = next(iter(work.inventory(self.root)[0]))
        k.dump(
            self.root / work.DRAFT / "delivery.md",
            f"# Returns\nKind: practice\n\nPreserve delivery reference. [{key}: Guide, section 2]\n",
        )
        self.assertTrue(self.tk("preview", "--check")["review"])
        self.assertEqual(self.tk("find", "delivery", "--draft")["results"][0]["authority"], "unpublished draft")
        self.assertFalse(self.tk("find", "delivery")["results"])
        doc.write_text("Updated")
        self.assertTrue(self.tk("find", "delivery", "--draft", code=1)["issues"])

    def test_reference_is_not_team_policy_and_history_is_not_recommended(self):
        for name, state in (("current", "accepted"), ("old", "retired")):
            k.dump(
                self.root / f"library/{name}.md",
                library.render_reference(
                    "book",
                    name + ".md",
                    "c" * 40,
                    f"---\nstatus: {state}\n---\n# Batch names\n\nKeep replay IDs stable.",
                ),
            )
        commit(self.root, "Add handbook")
        info = self.tk("find", "replay")
        self.assertEqual(len(info["results"]), 1)
        row = info["results"][0]
        self.assertEqual(row["authority"], "reference")
        self.assertEqual(row["source_status"], "accepted")
        self.assertFalse(self.tk("check", "--type", "analysis")["accepted"])

    def test_safe_failures(self):
        args = ("record", "Lesson", "--finding", "A change", "--evidence", "A test")
        self.assertIn("not the wiki", self.tk(*args, code=2)["error"])
        (self.project / "docs").symlink_to(self.root)
        self.assertIn("linked path", self.tk(*args, cwd=self.project, code=2)["error"])
        self.assertFalse((self.root / "notes").exists())
        self.assertIn(
            "suspected secret",
            self.tk(*args, "--limits", "password: " + ("x" * 25), cwd=self.project, code=2)["error"],
        )
        self.assertIn("error", self.tk("check", cwd=self.project, code=2))
        self.assertIn("error", self.tk("find", code=2))
        link = self.bin / "tk"
        link.write_text("another tool")
        self.assertIn("another tk", self.tk("install", code=2)["error"])
        self.assertEqual(link.read_text(), "another tool")
