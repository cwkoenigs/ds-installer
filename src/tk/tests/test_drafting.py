"""No installed model account needed. Drive the same subprocess and HTTP paths as a user."""

import fcntl
import json
import os
import re
import select
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from test_operations import clone_layout, commit

import drafting
import knowledge as k
import work

CLAIM = dict(
    text="Keep unreported counts distinct from zero.",
    source=1,
    label="Dispatch guide",
    quote="Missing counts are not zero",
)
PAGE = dict(kind="practice", title="Count reconciliation", claims=[CLAIM])
REPLY = json.dumps({"pages": [PAGE]})


class Drafting(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.root = clone_layout(self.home / "our wiki")
        shutil.copy2(k.CODE / ".gitignore", self.root)
        commit(self.root, "Ignore private drafts")
        work.prepare(self.root)
        self.source = self.root / work.INPUT / "dispatch-123456abcdef" / "Dispatch guide.md"
        k.dump(self.source, "# Dispatch guide\n\nMissing counts are not zero.\n")
        self.folder = self.root / work.DRAFT
        self.bin = self.home / "tools"
        self.bin.mkdir()
        for name in ["cortex", "codex"]:
            path = self.bin / name
            path.write_text(f"""#!{sys.executable}
import os, json, sys, pathlib
folder = pathlib.Path(os.environ["HOME"])
agent = pathlib.Path(sys.argv[0]).name
assert sys.argv[1] == "exec"
assert "Missing counts" not in str(sys.argv)
assert "Missing counts" in sys.stdin.read()
assert not (pathlib.Path.cwd() / 'knowledge.toml').exists()
(folder / (agent + ".args")).write_text(json.dumps(sys.argv))
if (folder / "blocked").exists():
    sys.stderr.write("private error sentinel: --print mode is not available for subscription/trial accounts.")
    sys.exit(1)
pathlib.Path(sys.argv[sys.argv.index("-o")+1]).write_text({REPLY!r})
""")
            path.chmod(0o700)
        claude = self.bin / "claude"
        claude.write_text(f"""#!{sys.executable}
import os, json, sys, pathlib
folder = pathlib.Path(os.environ["HOME"])
assert sys.argv[1] == "-p"
assert "Missing counts" in sys.stdin.read()
(folder / "claude.args").write_text(json.dumps(sys.argv))
print("Here are the pages:\\n```json\\n" + {REPLY!r} + "\\n```")
""")
        claude.chmod(0o700)
        self.env = dict(
            PATH=str(self.bin) + os.pathsep + os.environ["PATH"],
            HOME=str(self.home),
            TK_READER_WORKSPACE=str(self.root),
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_ALLOW_PROTOCOL="file",
            GIT_CONFIG_NOSYSTEM="1",
            LANG="en_US.UTF-8",
        )
        self.enterContext(patch.dict(os.environ, self.env))

    def run_cli(self, *flags, success=True):
        p = subprocess.run(
            [sys.executable, "-B", k.CODE / "cli.py", "draft", *flags, "--json"],
            cwd=self.home,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(p.returncode == 0, success, (p.stdout, p.stderr))
        self.assertNotIn("Traceback", p.stderr)
        return json.loads(p.stdout)

    def test_default_cortex_cites_the_actual_line_and_never_publishes(self):
        before = k.git(self.root, "rev-parse", "HEAD")
        result = self.run_cli()
        self.assertEqual(result["agent"], "cortex")
        args = json.loads((self.home / "cortex.args").read_text())
        self.assertEqual(args[args.index("--model") + 1], "claude-sonnet-5-5")
        self.assertIn("--no-mcp", args)
        self.assertNotIn("--bypass", args)
        self.assertFalse((self.home / "codex.args").exists())
        snapshot = work.review(self.root)
        self.assertTrue(snapshot["review"])
        self.assertIn("Dispatch guide, line 3", next(iter(snapshot["pages"].values()))["body"])
        self.assertEqual(before, k.git(self.root, "rev-parse", "HEAD"))
        self.assertFalse(k.git(self.root, "status", "--porcelain"))
        self.assertIn("No new", self.run_cli(success=False)["error"])
        self.assertEqual(len(list(self.folder.iterdir())), 1)

    def test_choose_codex_if_absent_but_never_resend_on_failure(self):
        (self.home / "blocked").touch()
        error = self.run_cli(success=False)["error"]
        self.assertIn("Cortex", error)
        self.assertNotIn("sentinel", error)
        self.assertFalse((self.home / "codex.args").exists())
        self.assertFalse(list(self.folder.iterdir()))
        (self.home / "blocked").unlink()
        with patch.object(drafting, "agents", return_value={"codex": str(self.bin / "codex")}):
            self.assertEqual(drafting.draft(self.root)["agent"], "codex")
        args = json.loads((self.home / "codex.args").read_text())
        self.assertIn("read-only", args)
        self.assertEqual(args[-1], "-")
        with patch.object(drafting, "agents", return_value={}):
            with self.assertRaisesRegex(ValueError, "Install"):
                drafting.draft(self.root)

    def test_claude_runs_without_tools_and_its_reply_is_verified(self):
        result = self.run_cli("--agent", "claude")
        self.assertEqual(result["agent"], "claude")
        args = json.loads((self.home / "claude.args").read_text())
        self.assertEqual(args[args.index("--tools") + 1], "")
        self.assertIn("--strict-mcp-config", args)
        self.assertIn("--no-session-persistence", args)
        self.assertNotIn("--dangerously-skip-permissions", args)
        self.assertIn("Dispatch guide, line 3", next(iter(work.review(self.root)["pages"].values()))["body"])

    def test_preferred_agent_goes_first_and_a_typo_is_refused(self):
        with patch.dict(os.environ, {"TK_DRAFT_AGENT": "claude"}):
            self.assertEqual(next(iter(drafting.agents())), "claude")
            self.assertEqual(drafting.draft(self.root)["agent"], "claude")
        self.assertFalse((self.home / "cortex.args").exists())
        with patch.dict(os.environ, {"TK_DRAFT_AGENT": "gpt"}):
            with self.assertRaisesRegex(ValueError, "TK_DRAFT_AGENT"):
                drafting.agents()

    def test_a_repository_readme_is_its_home_and_adrs_are_sent_as_decisions(self):
        repo = self.root / work.INPUT / "churn-model-0123456789ab"
        k.dump(repo / "README.md", "# Member churn model\n\nScores members monthly.\n\n# Owners\n\nRetention.\n\n## Contact\n\nSlack.\n")
        k.dump(repo / "docs/adr/0001-use-boosting.md", "# 1. Use gradient boosting\n\nStatus: Accepted\n")
        k.dump(repo / "docs/runbook.md", "# Weekly run\n\nRefresh on Wednesday.\n")
        k.dump(repo / work.RECEIPT, {"kind": "repository", "revision": "a" * 40, "branch": "main"})
        snapshot = work.review(self.root)
        project = snapshot["projects"]["churn-model-0123456789ab"]
        self.assertEqual(project["title"], "Member churn model")
        self.assertNotIn(project["readme"], snapshot["uncited"])
        self.assertEqual(
            [(rel, record, title) for _, rel, record, title in project["docs"]],
            [("docs/adr/0001-use-boosting.md", True, "Use gradient boosting"), ("docs/runbook.md", False, "Weekly run")],
        )
        docs, keys, _ = drafting.evidence(self.root, snapshot)
        roles = {doc["document"]: doc["role"] for doc in docs}
        self.assertTrue(roles["churn-model/README.md"].startswith("project README"))
        self.assertEqual(roles["churn-model/docs/adr/0001-use-boosting.md"], "decision record")
        self.assertEqual(roles["Dispatch guide.md"], "document")
        self.assertEqual(keys.count(project["readme"]), 1)
        # Once the README went out with its project's documents, a later batch does not resend it.
        with self.assertRaises(drafting.Exhausted):
            drafting.evidence(self.root, snapshot, skip=set(keys))
        home, marks = work.project_home(self.root, project, snapshot["sources"], {}, [])
        self.assertTrue(home.startswith("# Member churn model\n"))
        self.assertIn("Scores members monthly.", home)
        self.assertIn("\n## Owners", home)
        self.assertIn("\n## Contact", home)
        self.assertNotIn("###", home)
        self.assertIn("## Decision records", home)
        self.assertIn("Use gradient boosting", home)
        self.assertIn("not yet drafted", home)
        self.assertIn("(../project/churn-model-0123456789ab/docs/adr/0001-use-boosting.md)", home)
        self.assertIn(3, marks)
        self.assertIn("main at aaaaaaaaaaaa", home)

    def test_bad_claims_and_changed_sources_leave_no_partial_pages(self):
        for bad in (
            dict(source=99),
            dict(text="malformed [link]"),
            dict(label="https://example.invalid"),
            dict(text="Unexpected\nnew line"),
        ):
            response = json.dumps(
                {"pages": [PAGE, dict(PAGE, title="Another", claims=[dict(CLAIM, **bad)])]}
            )
            with patch.object(drafting, "invoke", return_value=response), self.assertRaises(ValueError):
                drafting.draft(self.root)
            self.assertFalse(list(self.folder.iterdir()))

        def change(*args):
            self.source.write_text("The earlier source was withdrawn.")
            return REPLY

        with (
            patch.object(drafting, "invoke", side_effect=change),
            self.assertRaisesRegex(ValueError, "changed"),
        ):
            drafting.draft(self.root)
        self.assertFalse(list(self.folder.iterdir()))

    def test_an_unquoted_claim_is_left_out_not_the_batch(self):
        loose = dict(CLAIM, text="A claim the source does not say.", quote="fictional evidence for this claim")
        short = dict(CLAIM, text="Too short to place.", quote="are not zero")
        response = json.dumps({"pages": [
            dict(PAGE, claims=[CLAIM, loose]),
            dict(PAGE, title="Only unverified", claims=[loose, short]),
        ]})
        with patch.object(drafting, "invoke", return_value=response):
            result = drafting.draft_all(self.root)
        self.assertEqual(result["pages"], ["Count reconciliation"])
        self.assertEqual(result["dropped"], 3)
        self.assertIn("Left out 3 claims", " ".join(result["notices"]))
        body = next(iter(work.review(self.root)["pages"].values()))["body"]
        self.assertIn("Keep unreported counts distinct", body)
        self.assertNotIn("does not say", body)
        # Every claim unverified: nothing is written and the run fails as before.
        k.dump(self.root / work.INPUT / "other-0123456789ab" / "Other.md", "# Other\n\nA second source text here.\n")
        with patch.object(drafting, "invoke", return_value=json.dumps({"pages": [dict(PAGE, title="X", claims=[loose])]})):
            with self.assertRaisesRegex(ValueError, "Could not verify"):
                drafting.draft(self.root)

    def test_quotes_match_regardless_of_case_and_emphasis(self):
        text = "Root cause: zero.\nA temperature-only room **therefore looked** like zero mortality."
        self.assertEqual(drafting.locator(text, "a temperature-only room therefore looked", False), "line 2")
        with self.assertRaises(ValueError):
            drafting.locator(text, "A room therefore looked", False)

    def test_no_edits_and_no_overlapping_runs(self):
        path = self.folder / "practice-count-reconciliation.md"
        path.write_text("Human notes, not ready yet")
        reply = json.dumps({"pages": [dict(PAGE, title="First"), PAGE]})
        with patch.object(drafting, "invoke", return_value=reply):
            drafting.draft(self.root)
        self.assertEqual(path.read_text(), "Human notes, not ready yet")
        self.assertEqual(
            sorted(f.name for f in self.folder.iterdir()),
            ["practice-count-reconciliation-2.md", "practice-count-reconciliation.md", "practice-first.md"],
        )
        for f in self.folder.iterdir():
            f.unlink()
        path.write_text("Human notes, not ready yet")
        fd = os.open(self.root / ".sites", os.O_RDONLY)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        with self.assertRaisesRegex(ValueError, "already running"):
            drafting.draft(self.root)

    def test_secret_or_stale_preview_never_invokes_agent(self):
        stamp = work.stamp(self.root)
        self.source.write_text("password: " + "x" * 25)
        with patch.object(drafting, "invoke") as run:
            with self.assertRaisesRegex(ValueError, "Refresh"):
                drafting.draft(self.root, expected=stamp)
            with self.assertRaisesRegex(ValueError, "secret"):
                drafting.draft(self.root)
            run.assert_not_called()

    def test_one_run_drafts_every_batch_and_sends_each_source_once(self):
        second = self.root / work.INPUT / "dispatch-abcdef123456" / "Second guide.md"
        k.dump(second, "# Second guide\n\nMissing counts are not zero here either.\n")
        silent = self.root / work.INPUT / "unrelated-0123456789ab" / "Lunch menu.md"
        k.dump(silent, "# Lunch\n\n" + "Soup on Fridays. " * 2 + "\n")
        requests = []

        def reply(name, executable, request):
            sources = json.loads(request.split("Sources (JSON):\n", 1)[1])
            requests.append([doc["text"].splitlines()[0] for doc in sources])
            return REPLY if "Missing counts" in sources[0]["text"] else json.dumps({"pages": []})

        sizes = sorted(len(f.read_bytes()) for f in (self.source, second, silent))
        self.assertGreater(sizes[0] + sizes[1], sizes[2])  # one source per batch
        with patch.object(drafting, "invoke", side_effect=reply), patch.object(drafting, "LIMIT", sizes[2]):
            result = drafting.draft_all(self.root)
        self.assertEqual(len(requests), 3)
        self.assertEqual(sorted(sum(requests, [])), ["# Dispatch guide", "# Lunch", "# Second guide"])
        self.assertEqual(result["pages"], ["Count reconciliation", "Count reconciliation"])
        self.assertEqual(result["cited"], 2)
        self.assertEqual(result["remaining"], 1)
        self.assertFalse([n for n in result["notices"] if "next batch" in n])
        self.assertTrue(work.review(self.root)["review"])

    def test_ingest_saves_without_drafting_unless_asked(self):
        docs = self.home / "docs"
        docs.mkdir()
        (docs / "Dispatch.md").write_text("# Dispatch\n\nMissing counts are not zero.\n")
        shutil.rmtree(self.root / work.INPUT)
        p = subprocess.run(
            [sys.executable, "-B", k.CODE / "cli.py", "ingest", docs, "--json"],
            cwd=self.home, env=self.env, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(p.returncode, 0, (p.stdout, p.stderr))
        result = json.loads(p.stdout)
        self.assertIsNone(result["draft"])
        self.assertIsNone(result["agent"])
        self.assertFalse(list((self.root / work.DRAFT).glob("*.md")) if (self.root / work.DRAFT).is_dir() else [])

    def test_ingest_with_draft_drafts_right_away_and_never_publishes(self):
        docs = self.home / "docs"
        docs.mkdir()
        (docs / "Dispatch.md").write_text("# Dispatch\n\nMissing counts are not zero.\n")
        shutil.rmtree(self.root / work.INPUT)
        before = k.git(self.root, "rev-parse", "HEAD")
        p = subprocess.run(
            [sys.executable, "-B", k.CODE / "cli.py", "ingest", docs, "--draft", "--json"],
            cwd=self.home, env=self.env, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(p.returncode, 0, (p.stdout, p.stderr))
        result = json.loads(p.stdout)
        self.assertEqual(result["agent"], "cortex")
        self.assertEqual(result["draft"]["pages"], ["Count reconciliation"])
        self.assertTrue(work.review(self.root)["review"])
        self.assertEqual(before, k.git(self.root, "rev-parse", "HEAD"))
        self.assertFalse(k.git(self.root, "status", "--porcelain"))

    def test_prompt_lets_the_model_decide(self):
        self.assertIn("Do the editorial work yourself", drafting.INSTRUCTIONS)
        self.assertIn("Do not ask the reader to confirm", drafting.INSTRUCTIONS)

    def test_pdf_locator(self):
        self.assertEqual(
            drafting.locator("Page 1: a\nPage 3: Missing\ncounts are not zero", CLAIM["quote"], True),
            "page 3",
        )

    @unittest.skipUnless(shutil.which("zensical"), "needs site renderer")
    def test_private_preview_button_and_citations(self):
        proc = subprocess.Popen(
            [sys.executable, "-B", k.CODE / "server.py", "--work", "--port", "0", "--json"],
            cwd=self.home,
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            self.assertTrue(select.select([proc.stdout], [], [], 45)[0])
            line = proc.stdout.readline()
            self.assertTrue(line, proc.stderr.read()[-500:] if not line else "")
            url = json.loads(line)["url"]
            http = build_opener(ProxyHandler({}))

            def get(path):
                with http.open(url + path, timeout=25) as r:
                    return r.read().decode()

            info = json.loads(get("session"))
            self.assertEqual([a["name"] for a in info["agents"]], ["cortex", "codex", "claude"])
            stamp = re.search(r'data-stamp="([a-f0-9]+)"', get(""))[1]
            self.assertNotIn("Agent prompt", get(""))
            self.assertFalse((self.home / "cortex.args").exists())

            def post(path="draft", origin=url[:-1], token=info["token"], **args):
                req = Request(
                    url + path,
                    data=json.dumps(dict({"agent": "cortex", "stamp": stamp}, **args)).encode(),
                    headers={"Origin": origin, "X-Knowledge": token, "Content-Type": "application/json"},
                )
                with http.open(req, timeout=15) as r:
                    return json.load(r)

            for invalid in [
                dict(path="projects"),
                dict(origin="https://other.invalid"),
                dict(token="x"),
                dict(agent="anything"),
                dict(program="/bin/false"),
                dict(stamp="outdated"),
            ]:
                with self.assertRaises(HTTPError):
                    post(**invalid)
            self.assertFalse((self.home / "cortex.args").exists())
            self.assertEqual(post()["cited"], 1)
            self.assertIn("Count reconciliation", get(""))
            html = get("sources/")
            self.assertIn("Dispatch guide.md", html)
            self.assertNotIn("123456abcdef", html)
            self.assertNotRegex(html, r">D[a-f0-9]{12}<")
            self.assertNotIn("Missing counts are not zero", get("search.json"))
            self.assertNotIn('id="draft-action"', html)
            with self.assertRaises(HTTPError):
                post()
        finally:
            proc.terminate()
            proc.communicate(timeout=10)
