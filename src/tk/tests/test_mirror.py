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
            "# 1. Use gradient boosting\n\nStatus: Accepted\n\nSee [the runbook](../runbook.md#steps)"
            " and [owners](../../README.md#owners).\n",
        )
        k.dump(repo / "docs/runbook.md", "# Runbook\n\n```\n[not a link](../README.md)\n```\n")
        k.dump(repo / work.RECEIPT, {"kind": "repository", "revision": "b" * 40, "branch": "main", "files": {}})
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
        self.assertIn("[owners](../../index.md#l5)", adr)
        runbook = (self.docs / "project/churn-model/docs/runbook.md").read_text()
        self.assertNotIn("](../README.md)", runbook)
        self.assertNotIn("TKLINK", runbook)

    def test_links_between_documents_survive_in_every_form(self):
        repo = self.root / work.INPUT / "churn-model-0123456789ab"
        k.dump(repo / "docs/My Guide.md", "# Guide\n\n## Steps\n\nDo it.\n")
        k.dump(repo / "docs/spec.md", "# Spec in Markdown\n\nText.\n")
        k.dump(repo / "docs/spec.rst", "Spec in reST\n============\n\nTKL0E --8<-- x\n")
        k.dump(
            repo / "docs/links.md",
            "# Links\n\n## Local part\n\n[Here](#local-part) [gone](#nope) [guide](My%20Guide.md#steps)"
            " [stale](My%20Guide.md#nope) and [Runbook][rb] and [rb].\n\n"
            "Literal TKLINK0END and [unknown][nope].\n\n```\nTKLINK0END [guide](My%20Guide.md)\n```\n\n"
            "[rb]: runbook.md\n",
        )
        menu, _, problems = mirror.write(self.root, self.docs)
        self.assertFalse(problems)
        base = self.docs / "project/churn-model/docs"
        text = (base / "links.md").read_text()
        self.assertIn("[Here](#l3)", text)
        self.assertIn("## Local part <a id=\"l3\"></a>", text)
        self.assertIn(" gone ", text)
        self.assertIn("[guide](My%20Guide.md#l3)", text)
        self.assertIn("[stale](My%20Guide.md)", text)
        self.assertIn("[Runbook](runbook.md)", text)
        self.assertIn("[rb](runbook.md)", text)
        self.assertNotIn("&#91;rb&#93;:", text)
        self.assertEqual(text.count("TKLINK0END"), 2)
        self.assertIn("unknown", text)
        self.assertNotIn("](My%20Guide.md)\n```", text)
        self.assertIn("Spec in Markdown", (base / "spec.md").read_text())
        self.assertIn("============", (base / "spec.rst.md").read_text())
        self.assertNotIn("--8<--", (base / "spec.rst.md").read_text())
        flat = repr(menu)
        self.assertIn("docs/spec.md'", flat)
        self.assertIn("docs/spec.rst.md'", flat)

    def test_awkward_but_valid_markdown_keeps_working(self):
        repo = self.root / work.INPUT / "churn-model-0123456789ab"
        k.dump(repo / "README.md", "[g]: <docs/My Guide.md>\n\n# Project\n\n[Top](#project) [G][g] [V](docs/guide(v2).md)"
               " [A](<docs/My Guide.md> \"t\")\n\nName | Value\n--- | ---\na | b\n")
        k.dump(repo / "docs/My Guide.md", "# Guide\n")
        k.dump(repo / "docs/guide(v2).md", "# V2\n")
        k.dump(repo / "docs/guide.md", "# Guide file\n")
        k.dump(repo / "docs/guide/index.md", "# Guide folder\n")
        k.dump(repo / "docs/spec.md", "# A\n")
        k.dump(repo / "docs/spec.rst.md", "# B\n")
        k.dump(repo / "docs/spec.rst", "C\n=\n")
        _, _, problems = mirror.write(self.root, self.docs)
        self.assertFalse(problems)
        base = self.docs / "project/churn-model"
        home = (base / "index.md").read_text()
        self.assertIn('<a id="l3"></a>', home)
        self.assertIn("[Top](#l3)", home)
        self.assertIn("[G](docs/My%20Guide.md)", home)
        self.assertIn("[V](docs/guide%28v2%29.md)", home)
        self.assertIn("[A](docs/My%20Guide.md)", home)
        self.assertIn("\n--- | ---\n", home)
        paths = mirror.pages(["docs/guide.md", "docs/guide/index.md", "docs/spec.md", "docs/spec.rst.md", "docs/spec.rst"])
        self.assertEqual(len({p.lower() for p in paths.values()}), 5)
        self.assertNotEqual(paths["docs/guide/index.md"], "docs/guide/index.md")
        self.assertEqual(paths["docs/spec.rst"], "docs/spec.rst.2.md")
        self.assertIn("Guide file", (base / paths["docs/guide.md"]).read_text())
        self.assertIn("Guide folder", (base / paths["docs/guide/index.md"]).read_text())

    def test_code_blocks_and_underlined_headings(self):
        repo = self.root / work.INPUT / "churn-model-0123456789ab"
        k.dump(
            repo / "docs/runbook.md",
            "# Runbook\n\n````md\n```\n## Not a heading\n```\n````\n\n## Details\n\n[D](#details) [I](#installation)"
            " [N](#not-a-heading)\n\nInstallation\n------------\n\nSteps.\n",
        )
        mirror.write(self.root, self.docs)
        text = (self.docs / "project/churn-model/docs/runbook.md").read_text()
        self.assertIn("[D](#l9)", text)
        self.assertIn("[I](#l13)", text)
        self.assertIn('Installation <a id="l13"></a>\n------------', text)
        self.assertIn("\n## Not a heading\n", text)
        self.assertNotIn("[N](", text)

    def test_screening_does_not_move_code_block_edges(self):
        repo = self.root / work.INPUT / "churn-model-0123456789ab"
        k.dump(
            repo / "docs/runbook.md",
            "# Runbook\n\n~~~sh\n```not closing\n## In tilde block\n~~~\n\n```inline``` start of a line\n\n"
            "## After\n\n[A](#after) [F](#foo-1) [G](#foo-2)\n\n## Foo\n\n## Foo-1\n\n## Foo\n",
        )
        mirror.write(self.root, self.docs)
        text = (self.docs / "project/churn-model/docs/runbook.md").read_text()
        lines = text.split("\n")
        start = lines.index("````")
        self.assertEqual(lines[start + 3], "````")
        self.assertEqual(lines[start + 2], "## In tilde block")
        self.assertIn("&#96;&#96;&#96;inline", text)
        self.assertIn('## After <a id="l10"></a>', text)
        self.assertIn("[A](#l10)", text)
        self.assertIn("[F](#l16)", text)
        self.assertIn("[G](#l18)", text)
        self.assertEqual(mirror.code_lines(text.split("\n")).count("open"), 1)

    def test_emphasis_line_breaks_and_an_unclosed_block(self):
        repo = self.root / work.INPUT / "churn-model-0123456789ab"
        k.dump(
            repo / "README.md",
            "# Project\n\n[I](#installation) [S](#snake_case)\n\n## _Installation_\n\n## snake_case\n\n"
            "First line  \nSecond\\\nThird\n\n```sh\nnpm ci\n",
        )
        self.assertEqual(
            mirror.headings("## [Setup][guide]\n\n## The `__init__` method\n\n## [Odd][none]\n\n[guide]: docs/g.md\n", "a.md"),
            {"setup": "#l1", "the-__init__-method": "#l3", "oddnone": "#l5"},
        )
        mirror.write(self.root, self.docs)
        home = (self.docs / "project/churn-model/index.md").read_text()
        self.assertIn("[I](#l5)", home)
        self.assertIn("[S](#l7)", home)
        self.assertIn('First line <a id="l9"></a>  \n', home)
        self.assertIn('Second <a id="l10"></a>\\\n', home)
        self.assertIn("\n```\nnpm ci\n\n```\n\n---\n\n## Documents in this repository", home)

    @unittest.skipUnless(shutil.which("zensical"), "needs site renderer")
    def test_local_sites_are_private(self):
        sites = self.root / ".sites"
        sites.mkdir(mode=0o755, exist_ok=True)
        os.chmod(sites, 0o755)
        for name in ("record.md", "DEPLOY.md", "OPERATIONS.md", ".gitignore"):
            shutil.copy2(k.CODE / name, self.root / name)
        commit(self.root, "Add the wiki's own pages")
        code = "import sys; from pathlib import Path; import portal; portal.build(True, Path(sys.argv[1]), ref=sys.argv[2])"
        p = subprocess.run(
            [sys.executable, "-B", "-c", code, sites / "current", k.git(self.root, "rev-parse", "HEAD")],
            cwd=k.CODE, env={**os.environ, "TK_READER_WORKSPACE": str(self.root)},
            capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        self.assertEqual(sites.stat().st_mode & 0o777, 0o700)

    def test_a_saved_copy_edited_to_hold_a_secret_is_not_shown(self):
        repo = self.root / work.INPUT / "churn-model-0123456789ab"
        (repo / "docs/runbook.md").write_text("# Runbook\n\npassword = hunter2hunter2hunter2\n")
        menu, listing, problems = mirror.write(self.root, self.docs)
        self.assertEqual((menu, listing), ([], []))
        self.assertIn("churn-model", problems[0])
        self.assertIn("suspected secret", problems[0])
        self.assertNotIn("hunter2", problems[0])
        self.assertFalse((self.docs / "project/churn-model").exists())

    def test_snapshots_saved_for_another_wiki_are_not_shown(self):
        marker = self.root / work.INPUT / "churn-model-0123456789ab" / work.RECEIPT
        k.dump(marker, {"kind": "repository", "files": {}, "audience": "another-wiki"})
        menu, listing, problems = mirror.write(self.root, self.docs)
        self.assertEqual((menu, listing), ([], []))
        self.assertIn("belong to another wiki", problems[0])
        self.assertFalse((self.docs / "project").exists())

    def test_loose_documents_are_not_a_project(self):
        shutil.rmtree(self.root / work.INPUT / "churn-model-0123456789ab")
        (self.root / work.INPUT / "notes.md").write_text("# Notes\n")
        self.assertEqual(mirror.write(self.root, self.docs), ([], [], []))

    def test_the_stamp_changes_when_a_repository_is_refreshed(self):
        before = mirror.stamp(self.root)
        k.dump(self.root / work.INPUT / "other-0123456789ab" / work.RECEIPT, {"kind": "repository", "files": {}})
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
