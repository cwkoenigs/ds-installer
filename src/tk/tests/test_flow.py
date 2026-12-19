import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

import creator
import guide
import hub
import knowledge
from knowledge import git
from providers import GITLAB, Host


def commit(p, message):
    git(p, "add", "-A")
    git(
        p,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.invalid",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-qm",
        message,
    )


def snap(folder):
    return {str(f): hashlib.sha256(f.read_bytes()).digest() for f in folder.rglob("*") if f.is_file()}


class Workflow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        parent = Path(temp.name).resolve()
        self.root = root = parent / "knowledge"
        root.mkdir()
        git(root, "init", "-qb", "main")
        self.sources = parent / "sources"
        subprocess.run(
            [os.sys.executable, str(knowledge.ROOT / "tools/seed.py"), str(self.sources)], check=True
        )
        knowledge.dump(
            root / "knowledge.toml",
            '[knowledge]\nbranch="main"\nurl=""\n[collection]\nprovider="local"\ndirectory="../sources"\n[creation]\ndirectory="../output"\n',
        )
        knowledge.dump(root / "state/manifest.json", {"projects": {}, "topics": {}})
        for name in ["AGENTS.md", "wiki/log.md", "wiki/index.md", "standards/README.md"]:
            knowledge.dump(root / name, "# Fixture\n")
        shutil.copytree(knowledge.ROOT / "templates", root / "templates")
        knowledge.dump(root / "recipes/gaps/tests/test_gaps.py.tmpl", "def test_example():\n    assert True\n")
        commit(root, "Base")
        self.keys = [
            "order-forecast:docs/contracts/daily-units.md",
            "dispatch-report:docs/notes/missing-closeout.md",
        ]
        self.calls = 0

    def model(self, system, document):
        self.calls += 1
        payload = json.loads(document)
        self.assertNotIn("03:15", document)
        self.assertNotIn("never collect this", document)
        return json.dumps(
            {
                "topics": [
                    {
                        "id": "daily",
                        "title": "Daily",
                        "body": "Missing is not zero.",
                        "summary": "Check deliveries.",
                        "sources": self.keys,
                    }
                ],
                "proposals": []
                if payload["standards"]
                else [
                    {
                        "id": "gaps",
                        "rule": "Hold missing rows",
                        "title": "Gaps",
                        "applies_to": ["ml-pipeline"],
                        "sources": self.keys,
                    }
                ],
                "remove": [],
            }
        )

    def curate(self):
        r = self.root
        b = hub.sync(r, ask=self.model)
        self.assertEqual(git(r, "branch", "--show-current"), "main")
        self.assertFalse(knowledge.check(r, "main")["topics"])
        self.assertTrue(knowledge.check(r, b)["topics"])
        self.assertEqual(hub.sync(r, ask=self.model), b)
        self.assertEqual(self.calls, 1)
        git(r, "merge", "--ff-only", b)

    def test_only_default_branches_no_writes_retry_and_missing_source(self):
        r = self.root
        p = self.sources / "order-forecast"
        git(p, "switch", "-q", "experiment/earlier-deadline")
        (p / "docs/private.md").write_text("local draft")
        before = snap(self.sources)
        self.curate()
        self.assertEqual(snap(self.sources), before)
        self.assertEqual(knowledge.check(r, "main")["projects"]["order-forecast"]["branch"], "trunk")
        self.assertIn("No model", hub.sync(r, ask=self.model))
        self.assertEqual(self.calls, 1)
        p.rename(self.sources.parent / "outside")
        with self.assertRaisesRegex(ValueError, "no longer visible"):
            hub.sync(r, ask=self.model)

    def test_reject_unknown_evidence_and_unreviewed_deletion(self):
        r = self.root
        self.curate()
        p = self.sources / "dispatch-report"
        (p / "docs/notes/missing-closeout.md").unlink()
        commit(p, "Withdraw")
        before = knowledge.published(r)
        with self.assertRaisesRegex(ValueError, "unknown source"):
            hub.sync(r, ask=self.model)
        empty = lambda *_: '{"topics":[],"remove":[],"proposals":[]}'
        with self.assertRaisesRegex(ValueError, "left unreviewed"):
            hub.sync(r, ask=empty)
        self.assertEqual(before, knowledge.published(r))
        self.assertEqual(git(r, "status", "--porcelain"), "")

    def test_rule_adoption_requires_a_separate_merge(self):
        self.curate()
        r = self.root
        b = hub.propose("gaps", r)
        self.assertTrue(b.startswith("standard/"))
        self.assertEqual(knowledge.rules(r, knowledge.published(r))["gaps"]["status"], "proposed")
        self.assertEqual(knowledge.rules(r, b)["gaps"]["status"], "accepted")
        git(r, "merge", "--ff-only", b)
        self.assertEqual(knowledge.rules(r, knowledge.published(r))["gaps"]["status"], "accepted")

    def test_real_creator_both_providers_and_stale_preview(self):
        self.curate()
        r = self.root
        b = hub.propose("gaps", r)
        git(r, "switch", "-q", b)
        with (
            patch.object(creator, "ROOT", r),
            patch.object(creator, "config", lambda: knowledge.config(r)),
        ):
            req = {
                "name": "daily-model",
                "owner": "Team",
                "type": "ml-pipeline",
                "purpose": "Check daily deliveries.",
                "provider": "github",
            }
            preview = creator.plan(req)
            self.assertEqual(preview["meta"]["standards"], {})
            self.assertNotIn("tests/test_gaps.py", preview["files"])
            git(r, "switch", "-q", "main")
            git(r, "merge", "--ff-only", b)
            with self.assertRaisesRegex(ValueError, "Preview again"):
                creator.create_project(dict(req, digest=preview["digest"]))
            for key in creator.TYPES:
                for provider in ["github", "gitlab"]:
                    data = dict(req, name=key + "-" + provider, type=key, provider=provider)
                    plan = creator.plan(data)
                    self.assertEqual("tests/test_gaps.py" in plan["files"], key == "ml-pipeline")
                    self.assertEqual(plan["meta"]["ds_template"], "ml" if key == "ml-pipeline" else key)
                    self.assertIn(plan["meta"]["run"], plan["files"]["README.md"])
                    self.assertEqual(".github/workflows/test.yml" in plan["files"], provider == "github")
                    self.assertEqual(".gitlab-ci.yml" in plan["files"], provider == "gitlab")
                    files = plan["files"]
                    self.assertTrue(
                        {"AGENTS.md", "README.md", "docs/wiki.md", "standards.json"} <= files.keys()
                    )
                    self.assertFalse(any(path.startswith(".ds/") for path in files))
                    self.assertNotRegex(
                        "\n".join(files.values()), r"/Users/|canon[-_]lib|ds[-_]next|skills-os|\{\{"
                    )
                    deps = tomllib.loads(files["pyproject.toml"])["project"]["dependencies"]
                    self.assertEqual(deps, ["streamlit>=1.30"] if key == "streamlit-app" else [])
                    for path, text in files.items():
                        if path.endswith(".py"):
                            compile(text, path, "exec")
                    self.assertEqual(
                        tomllib.loads(plan["files"]["pyproject.toml"])["project"]["name"], data["name"]
                    )
                    if key == "ml-pipeline":
                        result = creator.create_project(dict(data, digest=plan["digest"]))
                        self.assertEqual(git(result["folder"], "remote"), "")
                        self.assertEqual(creator.inspect_project(data["name"])["files"], files)
                        with self.assertRaisesRegex(ValueError, "already exists"):
                            creator.plan(data)

    def test_existing_and_new_projects_receive_the_same_decision(self):
        root = self.root
        with (
            patch.object(creator, "ROOT", root),
            patch.object(creator, "config", lambda: knowledge.config(root)),
        ):
            req = {
                "name": "early-model",
                "type": "ml-pipeline",
                "owner": "Team",
                "purpose": "Check daily deliveries",
            }
            preview = creator.plan(req)
            result = creator.create_project(dict(req, digest=preview["digest"]))
            existing = Path(result["folder"])
            before = snap(existing)
            receipt = json.loads((existing / "standards.json").read_text())
            self.curate()
            branch = hub.propose("gaps", root)
            self.assertEqual(guide.review(receipt, root)["changes"], [])
            git(root, "merge", "--ff-only", branch)
            current = guide.review(receipt, root)
            next_project = creator.plan(dict(req, name="next-model"))
            self.assertEqual(current["accepted"], next_project["accepted"])
            self.assertEqual(current["changes"][0]["change"], "New")
            self.assertEqual(current["topics"][0]["id"], "daily")
            self.assertIn("tests/test_gaps.py", next_project["files"])
            self.assertNotIn("tests/test_gaps.py", preview["files"])
            self.assertEqual(snap(existing), before)
            self.assertIsNone(guide.review({"scaffold": "analysis"}, root)["changes"])

            rule = root / "standards/accepted/gaps.md"
            rule.write_text(rule.read_text().replace("version = 1", "version = 2"))
            commit(root, "Revise rule")
            newer = guide.review(next_project["meta"], root)
            self.assertEqual(newer["changes"][0]["change"], "Updated")
            (root / "standards/retired").mkdir()
            rule.rename(root / "standards/retired/gaps.md")
            commit(root, "Retire rule")
            self.assertEqual(guide.review(next_project["meta"], root)["changes"][0]["change"], "Retired")
            self.assertFalse(guide.review(next_project["meta"], root)["accepted"])
            self.assertEqual(snap(existing), before)

    def test_starter_pages_and_copied_evidence_cannot_promote_each_other(self):
        for folder in self.sources.iterdir():
            knowledge.dump(folder / "standards.json", '{"private":"never collect this"}')
            knowledge.dump(folder / "docs/notes/copied.md", "Same copied practice.")
            commit(folder, "Starter content")
        for name in ["README.md", "docs/notes/copied.md"]:
            self.keys = [f"{p.name}:{name}" for p in self.sources.iterdir()]
            with self.assertRaisesRegex(ValueError, "distinct primary"):
                hub.sync(self.root, ask=self.model)
        self.assertFalse(knowledge.rules(self.root, "main"))

    def test_discovery_follows_evidence_without_treating_a_miss_as_absence(self):
        data = {
            "topics": {
                "shift": {
                    "title": "Morning handoff",
                    "summary": "Report",
                    "sources": ["a:README.md", self.keys[0]],
                },
                "gaps": {"title": "Missing input", "summary": "Hold", "sources": [self.keys[0]]},
                "unrelated": {"title": "Legacy", "summary": "Archived", "sources": ["a:README.md"]},
            }
        }
        with patch.object(guide, "read", return_value=data):
            hit = guide.guidance(self.root, "main", "analysis", "Morning")
            self.assertEqual([t["id"] for t in hit["topics"]], ["shift", "gaps"])
            self.assertIn(self.keys[0], " ".join(guide.report(hit)))
            miss = guide.guidance(self.root, "main", "analysis", "Staff depots")
            self.assertEqual(miss["topics"], [])
            result = " ".join(guide.report(miss))
            self.assertIn("wiki/index.md", result)
            self.assertIn("Missing input", result)

    def test_guide_and_test_links_are_pinned_and_follow_code_only_updates(self):
        source = self.sources / "order-forecast"
        root = self.root
        code = source / "src/model.py"
        check = source / "tests/test_model.py"
        knowledge.dump(code, "raise AssertionError('never collect this')\n")
        knowledge.dump(check, "never collect this")
        knowledge.dump(
            source / "docs/wiki.md",
            "# Project\n\n## Model\n\nRows outside the date window are ignored. [Code](../src/model.py) [Test](../tests/test_model.py)",
        )
        commit(source, "Document the project implementation and tests")
        self.curate()
        original = git(source, "rev-parse", "HEAD")
        first = knowledge.view(root, "main", "wiki/project-sources.md")
        self.assertNotIn("never collect this", first)
        self.assertIn("tests/test_model.py", first)
        self.assertIn(original[:8], first)
        check.write_text("new uncommitted test")
        self.assertIn("No model", hub.sync(root, ask=self.model))
        commit(source, "Change only a documented test")
        branch = hub.sync(root, ask=self.model)
        self.assertEqual(self.calls, 1)
        self.assertEqual(first, knowledge.view(root, "main", "wiki/project-sources.md"))
        self.assertIn(
            git(source, "rev-parse", "HEAD")[:8], knowledge.view(root, branch, "wiki/project-sources.md")
        )
        git(root, "merge", "--ff-only", branch)
        check.unlink()
        check.symlink_to("../src/model.py")
        commit(source, "Replace the test with a symlink")
        proposal = hub.sync(root, ask=self.model)
        new_page = knowledge.view(root, proposal, "wiki/project-sources.md")
        self.assertNotIn("tests/test_model.py", new_page)
        self.assertIn("src/model.py", new_page)
        self.assertEqual(self.calls, 1)

    def test_templates_are_pinned_and_inputs_are_not_code(self):
        root = self.root
        # Working files are not published templates.
        (root / "templates/base/README.md.tmpl").write_text("unpublished")
        (root / "templates/portable.json").write_text("unpublished")
        with (
            patch.object(creator, "ROOT", root),
            patch.object(creator, "config", lambda: knowledge.config(root)),
        ):
            req = {
                "name": "daily-count",
                "owner": "Team",
                "type": "analysis",
                "purpose": 'Check "daily" {{name}} for operators 🧪.',
            }
            preview = creator.plan(req)
            files = preview["files"]
            self.assertIn(req["purpose"], files["README.md"])
            self.assertEqual(tomllib.loads(files["pyproject.toml"])["project"]["description"], req["purpose"])
            self.assertNotIn("unpublished", files["README.md"])
            self.assertEqual(preview["meta"]["standards"], {})
            for bad in ("../outside", "class", "a--b", "ABC", "a/", "x", "name-", "1project"):
                with self.assertRaises(ValueError):
                    creator.plan(dict(req, name=bad))

    def test_bad_portable_output_is_never_written(self):
        for unsafe in ("../outside.py", "src/../../other.py", ".git/config", "standards.json", "run.sh"):
            with self.subTest(unsafe=unsafe), self.assertRaisesRegex(ValueError, "Invalid DS starter path"):
                creator.render("main", [], {"package": "qa"}, {"files": {unsafe: "bad"}})

    def test_standard_is_a_markdown_move_not_a_second_copy(self):
        self.curate()
        r = self.root
        b = hub.propose("gaps", r)
        self.assertEqual(
            knowledge.view(r, "main", "standards/proposed/gaps.md"),
            knowledge.view(r, b, "standards/accepted/gaps.md"),
        )
        knowledge.dump(r / "standards/accepted/gaps.md", knowledge.view(r, b, "standards/accepted/gaps.md"))
        commit(r, "Duplicate status")
        with self.assertRaisesRegex(ValueError, "Ambiguous policy"):
            knowledge.check(r, "HEAD")

    @patch.dict(os.environ, GIT_ALLOW_PROTOCOL="file", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    def test_two_workstations_share_only_merged_knowledge(self):
        # Use a real Git server directory in a temporary workspace. No host API or network.
        author = self.root
        remote = author.parent / "shared.git"
        reader = author.parent / "coworker"
        git(author, "clone", "--quiet", "--bare", "--no-local", str(author), str(remote))
        git(author, "clone", "--quiet", "--no-local", str(remote), str(reader))
        git(reader, "switch", "-qc", "work-in-progress")
        (reader / "wiki/index.md").write_text("Uncommitted personal draft")
        head = git(reader, "rev-parse", "HEAD")
        (reader / ".git/FETCH_HEAD").write_text("leave this alone")
        git(
            reader,
            "config",
            "url." + remote.as_uri() + ".insteadOf",
            f"{GITLAB}/demo/team/knowledge.git",
        )
        cfg = reader / "knowledge.toml"
        cfg.write_text(
            cfg.read_text()
            .replace("[knowledge]", '[knowledge]\nrepository="demo/team/knowledge"')
            .replace('"local"', '"gitlab"')
        )
        receipt = {"scaffold": "ml-pipeline", "purpose": "daily deliveries", "standards": {}}
        self.assertEqual(guide.review(receipt, reader)["topics"], [])
        self.curate()
        proposal = hub.propose("gaps", author)
        git(author, "push", "-q", str(remote), "main", proposal)
        info = guide.review(receipt, reader)
        self.assertEqual(info["topics"][0]["id"], "daily")
        self.assertEqual(info["accepted"], [])
        self.assertNotIn(git(author, "rev-parse", proposal), git(reader, "rev-list", "--all").splitlines())

        req = {
            "name": "daily-shift",
            "type": "ml-pipeline",
            "owner": "Team",
            "purpose": "Daily deliveries",
            "provider": "gitlab",
        }
        with (
            patch.object(creator, "ROOT", reader),
            patch.object(creator, "config", lambda: knowledge.config(reader)),
        ):
            before = creator.plan(req)
            self.assertNotIn("tests/test_gaps.py", before["files"])
            git(author, "merge", "--ff-only", proposal)
            git(author, "push", "-q", str(remote), "main")
            with self.assertRaisesRegex(ValueError, "Preview again"):
                creator.create_project(dict(req, digest=before["digest"]))
            current = guide.review(receipt, reader)
            self.assertEqual(current["changes"][0]["change"], "New")
            after = creator.plan(req)
            self.assertEqual(after["accepted"], current["accepted"])
            self.assertEqual(after["revision"], git(author, "rev-parse", "main"))
            self.assertIn("tests/test_gaps.py", after["files"])
            self.assertIn(
                f"{GITLAB}/demo/team/knowledge/-/blob/main/standards/accepted/gaps.md",
                after["files"]["docs/wiki.md"],
            )
            self.assertEqual(git(reader, "rev-parse", "main"), head)
            self.assertEqual(git(reader, "branch", "--show-current"), "work-in-progress")
            self.assertEqual((reader / "wiki/index.md").read_text(), "Uncommitted personal draft")
            self.assertEqual((reader / ".git/FETCH_HEAD").read_text(), "leave this alone")
            remote.rename(author.parent / "offline.git")
            with self.assertRaisesRegex(ValueError, "latest approved"):
                guide.review(receipt, reader)

    @patch.dict(os.environ, GIT_ALLOW_PROTOCOL="file", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    def test_github_reader_uses_configured_branch_without_pages(self):
        root = self.root
        remote = root.parent / "knowledge.git"
        git(root, "branch", "stable")
        git(root, "clone", "-q", "--bare", "--no-local", str(root), str(remote))
        git(root, "config", "url." + remote.as_uri() + ".insteadOf", "https://github.com/team/knowledge.git")
        self.curate()
        git(root, "push", "-q", str(remote), "main")
        config = root / "knowledge.toml"
        config.write_text(
            config.read_text()
            .replace('branch="main"', 'branch="stable"\nrepository="team/knowledge"')
            .replace('provider="local"', 'provider="github"')
        )
        with (
            patch.object(creator, "ROOT", root),
            patch.object(creator, "config", lambda: knowledge.config(root)),
        ):
            req = {"type": "analysis", "name": "example-report", "purpose": "Daily deliveries", "owner": "Team"}
            preview = creator.plan(req)
            self.assertEqual(preview["revision"], git(root, "rev-parse", "stable"))
            self.assertFalse(preview["related"])
            self.assertIn(
                "https://github.com/team/knowledge/blob/stable/wiki/index.md", preview["files"]["docs/wiki.md"]
            )
            git(root, "push", "-q", str(remote), "main:stable")
            self.assertEqual(creator.plan(req)["related"], ["Daily"])


class Providers(unittest.TestCase):
    @patch.dict(
        os.environ, KNOWLEDGE_SOURCE_TOKEN="mock", KNOWLEDGE_CREATE_TOKEN="mock", KNOWLEDGE_REVIEW_TOKEN="mock"
    )
    def test_protocols(self):
        for provider in ["github", "gitlab"]:
            gh = provider == "github"
            source = Host(provider, "source")
            with self.assertRaises(ValueError):
                source.request("/projects", {})
            org = "acme" if gh else "acme/team"
            repo = org + "/alpha"
            record = {"id": 7, "default_branch": "stable", "full_name": repo, "path_with_namespace": repo}
            responses = [[record], {"commit": {"sha": "abc", "id": "abc"}}]
            with patch.object(source, "request", side_effect=responses) as calls:
                self.assertEqual(next(iter(source.projects(org)))[:3], (repo, "stable", "abc"))
                self.assertIn(
                    "/orgs/acme/repos" if gh else "/groups/acme%2Fteam/projects",
                    calls.call_args_list[0].args[0],
                )
            entries = [
                {"type": "blob", "mode": "100644", "path": "README.md", "id": "A", "sha": "A"},
                {"type": "blob", "mode": "120000", "path": "link"},
            ]
            with patch.object(source, "request", return_value={"tree": entries} if gh else entries):
                self.assertEqual(source.tree("/repo", "abc"), {"README.md": "A"})
            create = Host(provider, "create")
            responses = (
                [{"full_name": repo, "private": True}]
                if gh
                else [{"full_path": org, "id": 12}, {"path_with_namespace": repo, "visibility": "private"}]
            )
            with patch.object(create, "request", side_effect=responses) as calls:
                self.assertEqual(create.provision(org, "alpha", "private", "description"), repo)
                self.assertTrue(
                    calls.call_args.args[1].get("private")
                    if gh
                    else calls.call_args.args[1]["visibility"] == "private"
                )
            review = Host(provider, "review")
            with patch.object(review, "request", return_value={"html_url": "pr", "web_url": "mr"}) as calls:
                self.assertEqual(
                    review.review(repo, "curate/x", "main", "topic", "review"), "pr" if gh else "mr"
                )
                self.assertIn("/pulls" if gh else "/merge_requests", calls.call_args.args[0])
