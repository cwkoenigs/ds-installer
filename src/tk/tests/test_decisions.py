"""Applied decisions with a stand-in for the model: what is sent, how drift is counted, what is shown."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_operations import clone_layout, commit

import decisions
import drafting
import knowledge as k
import mirror
import work

TRUNK = "We decided to keep one main branch and merge small changes daily."
FLOW = "We decided to use a develop branch and cut release branches from it."
VAULT = "We decided that every secret lives in the team vault."
DOTENV = "We decided that every secret lives in a local env file."
TOPICS = {"branching": "branching model", "secrets": "where secrets are kept", "tags": "branching model"}


def reply(request):
    """Answer each pass the way a model would, from the request it was sent."""
    if request.startswith(decisions.GROUP):
        data = json.loads(request[len(decisions.GROUP) :])
        topics = []
        for name in sorted({d["topic"] for d in data["decisions"]}):
            rows = [d for d in data["decisions"] if d["topic"] == name]
            clause = data["clauses"][0]["id"] if data["clauses"] and "secrets" in name else None
            topics.append({"topic": name.capitalize(), "decisions": [d["id"] for d in rows] + [rows[0]["id"], 999], "clause": clause})
        return json.dumps({"topics": topics + [{"topic": "Reused", "decisions": [1], "clause": "no-such-clause"}]})
    if request.startswith(decisions.JUDGE):
        verdicts = []
        for row in json.loads(request[len(decisions.JUDGE) :]):
            a, b = row["a"], row["b"]
            assert all("clause" in side or "Status: Accepted" in side["context"] for side in (a, b))
            if "clause" in b:
                answer = "same" if "vault" in a["decision"] else "different"
            elif "tag" in a["decision"] + b["decision"]:
                answer = "unrelated"
            else:
                answer = "same" if a["decision"] == b["decision"] else "different"
            verdicts.append({"id": row["id"], "answer": answer, "why": "Compared."})
        return json.dumps({"verdicts": verdicts})
    documents = []
    for row in json.loads(request[len(decisions.DECIDED) :]):
        line = next(x for x in row["text"].split("\n") if x.startswith("We "))
        found = [
            {"topic": TOPICS.get(row["document"].split("-")[-1][:-3], "something else"), "decision": line, "quote": " ".join(line.split()[:7])},
            {"topic": "invented", "decision": "Not in the record.", "quote": "words that are not in any record"},
        ]
        status = "superseded" if "Superseded by" in row["text"] else "current"
        documents.append({"source": row["source"], "status": status, "decisions": found})
    return "```json\n" + json.dumps({"documents": documents}) + "\n```"


class Decisions(unittest.TestCase):
    def setUp(self):
        store = tempfile.TemporaryDirectory()
        self.addCleanup(store.cleanup)
        self.root = clone_layout(Path(store.name).resolve() / "wiki")
        shutil.copy2(k.CODE / ".gitignore", self.root)
        commit(self.root, "Ignore private inputs")
        work.prepare(self.root)
        self.sent = []

        def invoke(name, executable, request, timeout=180):
            self.sent.append(request)
            return reply(request)

        for target, value in (("agents", lambda: {"claude": "/bin/claude"}), ("invoke", invoke)):
            patcher = patch.object(drafting, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def project(self, name, **records):
        repo = self.root / work.INPUT / f"{name}-0123456789ab"
        k.dump(repo / "README.md", f"# {name.capitalize()} project\n\nWhat it does.\n")
        k.dump(repo / work.RECEIPT, {"kind": "repository", "revision": "b" * 40, "branch": "main", "files": {}})
        for n, (stem, line) in enumerate(records.items(), 1):
            k.dump(repo / f"docs/adr/000{n}-{stem}.md", f"# {n}. About {stem}\n\nStatus: Accepted\n\n{line}\n")
        return repo

    def standard(self):
        k.dump(
            self.root / "standards/accepted/secrets-in-vault.md",
            '+++\nversion = 1\napplies_to = ["*"]\nsources = []\n+++\n\n# Keep secrets in the vault\n\nEvery secret lives in the team vault, never in a file.\n',
        )
        commit(self.root, "Accept a standard")

    def four(self):
        for name in ("alpha", "beta", "gamma"):
            self.project(name, branching=TRUNK)
        return self.project("delta", branching=FLOW, tags="We decided to tag every release with its date.")

    def drift(self, report):
        return {(report["projects"][row["folder"]], topic["topic"], *row["drift"]) for topic in report["topics"] for row in topic["rows"] if row["drift"]}

    def test_a_project_drifts_from_what_most_of_three_or_more_decided(self):
        self.four()
        report = decisions.run(self.root)
        # One request reads each project's records, one groups them, three judge the pairs.
        self.assertEqual(len(self.sent), 8)
        self.assertEqual(sum(r.startswith(decisions.DECIDED) for r in self.sent), 4)
        self.assertFalse(any("Not in the record." in r for r in self.sent if not r.startswith(decisions.DECIDED)))
        self.assertEqual(self.drift(report), {("delta", "Branching model", "majority")})
        topic = report["topics"][0]
        self.assertEqual([row["answers"] for row in topic["rows"]].count([topic["norm"]]), 3)
        # The release tag answers another question, so it is not on the topic.
        self.assertEqual([d["decision"] for d in report["alone"]], ["We decided to tag every release with its date."])
        self.assertEqual(decisions.path(self.root).stat().st_mode & 0o777, 0o600)
        self.assertFalse(report["published"])

    def test_two_projects_that_differ_name_no_one(self):
        self.project("alpha", branching=TRUNK)
        self.project("beta", branching=FLOW)
        report = decisions.run(self.root)
        self.assertEqual(self.drift(report), set())
        self.assertIsNone(report["topics"][0]["norm"])
        docs = self.root.parent / "out"
        mirror.write(self.root, docs)
        page = (docs / decisions.PAGE).read_text()
        self.assertIn("The projects differ.", page)
        self.assertIn("No drift found.", page)

    def test_an_even_split_names_no_one(self):
        for name, line in (("alpha", TRUNK), ("beta", TRUNK), ("gamma", FLOW), ("delta", FLOW)):
            self.project(name, branching=line)
        self.assertEqual(self.drift(decisions.run(self.root)), set())

    def test_a_decision_that_departs_from_an_accepted_standard_is_drift(self):
        self.standard()
        self.project("alpha", secrets=VAULT)
        self.project("beta", secrets=DOTENV)
        report = decisions.run(self.root)
        self.assertEqual(self.drift(report), {("beta", "Where secrets are kept", "clause")})
        self.assertEqual(report["topics"][0]["clause"], "secrets-in-vault")
        docs = self.root.parent / "out"
        mirror.write(self.root, docs)
        page = (docs / decisions.PAGE).read_text()
        self.assertIn("- **Beta project** on [Where secrets are kept](#1): differs from standard [secrets-in-vault](standards/secrets-in-vault.md)", page)
        self.assertIn("Every secret lives in the team vault, never in a file.", page)

    def test_one_project_is_compared_with_a_standard(self):
        self.standard()
        self.project("beta", secrets=DOTENV)
        self.assertEqual(self.drift(decisions.run(self.root)), {("beta", "Where secrets are kept", "clause")})

    def test_the_section_is_a_page_of_the_wiki(self):
        self.four()
        before = mirror.stamp(self.root)
        decisions.run(self.root)
        self.assertNotEqual(mirror.stamp(self.root), before)
        docs = self.root.parent / "out"
        menu, listing, problems = mirror.write(self.root, docs)
        self.assertFalse(problems)
        self.assertEqual(menu[0], {"Applied decisions": decisions.PAGE})
        self.assertTrue(any(decisions.PAGE in line for line in listing))
        page = (docs / decisions.PAGE).read_text()
        self.assertIn("- **Delta project** on [Branching model](#1): differs from most projects (Alpha project, Beta project, Gamma project)", page)
        self.assertIn(f"| Alpha project | {TRUNK} ([About branching](project/alpha/docs/adr/0001-branching.md#l5)) |  |", page)
        self.assertIn("## Decided by one project only", page)
        self.assertIn("4 projects, 5 current decisions.", page)
        home = (docs / "project/delta/index.md").read_text()
        self.assertIn(f"[Applied decisions](../../{decisions.PAGE}): 1 decision that differs from the team's", home)
        self.assertIn("no drift found · on 1 shared topic", (docs / "project/alpha/index.md").read_text())

    def test_a_second_run_sends_nothing_and_keeps_the_result(self):
        self.four()
        first = decisions.run(self.root)
        self.sent.clear()
        second = decisions.run(self.root)
        self.assertEqual(self.sent, [])
        self.assertEqual(second["topics"], first["topics"])

    def test_only_a_changed_record_is_read_again(self):
        delta = self.four()
        decisions.run(self.root)
        self.sent.clear()
        k.dump(delta / "docs/adr/0001-branching.md", f"# 1. About branching\n\nStatus: Accepted\n\n{TRUNK}\n")
        report = decisions.run(self.root)
        self.assertEqual(sum(r.startswith(decisions.DECIDED) for r in self.sent), 1)
        self.assertIn('"known_topics": ["Branching model"]', next(r for r in self.sent if r.startswith(decisions.GROUP)))
        self.assertEqual(self.drift(report), set())

    def test_a_superseded_record_is_not_compared(self):
        self.four()
        repo = self.project("epsilon", branching=FLOW + "\n\nSuperseded by ADR 9.")
        self.assertTrue(repo.is_dir())
        report = decisions.run(self.root)
        self.assertNotIn("epsilon", {report["projects"][row["folder"]] for row in report["topics"][0]["rows"]})
        self.assertTrue(any("1 decision record marked superseded" in note for note in report["notes"]))

    def test_a_changed_record_hides_its_topic_until_the_next_run(self):
        delta = self.four()
        decisions.run(self.root)
        k.dump(delta / "docs/adr/0001-branching.md", f"# 1. About branching\n\nStatus: Accepted\n\n{TRUNK}\n")
        docs = self.root.parent / "out"
        mirror.write(self.root, docs)
        page = (docs / decisions.PAGE).read_text()
        self.assertNotIn("Branching model", page)
        self.assertIn("Decision records changed after this comparison.", page)
        self.assertIn("decision records changed since", (docs / "project/delta/index.md").read_text())

    def test_nothing_is_saved_when_no_reply_can_be_read(self):
        self.four()
        with patch.object(drafting, "invoke", lambda *a, **kw: "no json here"):
            with self.assertRaisesRegex(ValueError, "Nothing saved"):
                decisions.run(self.root)
        self.assertFalse(decisions.path(self.root).exists())

    def test_an_edited_report_is_not_shown(self):
        self.four()
        decisions.run(self.root)
        report = json.loads(decisions.path(self.root).read_text())
        report["topics"][0]["rows"][0]["decisions"][0]["rel"] = 7
        k.dump(decisions.path(self.root), report)
        self.assertIsNone(decisions.load(self.root))
        docs = self.root.parent / "out"
        menu, _, _ = mirror.write(self.root, docs)
        self.assertFalse((docs / decisions.PAGE).exists())
        self.assertNotIn({"Applied decisions": decisions.PAGE}, menu)

    def test_projects_without_decision_records_send_nothing(self):
        self.project("alpha")
        # A dated note is not a decision record, even though its name starts with a number.
        k.dump(self.root / work.INPUT / "alpha-0123456789ab/docs/notes/2026-10-21-gap.md", f"# Gap\n\n{TRUNK}\n")
        with self.assertRaisesRegex(ValueError, "decision record"):
            decisions.run(self.root)
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
