import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import knowledge as k
import mirror
import work
from test_operations import clone_layout, commit


class Mirror(unittest.TestCase):
    def setUp(self):
        store = tempfile.TemporaryDirectory()
        self.addCleanup(store.cleanup)
        self.root = clone_layout(Path(store.name).resolve() / "wiki")
        work.prepare(self.root)
        repo = self.root / work.INPUT / "churn-model-0123456789ab"
        k.dump(
            repo / "README.md",
            "# Member churn model\n\nScores members monthly. See [the boosting decision](docs/adr/0001-boost.md)"
            " and [the site](https://example.com/x).\n\n# Owners\n\nRetention. <script>x</script>\n",
        )
        k.dump(
            repo / "docs/adr/0001-boost.md",
            "# 1. Use gradient boosting\n\nStatus: Accepted\n\nSee [the runbook](../runbook.md#steps).\n",
        )
        k.dump(repo / "docs/runbook.md", "# Runbook\n\n```\n[not a link](../README.md)\n```\n")
        k.dump(repo / work.RECEIPT, {"kind": "repository", "revision": "b" * 40, "branch": "main"})
        self.docs = self.root.parent / "out"

    def test_a_project_is_its_readme_then_its_documents(self):
        menu, listing, problems = mirror.write(self.root, self.docs)
        self.assertFalse(problems)
        base = "project/churn-model"
        self.assertEqual(
            menu,
            [{"Member churn model": [
                {"README": base + "/index.md"},
                {"Runbook": base + "/docs/runbook.md"},
                {"Decision records": [{"Use gradient boosting": base + "/docs/adr/0001-boost.md"}]},
            ]}],
        )
        self.assertIn("README and 2 documents", listing[0])
        home = (self.docs / base / "index.md").read_text()
        self.assertIn("# Member churn model", home)
        self.assertEqual(home.count("# Member churn model"), 1)
        self.assertIn("main at bbbbbbbbbbbb · README.md", home)
        self.assertIn("Scores members monthly.", home)
        # The README's own link to a document it ships with still works; other links are plain text.
        self.assertIn("[the boosting decision](docs/adr/0001-boost.md)", home)
        self.assertNotIn("example.com", home)
        self.assertNotIn("<script>", home)
        self.assertIn("\n## Owners", home)
        self.assertIn("## Documents in this repository", home)
        self.assertIn("### Decision records", home)

    def test_documents_keep_their_place_and_links(self):
        mirror.write(self.root, self.docs)
        adr = (self.docs / "project/churn-model/docs/adr/0001-boost.md").read_text()
        self.assertIn("# Use gradient boosting", adr)
        self.assertIn("[Member churn model](../../index.md)", adr)
        self.assertIn('Status: Accepted <a id="l3"></a>', adr)
        self.assertIn("[the runbook](../runbook.md)", adr)
        runbook = (self.docs / "project/churn-model/docs/runbook.md").read_text()
        self.assertNotIn("](../README.md)", runbook)
        self.assertNotIn("TKLINK", runbook)

    def test_loose_documents_are_not_a_project(self):
        shutil.rmtree(self.root / work.INPUT / "churn-model-0123456789ab")
        (self.root / work.INPUT / "notes.md").write_text("# Notes\n")
        self.assertEqual(mirror.write(self.root, self.docs), ([], [], []))

    def test_the_stamp_changes_when_a_repository_is_refreshed(self):
        before = mirror.stamp(self.root)
        k.dump(self.root / work.INPUT / "other-0123456789ab" / work.RECEIPT, {"kind": "repository"})
        self.assertNotEqual(before, mirror.stamp(self.root))

    @unittest.skipUnless(shutil.which("zensical"), "needs site renderer")
    def test_tk_open_shows_the_project(self):
        site = self.root.parent / "site"
        for name in ("record.md", "DEPLOY.md", "OPERATIONS.md", ".gitignore"):
            shutil.copy2(k.CODE / name, self.root / name)
        commit(self.root, "Add the wiki's own pages")
        code = "import sys; from pathlib import Path; import portal; portal.build(True, Path(sys.argv[1]), ref=sys.argv[2])"
        p = subprocess.run(
            [sys.executable, "-B", "-c", code, site, k.git(self.root, "rev-parse", "HEAD")],
            cwd=k.CODE, env={**os.environ, "TK_READER_WORKSPACE": str(self.root)},
            capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        home = (site / "index.html").read_text()
        self.assertIn("project/churn-model/", home)
        page = (site / "project/churn-model/index.html").read_text()
        self.assertIn("Scores members monthly.", page)
        self.assertIn('href="docs/adr/0001-boost/"', page)
        self.assertTrue((site / "project/churn-model/docs/adr/0001-boost/index.html").is_file())


if __name__ == "__main__":
    unittest.main()
