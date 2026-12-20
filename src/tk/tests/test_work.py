"""Work documents are not Git inputs, instructions or accepted standards."""

import shutil
import tempfile
import unittest
from pathlib import Path

from test_operations import clone_layout

import health
import knowledge as k
import library
import work


class WorkDraft(unittest.TestCase):
    def setUp(self):
        store = tempfile.TemporaryDirectory()
        self.addCleanup(store.cleanup)
        self.root = clone_layout(Path(store.name).resolve() / "wiki")
        work.prepare(self.root)
        self.source = self.root / work.INPUT / "private-internal-name.txt"
        self.source.write_text("A non-public raw phrase not in the summary.")
        self.ident = next(iter(work.inventory(self.root)[0]))
        self.draft = self.root / work.DRAFT / "handoff.md"
        self.draft.write_text(
            f"# Is the cutoff confirmed?\nKind: question\n\nAsk the owner. [{self.ident}: Operations notes, section 2]\n"
        )

    def test_only_references_after_separate_review(self):
        result = work.review(self.root)
        self.assertFalse(result["issues"])
        self.assertFalse(library.catalog(self.root, "main"))
        branch = work.stage(self.root, result["review"])
        self.assertEqual(k.git(self.root, "diff", "--name-only", "main", branch), "library/work-handoff.md")
        text = k.view(self.root, branch, "library/work-handoff.md")
        self.assertNotIn(self.source.name, text)
        self.assertNotIn("non-public raw", text)
        self.assertIn("Operations notes, section 2", text)
        entry = library.catalog(self.root, branch)["work-handoff"]
        self.assertEqual(entry["title"], "Is the cutoff confirmed?")
        self.assertEqual(entry["status"], "reference")
        self.assertFalse(k.rules(self.root, branch))
        self.assertFalse(library.catalog(self.root, "main"))
        k.git(self.root, "merge", "--ff-only", branch)
        self.assertEqual(work.stage(self.root, result["review"]), "No reference changes.")

    def test_a_project_readme_is_staged_as_its_home_with_its_drafted_pages(self):
        repo = self.root / work.INPUT / "churn-model-0123456789ab"
        k.dump(repo / "README.md", "# Member churn model\n\nScores members monthly.\n\n# Owners\n\nRetention.\n")
        k.dump(repo / "docs/adr/0001-boost.md", "# 1. Use gradient boosting\n\nStatus: Accepted\n")
        k.dump(repo / work.RECEIPT, {"kind": "repository", "revision": "b" * 40, "branch": "main"})
        adr = next(i for i, n in work.inventory(self.root)[0].items() if n.endswith("0001-boost.md"))
        (self.root / work.DRAFT / "decision-boosting.md").write_text(
            f"# Use gradient boosting\nKind: decision\n\nThe model uses boosting. [{adr}: Churn ADR 1, line 1]\n"
        )
        result = work.review(self.root)
        self.assertFalse(result["issues"])
        branch = work.stage(self.root, result["review"])
        refs = library.catalog(self.root, branch)
        home = refs["work-project-churn-model"]
        self.assertEqual((home["title"], home["kind"], home["project"], home["home"]),
                         ("Member churn model", "project", "churn-model", True))
        self.assertEqual((home["document"], home["revision"]), ("churn-model/README.md", "b" * 40))
        self.assertIn("Scores members monthly.", home["body"])
        self.assertIn("\n## Owners", "\n" + home["body"])
        self.assertNotIn("### Owners", home["body"])
        self.assertNotIn("# Member churn model", home["body"])
        self.assertEqual((home["ident"], home["line"]), (work.review(self.root)["projects"]["churn-model-0123456789ab"]["readme"], 3))
        doc = next(r for r in refs.values() if r["document"] == "churn-model/docs/adr/0001-boost.md")
        self.assertEqual((doc["ident"], doc["role"], doc["project"], doc["kind"]), (adr, "decision record", "churn-model", "document"))
        self.assertEqual(doc["title"], "Use gradient boosting")
        self.assertEqual(doc["line"], 3)
        self.assertIn("Status: Accepted", doc["body"])
        text, marks = library.mark_lines(doc["body"], doc["line"])
        self.assertEqual(marks, [3])
        self.assertIn('Status: Accepted <a id="l3"></a>', text)
        self.assertEqual(refs["work-decision-boosting"]["project"], "churn-model")
        self.assertNotIn("project", refs["work-handoff"])
        k.git(self.root, "merge", "--ff-only", branch)
        self.assertEqual(work.stage(self.root, result["review"]), "No reference changes.")

    def test_restage_requires_the_same_tree_not_just_the_same_parent(self):
        root = self.root
        token = work.review(root)["review"]
        branch = work.stage(root, token)
        original = k.git(root, "rev-parse", branch)
        self.assertEqual(work.stage(root, token), branch)
        self.assertEqual(k.git(root, "rev-parse", branch), original)
        k.git(root, "switch", "-q", branch)
        page = root / "library/work-handoff.md"
        page.write_text(page.read_text().replace("Ask the owner.", "The owner approved it."))
        k.git(root, "add", "--", "library/work-handoff.md")
        k.git(root, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
              "-c", "commit.gpgsign=false", "commit", "--amend", "--no-edit", "-q")
        amended = k.git(root, "rev-parse", branch)
        k.git(root, "switch", "-q", "main")
        with self.assertRaisesRegex(ValueError, "different contents"):
            work.stage(root, token)
        self.assertEqual(k.git(root, "rev-parse", branch), amended)
        self.assertFalse(library.catalog(root, "main"))
        k.git(root, "branch", "-m", branch, "manual-review")
        self.assertEqual(work.stage(root, token), branch)
        self.assertEqual(k.git(root, "rev-parse", branch + "^{tree}"),
                         k.git(root, "rev-parse", original + "^{tree}"))

    def test_changed_inputs_and_partial_updates_require_fresh_review(self):
        token = work.review(self.root)["review"]
        self.draft.write_text(self.draft.read_text().replace("Ask", "Consult"))
        with self.assertRaises(ValueError):
            work.stage(self.root, token)
        self.source.write_text("Correction")
        self.assertIn("changed or missing", work.review(self.root)["issues"][0])
        self.assertIsNone(work.review(self.root)["review"])
        self.assertFalse(k.git(self.root, "branch", "--list", "import/*"))

    def test_uncited_files_and_rejected_content_are_visible(self):
        folder = self.root / work.INPUT
        (folder / "unrelated.txt").write_text("Uncited material")
        (folder / "ignored.exe").write_text("not run")
        (folder / "link.txt").symlink_to(self.source)
        self.assertEqual(len(work.review(self.root)["uncited"]), 1)
        self.assertEqual(work.inventory(self.root)[1], ["ignored.exe", "link.txt"])
        bad = self.root / work.DRAFT / "problem.md"
        for content in (
            "Uncited claim.",
            "password: " + "x" * 23,
            "<script>bad()</script>",
            "Copied from /Users/example/secret.txt",
        ):
            bad.write_text("# Unsupported\nKind: project\n\n" + content)
            review = work.review(self.root)
            self.assertIsNone(review["review"])
            self.assertEqual(len(review["issues"]), 1)
            self.assertNotIn("x" * 23, str(review))
        bad.unlink()
        bad.symlink_to(self.source)
        self.assertIsNone(work.review(self.root)["review"])

    @unittest.skipUnless(shutil.which("zensical"), "needs the optional site renderer")
    def test_read_only_preview_checks_links_and_excludes_originals(self):
        shutil.copytree(k.ROOT / "web", self.root / "web")
        shutil.copyfile(k.ROOT / "WORK-SEED.md", self.root / "WORK-SEED.md")
        output = self.root / ".sites/work"
        stamp = work.stamp(self.root)
        work.build(self.root, output, stamp)
        self.assertTrue(health.valid(output, stamp, True))
        self.assertIn("../../sources/#" + self.ident.lower(), (output / "draft/handoff/index.html").read_text())
        self.assertNotIn("non-public raw", (output / "search.json").read_text())
        self.assertFalse((output / "static/site.js").exists())
        self.source.unlink()
        self.assertNotEqual(stamp, work.stamp(self.root))
        work.build(self.root, output, work.stamp(self.root))
        self.assertFalse((output / "draft/handoff").exists())
        self.assertIn("Needs correction", (output / "index.html").read_text())
