"""The consistency check with a stand-in for the model: what is sent, what is kept, what is shown."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_operations import clone_layout, commit

import consistency
import drafting
import knowledge as k
import mirror
import work

FOLDER = "churn-model-0123456789ab"


def reply(request):
    """Answer each pass the way a model would, from the request it was sent."""
    if request.startswith(consistency.COMPARE):
        rows = json.loads(request[len(consistency.COMPARE) :])
        days = [r["id"] for r in rows if r["subject"] == "retraining schedule"]
        return json.dumps(
            {
                "findings": [
                    {"a": days[0], "b": days[1], "topic": "Retraining [schedule]", "why": "Monthly in one, weekly in the other."},
                    {"a": days[0], "b": days[0], "topic": "Same passage", "why": "x"},
                    {"a": 1, "b": 99, "topic": "No such statement", "why": "x"},
                ]
            }
        )
    if request.startswith(consistency.JUDGE):
        rows = json.loads(request[len(consistency.JUDGE) :])
        assert all("Runbook" in row["a"]["context"] + row["b"]["context"] for row in rows)
        return json.dumps({"verdicts": [{"id": row["id"], "disagree": True, "why": "Monthly here, weekly there."} for row in rows]})
    rows = json.loads(request[len(consistency.STATEMENTS) :])
    quotes = {"README.md": "retrained on the first of each month", "docs/runbook.md": "Retrain the model every Monday"}
    documents = []
    for row in rows:
        found = [
            {"subject": "Retraining schedule", "statement": "Stated schedule.", "quote": quotes[row["document"]]}
        ] if row["document"] in quotes else []
        found.append({"subject": "owner", "statement": "Invented.", "quote": "words that are not in any document"})
        documents.append({"source": row["source"], "status": "current", "statements": found})
    return "Here it is:\n```json\n" + json.dumps({"documents": documents}) + "\n```"


class Consistency(unittest.TestCase):
    def setUp(self):
        store = tempfile.TemporaryDirectory()
        self.addCleanup(store.cleanup)
        self.root = clone_layout(Path(store.name).resolve() / "wiki")
        shutil.copy2(k.CODE / ".gitignore", self.root)
        commit(self.root, "Ignore private inputs")
        work.prepare(self.root)
        self.repo = self.root / work.INPUT / FOLDER
        k.dump(self.repo / "README.md", "# Member churn model\n\nThe model is retrained on the first of each month.\n")
        k.dump(self.repo / "docs/runbook.md", "# Runbook\n\n## Steps\n\nRetrain the model every Monday.\n")
        k.dump(self.repo / "docs/adr/0001-boost.md", "# 1. Use gradient boosting\n\nStatus: Accepted\n")
        k.dump(self.repo / work.RECEIPT, {"kind": "repository", "revision": "b" * 40, "branch": "main", "files": {}})
        self.sent = []

        def invoke(name, executable, request, timeout=180):
            self.sent.append(request)
            return reply(request)

        for target, value in (("agents", lambda: {"claude": "/bin/claude"}), ("invoke", invoke)):
            patcher = patch.object(drafting, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_a_finding_is_two_passages_found_word_for_word(self):
        report = consistency.run(self.root)
        self.assertEqual(report["project"], "churn-model")
        self.assertEqual(len(report["documents"]), 3)
        # One request reads the documents, three compare the verified statements, three judge the pair.
        self.assertEqual(len(self.sent), 7)
        self.assertFalse(any("Invented." in request for request in self.sent[1:]))
        self.assertEqual(report["statements"], 2)
        self.assertEqual(len(report["findings"]), 1)
        found = report["findings"][0]
        self.assertEqual({found["a"]["rel"], found["b"]["rel"]}, {"README.md", "docs/runbook.md"})
        self.assertEqual({found["a"]["line"], found["b"]["line"]}, {3, 5})
        self.assertTrue(any("Left out 3 statements" in note for note in report["notes"]))
        saved = self.root / work.INPUT / consistency.CHECKS / f"{FOLDER}.json"
        self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
        self.assertFalse(report["published"])

    def test_the_report_is_a_page_of_the_project(self):
        before = mirror.stamp(self.root)
        consistency.run(self.root, "churn-model")
        self.assertNotEqual(mirror.stamp(self.root), before)
        docs = self.root.parent / "out"
        menu, _, problems = mirror.write(self.root, docs)
        self.assertFalse(problems)
        base = "project/churn-model"
        self.assertEqual(menu[0]["Member churn model"][1], {"Consistency report": f"{base}/consistency.md"})
        page = (docs / base / "consistency.md").read_text()
        self.assertIn("## 1. Retraining &#91;schedule&#93;", page)
        self.assertIn("[README.md, line 3](index.md#l3)", page)
        self.assertIn("[docs/runbook.md, line 5](docs/runbook.md#l5)", page)
        self.assertIn("> Retrain the model every Monday", page)
        self.assertIn("3 documents, 2 statements compared.", page)
        home = (docs / base / "index.md").read_text()
        self.assertIn("[Consistency report](consistency.md): 1 place where the documents disagree", home)
        self.assertLess(home.index("retrained on the first"), home.index("Consistency report"))

    def test_notes_carry_the_findings_into_the_checkout(self):
        import ingest
        import notes

        checkout = self.root.parent / "churn-model"
        (checkout / ".git").mkdir(parents=True)
        source = ingest.digest(("repository\0" + str(checkout)).encode())
        k.dump(self.repo / work.RECEIPT, {"kind": "repository", "revision": "b" * 40, "branch": "main", "files": {}, "source": source})
        consistency.run(self.root)
        result = notes.write(self.root, checkout)
        self.assertEqual(result["written"], ["docs/team-findings/README.md"])
        note = (checkout / "docs/team-findings/README.md").read_text()
        self.assertIn("## Documents that disagree with each other", note)
        self.assertIn("- `docs/runbook.md`, line 5\n\n    > Retrain the model every Monday", note)
        self.assertIn("main at bbbbbbbbbbbb", note)

    def test_a_changed_document_closes_its_findings(self):
        consistency.run(self.root)
        k.dump(self.repo / "docs/runbook.md", "# Runbook\n\n## Steps\n\nRetrain the model on the first of each month.\n")
        docs = self.root.parent / "out"
        mirror.write(self.root, docs)
        page = (docs / "project/churn-model/consistency.md").read_text()
        self.assertNotIn("## 1.", page)
        self.assertIn("The documents changed after this check.", page)
        self.assertIn("tk curate churn-model", page)
        self.assertIn("documents changed since", (docs / "project/churn-model/index.md").read_text())

    def test_a_document_named_like_the_report_keeps_its_own_page(self):
        k.dump(self.repo / "consistency.md", "# Our consistency rules\n\nText.\n")
        consistency.run(self.root)
        docs = self.root.parent / "out"
        mirror.write(self.root, docs)
        base = docs / "project/churn-model"
        self.assertIn("# Consistency report", (base / "consistency.md").read_text())
        self.assertIn("# Our consistency rules", (base / "consistency.md.md").read_text())

    def test_large_projects_are_read_in_parts_and_compared_together(self):
        with patch.object(consistency, "BATCH", 60):
            report = consistency.run(self.root)
        self.assertEqual(len(self.sent), 9)
        self.assertEqual(len(report["findings"]), 1)

    def test_a_split_verdict_goes_with_the_majority(self):
        real, answers = drafting.invoke, iter([True, False, True])

        def split(name, executable, request, timeout=180):
            if request.startswith(consistency.JUDGE):
                return json.dumps({"verdicts": [{"id": 1, "disagree": next(answers), "why": "x"}]})
            return real(name, executable, request, timeout)

        with patch.object(drafting, "invoke", split):
            self.assertEqual(len(consistency.run(self.root)["findings"]), 1)

    def test_a_second_run_keeps_every_finding_and_rereads_nothing(self):
        first = consistency.run(self.root)
        self.sent.clear()
        # This time the comparison finds nothing. The finding was settled, so it stays.
        quiet = lambda *a, **kw: self.sent.append(a[2]) or json.dumps({"findings": []})  # noqa: E731
        with patch.object(drafting, "invoke", quiet):
            second = consistency.run(self.root)
        self.assertEqual(len(self.sent), 3)
        self.assertTrue(all(request.startswith(consistency.COMPARE) for request in self.sent))
        self.assertEqual(second["findings"], first["findings"])
        self.assertEqual(second["statements"], first["statements"])

    def test_only_a_changed_document_is_read_again(self):
        consistency.run(self.root)
        self.sent.clear()
        k.dump(self.repo / "docs/adr/0001-boost.md", "# 1. Use gradient boosting\n\nStatus: Superseded\n")
        report = consistency.run(self.root)
        reads = [request for request in self.sent if request.startswith(consistency.STATEMENTS)]
        self.assertEqual(len(reads), 1)
        self.assertIn("Superseded", reads[0])
        self.assertNotIn("every Monday", reads[0])
        self.assertEqual(len(report["findings"]), 1)

    def test_a_pair_the_judge_rejects_is_not_a_finding_and_is_not_asked_again(self):
        real = drafting.invoke

        def strict(name, executable, request, timeout=180):
            if request.startswith(consistency.JUDGE):
                self.sent.append(request)
                return json.dumps({"verdicts": [{"id": 1, "disagree": False, "why": "Different models."}]})
            return real(name, executable, request, timeout)

        with patch.object(drafting, "invoke", strict):
            report = consistency.run(self.root)
        self.assertEqual(report["findings"], [])
        self.assertEqual(report["judged"], 1)
        self.sent.clear()
        consistency.run(self.root)
        self.assertFalse(any(request.startswith(consistency.JUDGE) for request in self.sent))
        self.assertEqual(consistency.load(self.root, FOLDER)["findings"], [])

    def test_new_judging_rules_judge_the_saved_pairs_again(self):
        consistency.run(self.root)
        self.sent.clear()
        quiet = lambda *a, **kw: self.sent.append(a[2]) or (  # noqa: E731
            json.dumps({"verdicts": [{"id": 1, "disagree": False, "why": "Now allowed."}]})
            if a[2].startswith(consistency.JUDGE)
            else json.dumps({"findings": []})
        )
        with patch.object(consistency, "RULES", consistency.RULES + 1), patch.object(drafting, "invoke", quiet):
            report = consistency.run(self.root)
        judged = [request for request in self.sent if request.startswith(consistency.JUDGE)]
        self.assertEqual(len(judged), 3)
        self.assertIn('"role": "project README"', judged[0])
        self.assertEqual(report["findings"], [])

    def test_an_edited_memory_is_forgotten_not_trusted(self):
        consistency.run(self.root)
        path = self.root / work.INPUT / consistency.CHECKS / f"{FOLDER}.memory.json"
        memory = json.loads(path.read_text())
        next(iter(memory["verdicts"].values()))["a"]["line"] = "<script>"
        k.dump(path, memory)
        self.sent.clear()
        report = consistency.run(self.root)
        # The edited verdict is dropped and its pair judged again; the documents are not reread.
        self.assertEqual(len(self.sent), 6)
        self.assertEqual(len(report["findings"]), 1)

    def test_nothing_is_saved_when_the_model_cannot_be_read(self):
        with patch.object(drafting, "invoke", lambda *a, **kw: "not json"), self.assertRaises(ValueError) as caught:
            consistency.run(self.root)
        self.assertIn("Nothing saved", str(caught.exception))
        self.assertFalse((self.root / work.INPUT / consistency.CHECKS).exists())
        self.assertIsNone(consistency.load(self.root, FOLDER))

    def test_secrets_other_wikis_and_unknown_projects_send_nothing(self):
        with self.assertRaises(ValueError):
            consistency.run(self.root, "another-project")
        k.dump(self.repo / "docs/keys.md", "# Keys\n\npassword = hunter2hunter2hunter2\n")
        with self.assertRaises(ValueError):
            consistency.run(self.root)
        self.assertFalse(self.sent)

    def test_an_edited_report_cannot_break_the_wiki(self):
        consistency.run(self.root)
        path = self.root / work.INPUT / consistency.CHECKS / f"{FOLDER}.json"
        report = json.loads(path.read_text())
        report["findings"][0]["a"]["line"] = "<script>"
        k.dump(path, report)
        self.assertIsNone(consistency.load(self.root, FOLDER))
        menu, _, problems = mirror.write(self.root, self.root.parent / "out")
        self.assertFalse(problems)
        self.assertEqual(len(menu[0]["Member churn model"]), 3)


if __name__ == "__main__":
    unittest.main()
