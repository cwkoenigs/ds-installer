"""Exercise the author, CI and adoption gates against reviewed project snapshots."""

import tempfile
import unittest
from pathlib import Path

from test_operations import clone_layout, commit

import guide
import hub
import knowledge as k


class ProjectEvidence(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.root = clone_layout(base / "wiki")
        self.refs = ["north:docs/notes/close.md", "south:docs/notes/close.md"]
        self.north = base / "sources/north"
        self.south = base / "sources/south"
        for repo in (self.north, self.south):
            k.git(base, "init", "-qb", "main", str(repo))
            k.dump(repo / "docs/notes/close.md", f"# {repo.name} closeout\n\nCheck all batches.")
            commit(repo, "Independent observation")

    def merge(self, branch):
        hub.check_review(self.root, "main", branch)
        k.git(self.root, "merge", "--ff-only", branch)

    def suggest(self, key="cutoff"):
        return hub.suggest(key, "Batch cutoff", "Check all batches.", ["analysis"], self.refs, root=self.root)

    def test_fresh_proposal_pins_files_not_project_heads_and_adoption_survives_withdrawal(self):
        self.merge(hub.sync(self.root))
        self.merge(self.suggest())
        rule = k.rules(self.root, "main")["cutoff"]
        self.assertEqual(rule["source_blobs"], [
            k.git(repo, "rev-parse", "HEAD:docs/notes/close.md") for repo in (self.north, self.south)
        ])
        self.assertFalse(guide.review({"scaffold": "analysis"}, self.root)["accepted"])
        k.dump(self.north / "docs/notes/unrelated.md", "# Other work\n\nUnrelated.")
        commit(self.north, "Unrelated update")
        self.merge(hub.sync(self.root))
        self.merge(hub.propose("cutoff", self.root))
        (self.north / "docs/notes/close.md").unlink()
        commit(self.north, "Withdraw the finding")
        self.merge(hub.sync(self.root))
        self.assertEqual(guide.review({"scaffold": "analysis"}, self.root)["accepted"][0]["id"], "cutoff")
        with self.assertRaisesRegex(ValueError, "distinct primary"):
            self.suggest("different")

    def test_invalid_evidence_cannot_create_or_adopt_policy_even_without_blob_pins(self):
        self.merge(hub.sync(self.root))
        self.merge(self.suggest())
        root = self.root
        # A legacy proposal with path-only evidence must still pass the current eligibility check.
        page = root / "standards/proposed/cutoff.md"
        page.write_text("".join(line for line in page.read_text().splitlines(True)
                                if not line.startswith("source_blobs = ")))
        commit(root, "Legacy proposal format")
        for meta in ("expires: 2001-01-01", "expires: 2026-02-30", "status: historical", "status: retired",
                     "status: superseded", "status: withdrawn", "status: rejected", "status: deprecated",
                     "knowledge_key: shared-cutoff"):
            with self.subTest(meta=meta):
                k.dump(self.north / "docs/notes/close.md", f"---\n{meta}\n---\n# North closeout\n\nObserve.")
                if meta.startswith("knowledge_key"):
                    k.dump(self.north / "docs/notes/other.md", f"---\n{meta}\n---\n# Alternative\n\nDispute.")
                commit(self.north, "Update evidence")
                self.merge(hub.sync(root))
                with self.assertRaisesRegex(ValueError, "distinct primary"):
                    self.suggest("another")
                with self.assertRaisesRegex(ValueError, "no longer qualifies"):
                    hub.propose("cutoff", root)
        base = k.published(root)
        k.git(root, "switch", "-qc", "manual-adoption")
        (root / "standards/accepted").mkdir(exist_ok=True)
        page.rename(root / "standards/accepted/cutoff.md")
        commit(root, "Attempt adoption outside the helper")
        with self.assertRaisesRegex(ValueError, "insufficient evidence"):
            hub.check_review(root, base, "HEAD")

    def test_changed_content_at_same_path_invalidates_pending_proposal(self):
        self.merge(hub.sync(self.root))
        self.merge(self.suggest())
        k.dump(self.north / "docs/notes/close.md", "# North correction\n\nDo not check all batches.")
        commit(self.north, "Correct the original finding")
        self.merge(hub.sync(self.root))
        with self.assertRaisesRegex(ValueError, "no longer qualifies"):
            hub.propose("cutoff", self.root)
        self.assertTrue(self.suggest("new-review").startswith("proposal/"))
        base = k.published(self.root)
        k.git(self.root, "switch", "-qc", "stale-adoption")
        (self.root / "standards/accepted").mkdir(exist_ok=True)
        (self.root / "standards/proposed/cutoff.md").rename(self.root / "standards/accepted/cutoff.md")
        commit(self.root, "Try to adopt the stale proposal by hand")
        with self.assertRaisesRegex(ValueError, "insufficient evidence"):
            hub.check_review(self.root, base, "HEAD")

    def test_synthesis_cannot_hide_expired_primary_evidence(self):
        k.dump(self.north / "docs/notes/close.md", "---\nexpires: 2001-01-01\n---\n# North\n\nClose.")
        commit(self.north, "Historical observation")

        def editor(*_):
            return {
                "topics": [{"id": "both", "title": "Summary", "summary": "Both", "body": "Close.", "signals": {},
                            "sources": self.refs}],
                "remove": [],
                "proposals": [{"id": "cutoff", "title": "Cutoff", "rule": "Close.", "applies_to": ["analysis"],
                               "sources": self.refs}],
            }

        with self.assertRaisesRegex(ValueError, "distinct primary"):
            hub.sync(self.root, draft=editor)
        self.assertFalse(k.git(self.root, "branch", "--list", "curate/*"))
