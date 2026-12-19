"""Source links must add context, not authority, executable input or unchecked paths."""

import unittest
from unittest.mock import patch

import guide
import sources
from knowledge import source_link


class Discovery(unittest.TestCase):
    def setUp(self):
        self.docs = {
            "docs/wiki.md": """# Demand forecast

## Running the baseline

Pass [fit](../src/report/train.py) an inclusive date window.
Rows outside it are ignored.

See [regression tests](../tests/test_pipeline.py).

## Team knowledge

Do not index this generated footer.
"""
        }
        self.tree = {"docs/wiki.md": "d", "src/report/train.py": "f", "tests/test_pipeline.py": "g"}

    def test_find_the_original_with_no_topic_keyword_match(self):
        trail = sources.project_evidence(self.docs, self.tree)
        repo = "example/demand-forecast"
        project = {
            "branch": "main",
            "commit": "a" * 40,
            "source": "https://github.com/" + repo,
            "provider": "github",
            "files": {"docs/wiki.md": "d"},
            "evidence": trail,
        }
        data = {"projects": {repo: project}, "topics": {}}
        with (
            patch.object(guide.library, "catalog", return_value={}),
            patch.object(guide, "read", return_value=data),
            patch.object(guide, "rules", return_value={}),
        ):
            result = guide.guidance(None, "a" * 40, "ml-pipeline", "Which rows outside our date window count?")
        report = "\n".join(guide.report(result))
        self.assertIn("Rows outside it are ignored.", report)
        self.assertNotIn("generated footer", report)
        self.assertFalse(result["accepted"])
        for name in self.tree:
            self.assertIn(source_link(repo + ":" + name, data["projects"]), report)

    def test_only_tracked_and_safe_documented_paths(self):
        docs = {
            "docs/wiki.md": "# Guide\n\nSee [code](../src/report/train.py), [external](https://other.invalid/x), [missing](../tests/no.py), [escape](../../src/report/train.py), [private](../src/private/keys.py), [dot](../src/.draft/x.py), [secret](../.env), [asset](../src/key.pem)."
        }
        tree = dict(
            self.tree, **{"src/private/keys.py": "1", "src/.draft/x.py": "2", ".env": "3", "src/key.pem": "4"}
        )
        trail = sources.project_evidence(docs, tree)
        self.assertEqual(trail["targets"], {"src/report/train.py": "f"})

    def test_overview_uses_only_the_readme_introduction(self):
        docs = {"README.md": "---\nowner: Revenue Ops\n---\n# Title\n\n"
                "Resolve late invoices.\nKeep totals in cents.\n\n## Example\nOwner: Wrong team"}
        self.assertEqual(sources.project_evidence(docs, {})["overview"],
                         {"summary": "Resolve late invoices. Keep totals in cents.", "owner": "Revenue Ops"})
        docs = {"README.md": "# Project\n\n## Usage\n\nOwner: Not the owner"}
        self.assertEqual(sources.project_evidence(docs, {})["overview"], {})
        self.assertEqual(sources.project_evidence({}, {})["overview"], {})
        sample = {"README.md": "# Service\n\nHandle replays.\n## Example\nOwner: Wrong team"}
        self.assertEqual(sources.project_evidence(sample, {})["overview"], {"summary": "Handle replays."})

    def test_no_generated_instructions_as_evidence(self):
        trail = sources.project_evidence(
            {
                "docs/wiki.md": "# New starter\n\n## Next task\n\nReplace the example.\n\n## Team knowledge\n\nDo not copy links."
            },
            self.tree,
        )
        self.assertNotIn("Replace the example", str(trail))
        self.assertNotIn("Do not copy", str(trail))
