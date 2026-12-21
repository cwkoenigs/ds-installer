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
import hub
import knowledge as k
import ingest
import mirror
import notes
import repo_input
import work

TRUNK = "We decided to keep one main branch and merge small changes daily."
FLOW = "We decided to use a develop branch and cut release branches from it."
VAULT = "We decided that every secret lives in the team vault."
DOTENV = "We decided that every secret lives in a local env file."
EXCEPTION = "We decided to keep the env file for the vendor tool.\n\n**Exception to:** `Secrets-In-Vault`\n\nReason: the vendor tool reads only env files."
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
    if request.startswith(decisions.PROPOSE):
        return json.dumps({"standards": [{"title": "Keep one main branch.", "rule": "Keep one main branch and merge small changes daily."}]})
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
        checkout = self.root.parent / "checkouts" / name
        (checkout / ".git").mkdir(parents=True, exist_ok=True)
        source = ingest.digest(("repository\0" + str(checkout)).encode())
        k.dump(repo / work.RECEIPT, {"kind": "repository", "revision": "b" * 40, "branch": "main", "files": {}, "source": source})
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

    def test_a_recorded_exception_answers_the_drift(self):
        self.standard()
        self.project("alpha", secrets=VAULT)
        self.project("beta", secrets=DOTENV, exception=EXCEPTION)
        self.project("gamma", secrets=DOTENV, exception=EXCEPTION.replace("vendor tool", "old scanner"))
        self.project("delta", secrets=DOTENV, other="We decided something.\n\nException to: no-such-standard, because.")
        report = decisions.run(self.root)
        self.assertEqual(self.drift(report), {("delta", "Where secrets are kept", "clause")})
        self.assertEqual({(report["projects"][e["folder"]], e["clause"], e["line"]) for e in report["exceptions"]}, {("beta", "secrets-in-vault", 7), ("gamma", "secrets-in-vault", 7)})
        self.assertTrue(any("delta: docs/adr/0002-other.md records an exception to no-such-standard" in note for note in report["notes"]))
        docs = self.root.parent / "out"
        mirror.write(self.root, docs)
        page = (docs / decisions.PAGE).read_text()
        self.assertIn("Exception recorded: the vendor tool reads only env files. ([About exception](project/beta/docs/adr/0002-exception.md#l7))", page)
        self.assertIn("## Standards with exceptions", page)
        self.assertIn("- **Gamma project**: the old scanner reads only env files.", page)
        self.assertIn('the standard may need an "unless" condition', page)
        self.assertIn("no drift found", (docs / "project/beta/index.md").read_text())
        # Three of four projects keep an env file. Alpha follows the standard, so it is not the one drifting.
        self.assertIn("Most projects decided differently from this standard.", page)

    def test_what_most_projects_decided_without_a_standard_is_a_candidate(self):
        self.four()
        decisions.run(self.root)
        docs = self.root.parent / "out"
        mirror.write(self.root, docs)
        page = (docs / decisions.PAGE).read_text()
        self.assertIn("## Candidate standards", page)
        self.assertIn("- [Branching model](#1): Alpha project, Beta project, Gamma project", page)

    def test_a_candidate_is_drafted_as_a_proposed_standard_on_a_review_branch(self):
        self.four()
        decisions.run(self.root)
        base = k.published(self.root)
        self.sent.clear()
        result = decisions.propose(self.root)
        self.assertEqual((result["id"], result["branch"], result["agreeing"], result["projects"]), ("branching-model", "proposal/branching-model", 3, 4))
        request = json.loads(self.sent[0][len(decisions.PROPOSE) :])
        self.assertEqual(request, {"topic": "Branching model", "decisions": [TRUNK] * 3})
        rules = k.rules(self.root, "proposal/branching-model")
        self.assertEqual(rules["branching-model"]["status"], "proposed")
        self.assertEqual(rules["branching-model"]["sources"], ["applied:3-of-4"])
        self.assertEqual(rules["branching-model"]["title"], "Keep one main branch")
        self.assertEqual(k.published(self.root), base)
        self.assertNotIn("branching-model", k.rules(self.root, base))
        hub.check_review(self.root, base, "proposal/branching-model")
        with self.assertRaisesRegex(ValueError, "Already drafted"):
            decisions.propose(self.root, "branching model")
        self.assertEqual(len(self.sent), 1)

    def test_a_draft_that_names_a_project_is_refused(self):
        self.four()
        decisions.run(self.root)
        with patch.object(drafting, "invoke", lambda *a, **b: json.dumps({"standards": [{"title": "Branch like Alpha", "rule": "Do what the alpha project does."}]})):
            with self.assertRaisesRegex(ValueError, "names a project"):
                decisions.propose(self.root)
        self.assertFalse(k.git(self.root, "branch", "--list", "proposal/*"))

    def test_nothing_is_proposed_without_a_candidate_or_for_a_changed_record(self):
        self.standard()
        self.project("alpha", secrets=VAULT)
        self.project("beta", secrets=VAULT)
        decisions.run(self.root)
        with self.assertRaisesRegex(ValueError, "No candidate"):
            decisions.propose(self.root)
        repo = self.four()
        decisions.run(self.root)
        with self.assertRaisesRegex(ValueError, "Name one candidate: Branching model"):
            decisions.propose(self.root, "something else")
        k.dump(repo / "docs/adr/0001-branching.md", "# 1. About branching\n\nStatus: Accepted\n\n" + TRUNK + " Always.\n")
        self.sent.clear()
        with self.assertRaisesRegex(ValueError, "No candidate"):
            decisions.propose(self.root)
        self.assertEqual(self.sent, [])

    def test_the_count_cited_must_be_a_majority_of_three_or_more(self):
        self.assertEqual(k.applied("applied:3-of-4"), (3, 4))
        for source in ("applied:2-of-2", "applied:2-of-4", "applied:5-of-4", "applied:0-of-3", "applied:3-of-4:x", "alpha:docs/a.md"):
            self.assertIsNone(k.applied(source))

    def test_notes_are_written_into_the_checkout_and_replaced(self):
        self.standard()
        self.four()
        self.project("epsilon", secrets=DOTENV)
        decisions.run(self.root)
        checkouts = self.root.parent / "checkouts"
        result = notes.write(self.root, checkouts / "delta")
        self.assertEqual(result["written"], ["docs/team-findings/README.md", "docs/team-findings/draft-branching-model.md"])
        self.assertFalse(result["published"])
        folder = checkouts / "delta/docs/team-findings"
        note, draft = (folder / "README.md").read_text(), (folder / "draft-branching-model.md").read_text()
        self.assertIn("differs from what 3 of 4 projects decided", note)
        self.assertIn(f"- Here: {FLOW} (`docs/adr/0001-branching.md`, line 5)", note)
        self.assertNotIn("Alpha", note + draft)
        self.assertIn("Status: Draft", draft)
        self.assertIn(f"Decision: {TRUNK}", draft)
        self.assertNotIn("Exception to:", draft)
        # A standard can take an exception, so its draft offers one.
        notes.write(self.root, checkouts / "epsilon")
        draft = (checkouts / "epsilon/docs/team-findings/draft-where-secrets-are-kept.md").read_text()
        self.assertIn("Exception to: secrets-in-vault", draft)
        # Nothing open: nothing is written, and what an earlier run wrote is taken away.
        self.assertEqual(notes.write(self.root, checkouts / "alpha")["written"], [])
        self.assertFalse((checkouts / "alpha/docs").exists())
        k.dump(self.root / work.INPUT / "delta-0123456789ab/docs/adr/0001-branching.md", f"# 1. About branching\n\nStatus: Accepted\n\n{TRUNK}\n")
        k.dump(folder / "mine.md", "# My own note\n")
        result = notes.write(self.root, checkouts / "delta")
        self.assertEqual(len(result["removed"]), 2)
        self.assertEqual([p.name for p in folder.iterdir()], ["mine.md"])

    def test_notes_never_replace_a_file_tk_did_not_write(self):
        self.four()
        decisions.run(self.root)
        checkout = self.root.parent / "checkouts/delta"
        k.dump(checkout / "docs/team-findings/README.md", "# Ours\n")
        with self.assertRaisesRegex(ValueError, "not written by tk"):
            notes.write(self.root, checkout)
        self.assertEqual((checkout / "docs/team-findings/README.md").read_text(), "# Ours\n")
        self.assertEqual(len(list((checkout / "docs/team-findings").iterdir())), 1)
        other = self.root.parent / "elsewhere"
        (other / ".git").mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, "has not been ingested"):
            notes.write(self.root, other)

    def test_the_findings_folder_is_never_ingested(self):
        self.assertFalse(repo_input._eligible("docs/team-findings/README.md"))
        self.assertTrue(repo_input._eligible("docs/adr/0001-branching.md"))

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
