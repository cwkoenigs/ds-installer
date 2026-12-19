"""Install the existing integration into disposable agent homes, never the developer's."""
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_operations import clone_layout

import knowledge as k
import team


class AgentInstall(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = clone_layout(self.base / "team's $(false) wiki")
        k.dump(self.root / "agent/SKILL.md", (k.ROOT / "agent/SKILL.md").read_text())
        self.home = self.base / "new teammate"
        self.codex = self.home / ".agents/skills/team-knowledge/SKILL.md"
        self.claude = self.base / "other claude/skills/team-knowledge/SKILL.md"
        self.enterContext(patch.dict(os.environ, HOME=str(self.home), CLAUDE_CONFIG_DIR=str(self.base / "other claude")))
        self.enterContext(patch.object(team, "ROOT", self.root))
        self.ds = self.base / "test kit" / "ds-preview"
        for binary in (self.ds, self.root / "tk"):
            k.dump(binary, f"#!{sys.executable}\nimport json, os, sys\nprint(json.dumps([sys.argv, os.getenv('DS_TK')]))\n")
            binary.chmod(0o700)

    def test_standalone_keeps_the_wiki_reader(self):
        team.install_agent()
        text = self.codex.read_text()
        self.assertEqual(text, self.claude.read_text())
        self.assertIn("new TYPE NAME", text)
        self.assertNotIn("{{", text)
        self.assertIn(shlex.quote(str(self.root / "tk")), text)

    def test_paired_launcher_survives_a_different_cwd_and_conflicting_environment(self):
        with patch.dict(os.environ, DS_TK=str(self.root / "tk")):
            team.install_agent(self.ds)
            team.install_agent(self.ds)
        text = self.codex.read_text()
        self.assertEqual(text, self.claude.read_text())
        self.assertIn("--knowledge-revision", text)
        self.assertNotIn("new TYPE NAME", text)
        self.assertNotIn("{{", text)
        launcher = next(part for part in text.split('`') if part.startswith('env DS_TK='))
        out = subprocess.check_output(["sh", "-c", launcher + " check"], cwd=self.base,
                                      env={**os.environ, "DS_TK": "/wrong/reader"})
        self.assertEqual(json.loads(out), [[str(self.ds), "--json", "check"], str(self.root / "tk")])

    def test_no_partial_install_or_untrusted_paths(self):
        for path in ("relative", "/missing/launcher", "/bad\npath"):
            with self.assertRaises(ValueError):
                team.install_agent(Path(path))
        self.assertFalse(self.codex.exists())
        k.dump(self.claude, "local edits")
        with self.assertRaises(ValueError):
            team.install_agent(self.ds)
        self.assertFalse(self.codex.exists())
        self.assertEqual(self.claude.read_text(), "local edits")

    def test_failed_second_agent_creation_does_not_leave_the_first(self):
        self.claude.parents[2].write_text("not a directory")
        with self.assertRaises(OSError):
            team.install_agent(self.ds)
        self.assertFalse(self.codex.exists())
        self.assertEqual(self.claude.parents[2].read_text(), "not a directory")

    def test_agent_install_refuses_project_relative_configuration(self):
        with patch.dict(os.environ, CLAUDE_CONFIG_DIR=".claude"), self.assertRaises(ValueError):
            team.install_agent(self.ds)
        self.assertFalse(self.codex.exists())

    def test_repin_requires_exact_generated_skill_and_explicit_request(self):
        for index, name in enumerate(("first home", "next team's home")):
            folder = self.base / name / "ds-work/current"
            folder.mkdir(parents=True)
            ds = folder / "ds-preview"
            ds.touch(mode=0o755)
            tk = folder / "tk"
            tk.touch(mode=0o755)
            with patch.dict(os.environ, DS_TK=str(tk)):
                if index:
                    with self.assertRaisesRegex(ValueError, "Different team skill"):
                        team.install_agent(ds)
                team.install_agent(ds, repin=True)
            self.assertIn(shlex.quote(str(ds)), self.codex.read_text())
            self.assertEqual(self.codex.read_bytes(), self.claude.read_bytes())
        self.claude.write_text(self.claude.read_text() + "custom")
        with patch.dict(os.environ, DS_TK=str(tk)), self.assertRaisesRegex(ValueError, "Different team skill"):
            team.install_agent(self.ds, repin=True)
        self.assertTrue(self.claude.read_text().endswith("custom"))
        self.assertIn(shlex.quote(str(ds)), self.codex.read_text())
