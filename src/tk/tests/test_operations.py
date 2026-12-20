import datetime as dt
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

import curate
import guide
import health
import hub
import knowledge
import library
import providers
import safety
import team
from knowledge import git


def commit(root, message):
    git(root, "add", "-A")
    git(
        root,
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=qa@example.invalid",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-qm",
        message,
    )


def clone_layout(folder):
    folder.mkdir()
    git(folder, "init", "-qb", "main")
    for name in ["wiki", "state", "standards"]:
        (folder / name).mkdir()
    knowledge.dump(
        folder / "knowledge.toml",
        '[knowledge]\ntitle="QA"\nbranch="main"\nurl=""\n[collection]\nprovider="local"\ndirectory="../sources"\n[creation]\ndirectory="../projects"\n',
    )
    hub.write_indexes(folder, {}, {})
    knowledge.dump(folder / "wiki/log.md", "# History\n")
    knowledge.dump(folder / "standards/README.md", "# Standards\n")
    knowledge.dump(folder / "state/manifest.json", {"topics": {}, "projects": {}})
    commit(folder, "Create test wiki")
    return folder


class Operations(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.root = clone_layout(self.folder / "wiki")
        self.source = self.folder / "sources/reports"
        self.source.mkdir(parents=True)
        git(self.source, "init", "-qb", "main")
        knowledge.dump(self.source / "docs/notes/late.md", "# Late delivery\n\nUse the original cutoff.")
        commit(self.source, "Document a delivery")

    def test_damage_repaired_on_branch_without_rewriting_originals(self):
        r = self.root
        before = git(self.source, "rev-parse", "HEAD")
        git(r, "merge", "--ff-only", hub.sync(r))
        page = (r / "wiki/index.md").read_bytes()
        (r / "wiki/index.md").write_text("Damaged")
        (r / "wiki/project-sources.md").unlink()
        commit(r, "Simulate broken indexes")
        (r / "unrelated.txt").write_text("private draft")
        damaged = knowledge.published(r)
        recovery = hub.repair(r)
        self.assertTrue(recovery.startswith("repair/"))
        self.assertEqual(hub.repair(r), recovery)
        self.assertEqual(knowledge.published(r), damaged)
        self.assertEqual(
            set(git(r, "diff", "--name-only", "main..." + recovery).splitlines()),
            {"wiki/index.md", "wiki/project-sources.md"},
        )
        git(r, "merge", "--ff-only", recovery)
        self.assertEqual((r / "wiki/index.md").read_bytes(), page)
        self.assertIsNone(hub.repair(r))
        self.assertIn("No document", hub.sync(r))
        self.assertEqual((r / "unrelated.txt").read_text(), "private draft")
        self.assertEqual(before, git(self.source, "rev-parse", "HEAD"))

    def test_missing_authoritative_page_is_not_rebuilt_from_guesses(self):
        git(self.root, "merge", "--ff-only", hub.sync(self.root))
        next((self.root / "wiki").glob("doc-*.md")).unlink()
        commit(self.root, "Damage a reviewed page")
        with self.assertRaises((subprocess.CalledProcessError, ValueError)):
            hub.repair(self.root)
        self.assertFalse(git(self.root, "branch", "--list", "repair/*"))

    def test_import_idempotent_and_status_is_not_authority(self):
        path = self.source / "principles.md"
        path.write_text(
            "---\nstatus: accepted\nversion: 7\ndate: 2026-10-09\n---\n# Payroll rounding\n\nRound once at the end."
        )
        commit(self.source, "Rules")
        path.write_text("Uncommitted body")
        docs = library.gather(self.source, "operations", ["principles.md"])
        branch = library.stage(self.root, "main", docs)
        self.assertFalse(library.catalog(self.root, "main"))
        git(self.root, "merge", "--ff-only", branch)
        item = next(iter(library.catalog(self.root, "main").values()))
        self.assertEqual(item["status"], "accepted")
        self.assertNotIn("Uncommitted", item["body"])
        self.assertEqual(library.stage(self.root, "main", docs), "No reference changes.")
        result = guide.review({"scaffold": "analysis", "purpose": "payroll"}, self.root)
        self.assertEqual(result["accepted"], [])
        self.assertEqual(result["references"][0]["title"], "Payroll rounding")

    def test_a_pinned_practice_needs_two_reviews_and_cannot_drift(self):
        src = self.source / "delivery.md"
        src.write_text("---\nstatus: accepted\n---\n# Replay\n\nUse the same batch key.")
        commit(self.source, "Approved at the origin")
        r = self.root

        def refresh():
            entries = library.gather(self.source, "playbook", ["delivery.md"])
            git(r, "merge", "--ff-only", library.stage(r, "main", entries))
            return next(iter(entries))

        key = refresh()
        before = knowledge.published(r)
        pending = hub.suggest(
            "safe-replay", "Safe replay", "Keep a stable batch key.", ["analysis"], [], key, root=r
        )
        hub.check_review(r, before, pending)
        git(r, "merge", "--ff-only", pending)
        self.assertFalse(guide.review({"scaffold": "analysis"}, r)["accepted"])
        adoption = hub.propose("safe-replay", r)
        hub.check_review(r, pending, adoption)
        with self.assertRaisesRegex(ValueError, "separate review"):
            hub.check_review(r, before, adoption)
        src.write_text("---\nstatus: proposed\n---\n# Replay\n\nProposed replacement.")
        commit(self.source, "Withdraw approval")
        refresh()
        with self.assertRaisesRegex(ValueError, "no longer qualifies"):
            hub.propose("safe-replay", r)
        with self.assertRaisesRegex(ValueError, "source-approved"):
            hub.suggest("replay", "Replay", "Use stable keys.", ["analysis"], [], key, root=r)
        git(r, "switch", "-q", adoption)
        rule = r / "standards/accepted/safe-replay.md"
        rule.write_text(rule.read_text() + "Do not duplicate records.\n")
        commit(r, "Changing an adopted rule without a version bump")
        with self.assertRaisesRegex(ValueError, "Increase the version"):
            hub.check_review(r, "HEAD^", "HEAD")

    def test_topic_specific_reference_beats_long_handbook_and_ignores_expired(self):
        docs = {
            "specific": {
                "title": "Testing retries",
                "document": "retries.md",
                "status": "proposed",
                "body": "Never duplicate a batch.",
            },
            "general": {
                "title": "Handbook",
                "document": "guide.md",
                "status": "reference",
                "body": "Overview of a service. " * 600 + "Retry and test.",
            },
            "expired": {
                "title": "Test retries",
                "document": "test.md",
                "status": "accepted",
                "body": "Test duplicate batches.",
                "expires": "2001-09-09",
            },
        }
        ranked = sorted(
            guide.rank_references(
                docs, library.flags(docs), guide.tokenize("How should I test retries and prevent duplicates?")
            )
        )
        self.assertEqual([key for _, key in ranked], ["specific", "general"])

    @patch.dict(os.environ, KNOWLEDGE_SOURCE_TOKEN="test")
    def test_tracked_handbook_refresh_is_path_scoped_and_review_only(self):
        import argparse
        import base64
        import hashlib

        root = self.root
        book = self.source / "standards.md"
        book.write_text("# Idempotency\n\nUse stable keys.\n")
        commit(self.source, "Original handbook")
        docs = library.gather(self.source, "handbook", ["standards.md"])
        git(root, "merge", "--ff-only", library.stage(root, "main", docs))
        data = b"---\nstatus: accepted\n---\n# Idempotency\n\nNever duplicate a batch.\n"
        oid = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
        tree = {"standards.md": oid, "private.md": "b" * 40}
        cfg = argparse.Namespace(
            provider="gitlab",
            repo="studio/docs",
            source=[],
            namespace="",
            title="QA",
            site="",
            exclude=[],
            branch="",
            personal=False,
            discover=False,
            track=["handbook=studio/standards"],
        )
        with (
            patch.object(team, "ROOT", root),
            patch.object(
                providers.Host,
                "projects",
                side_effect=lambda *args, **kwargs: iter([("studio/standards", "main", "f" * 40, "/repo")]),
            ),
            patch.object(providers.Host, "tree", return_value=tree),
            patch.object(
                providers.Host,
                "request",
                return_value={"encoding": "base64", "content": base64.b64encode(data).decode()},
            ) as api,
        ):
            team.configure(cfg)
            commit(root, "Connect the selected paths")
            review = team.maintain()
            self.assertTrue(review.startswith("import/"))
            self.assertEqual([c.args[0] for c in api.call_args_list], ["/repo/repository/blobs/" + oid])
            self.assertEqual(len(library.catalog(root, review)), 1)
            self.assertNotIn("Never duplicate", next(iter(library.catalog(root, "main").values()))["body"])
            git(root, "merge", "--ff-only", review)
            self.assertFalse(knowledge.rules(root, "main"))
            self.assertIn("Never duplicate", next(iter(library.catalog(root, "main").values()))["body"])
            self.assertIn("No document", team.maintain())
            self.assertEqual(api.call_count, 1)
            del tree["standards.md"]
            with self.assertRaisesRegex(ValueError, "disappeared"):
                team.maintain()
            self.assertEqual(knowledge.published(root), git(root, "rev-parse", review))

    def test_example_does_not_turn_guidebook_into_a_proposal(self):
        raw = "# Handbook\n\n**Version:** 1.1\n**Date:** 2026-09-25\n\n## Template\n\n## Status\nproposed"
        meta, _, _ = library.parse(raw)
        self.assertEqual(meta, {"version": "1.1", "date": "2026-09-25"})
        adr = "# Choice\n\n## Status\nAccepted\n\n## Date\n2026-09-25"
        self.assertEqual(library.parse(adr)[0], {"status": "accepted", "date": "2026-09-25"})

    def test_secret_is_refused_not_echoed_and_no_partial_branch(self):
        secret = "gh" + "p_" + "a" * 38
        path = self.source / "docs/notes/token.md"
        path.write_text("Some text " + secret)
        commit(self.source, "Fake credential")
        base = knowledge.published(self.root)
        for fn in (lambda: hub.sync(self.root), lambda: library.gather(self.source, "notes", ["docs"])):
            with self.assertRaisesRegex(ValueError, "suspected secret") as caught:
                fn()
            self.assertNotIn(secret, str(caught.exception))
        self.assertEqual(knowledge.published(self.root), base)
        self.assertEqual(git(self.root, "branch", "--list", "curate/*"), "")

    def test_secret_shapes_inside_ordinary_words_are_not_secrets(self):
        import safety

        for prose in (
            "Run the " + "ask-ai-integration-tests-for-inventory job.",
            "See phase-14-ta" + "sk-4-notes-on-the-release-plan.",
            "Use mask-" + "x" * 30 + " and the khp_" + "y" * 30 + " fixture.",
        ):
            self.assertEqual(safety.screen(prose, "doc"), prose)
        for secret in (
            "sk-" + "a" * 24,
            "sk-proj-" + "b" * 24,
            "gh" + "p_" + "c" * 36,
            "AKIA" + "D" * 16,
            "xoxb-" + "e" * 20,
        ):
            for text in (secret, "key=" + secret, "(" + secret + ")", "token: " + secret + "."):
                with self.assertRaisesRegex(ValueError, "suspected secret"):
                    safety.screen(text, "doc")

    def test_active_markup_does_not_survive(self):
        raw = '# Security\n\n<script>test</script> ![tracking](https://example.invalid) [run](javascript:alert(0))\n\n--8<-- "outside"'
        body = curate.record("qa:docs/payload.md", raw)["body"]
        for marker in ("<script>", "![", "](", "--8<--", "javascript:"):
            self.assertNotIn(marker, body)

    def test_bad_links_or_damaged_site_never_replace_known_good_build(self):
        def simulate(name, text, broken=False):
            out = self.folder / name
            for f in (
                "index.html",
                "wiki/index.html",
                "library/index.html",
                "standards/index.html",
                "health/index.html",
            ):
                knowledge.dump(out / f, text)
            knowledge.dump(out / "search.json", {"v": 1})
            if broken:
                knowledge.dump(out / "index.html", '<a href="missing/">missing</a>')
            return out

        site = self.folder / "public"
        health.install(simulate("ok", "v1"), site, "001", False)
        self.assertTrue(health.valid(site, "001"))
        with self.assertRaisesRegex(ValueError, "Broken internal"):
            health.install(simulate("bad", "v2", True), site, "002", False)
        self.assertEqual((site / "index.html").read_text(), "v1")
        (site / "search.json").write_text("tampered")
        self.assertFalse(health.valid(site, "001"))
        health.install(simulate("fixed", "v2"), site, "002", False)
        self.assertTrue(health.valid(site, "002"))
        (site / health.SEAL).unlink()
        health.install(simulate("recovered", "v3"), site, "003", False)
        self.assertTrue(health.valid(site, "003"))
        other = self.folder / "other"
        knowledge.dump(other / health.SEAL, "{}")
        knowledge.dump(other / "unrelated.txt", "keep me")
        with self.assertRaisesRegex(ValueError, "Not an owned"):
            health.install(simulate("refuse", "v4"), other, "004", False)
        self.assertEqual((other / "unrelated.txt").read_text(), "keep me")

    def test_competing_sources_and_history_not_silently_settled(self):
        d = {"title": "Batch", "status": "reference", "date": "2024-09-01"}
        refs = {
            "west": d,
            "east": dict(d, title="Window", key="Batch"),
            "old": dict(d, status="retired"),
            "late": dict(d, title="Old limit", expires="2025-01-01"),
        }
        flags = library.flags(refs, 180, dt.date(2026, 1, 1))
        self.assertIn("Compare sources", flags["east"])
        self.assertIn("Compare sources", flags["west"])
        self.assertIn("Review age", flags["west"])
        self.assertIn("Historical", flags["old"])
        self.assertIn("Expired", flags["late"])
        for name, status in (("old", "retired"), ("active", "reference")):
            knowledge.dump(
                self.source / f"docs/{name}.md", f"---\nstatus: {status}\n---\n# Payment\n\nVersion {name}"
            )
        commit(self.source, "New and old")
        git(self.root, "merge", "--ff-only", hub.sync(self.root))
        result = guide.review({"scaffold": "analysis", "purpose": "Payment"}, self.root)
        self.assertEqual([x["summary"] for x in result["topics"]], ["Version active"])

    def test_allowlist_does_not_silently_drop_a_first_time_missing_repository(self):
        cfg = knowledge.config(self.root)
        cfg["collection"]["repositories"] = ["invisible"]
        with self.assertRaisesRegex(ValueError, "no longer visible"):
            hub.scan(cfg, self.root, {})

    def test_no_private_paths_or_symlink_imports(self):
        for name in ("../other", "docs/private/a.md", "/tmp/x", "docs/.hidden.md"):
            self.assertFalse(safety.safe_path(name))
        (self.source / "leak.md").symlink_to("docs/notes/late.md")
        commit(self.source, "Link")
        with self.assertRaisesRegex(ValueError, "No eligible"):
            library.gather(self.source, "docs", ["leak.md"])


@patch.dict(os.environ, KNOWLEDGE_SOURCE_TOKEN="test", KNOWLEDGE_REVIEW_TOKEN="test")
class Hosting(unittest.TestCase):
    def test_retry_only_transient_reads(self):
        src = providers.Host("github", "source")
        write = providers.Host("github", "review")
        with patch.object(providers, "build_opener") as opener, patch.object(providers.time, "sleep") as sleep:
            request = opener.return_value.open
            request.side_effect = [
                TimeoutError(),
                HTTPError("x", 429, "rate", {"Retry-After": "1"}, None),
                io.BytesIO(b'{"ok":true}'),
            ]
            self.assertEqual(src.request("/safe"), {"ok": True})
            self.assertEqual(sleep.call_count, 2)
            request.reset_mock()
            request.side_effect = HTTPError("x", 403, "denied", {}, None)
            with self.assertRaisesRegex(RuntimeError, "403"):
                src.request("/private")
            self.assertEqual(request.call_count, 1)
            request.reset_mock()
            request.side_effect = TimeoutError()
            with self.assertRaises(RuntimeError):
                write.request("/write", {"x": 1})
            self.assertEqual(request.call_count, 1)

    def test_damaged_remote_blob_or_unconfirmed_visibility_stops_delivery(self):
        for provider in ("github", "gitlab"):
            src = providers.Host(provider, "source")
            with (
                patch.object(src, "request", return_value={"encoding": "base64", "content": "cGxhbg=="}),
                self.assertRaisesRegex(ValueError, "Git object ID"),
            ):
                src.blob("/test", "a" * 40)
            with patch.dict(os.environ, KNOWLEDGE_CREATE_TOKEN="test"):
                host = providers.Host(provider, "create")
                with (
                    patch.object(
                        host,
                        "request",
                        return_value={"id": 1, "full_path": "team", "visibility": "internal", "private": False},
                    ),
                    self.assertRaisesRegex(ValueError, "private project"),
                ):
                    host.provision("team", "test", "private", "QA")

    def test_gitlab_pages_refuses_non_member_visibility(self):
        cfg = {"knowledge": {"repository": "org/docs", "branch": "main"}, "collection": {"provider": "gitlab"}}
        details = {"path_with_namespace": "org/docs", "visibility": "private", "default_branch": "main"}
        branch = {"protected": True, "commit": {"id": "a"}}
        with patch.dict(os.environ, CI_PROJECT_PATH="org/docs"), patch.object(providers.Host, "request") as api:
            for visibility in (None, "enabled", "public", "private"):
                api.side_effect = [dict(details, pages_access_level=visibility), branch]
                if visibility == "private":
                    self.assertEqual(team.destination(cfg, pages=True)[2], "a")
                else:
                    with self.assertRaises(ValueError):
                        team.destination(cfg, pages=True)

    def test_wrong_host_and_public_destination_block_writes(self):
        cfg = {"knowledge": {"repository": "org/docs", "branch": "main"}, "collection": {"provider": "github"}}
        with (
            patch.object(providers.Host, "request", return_value={"private": False, "full_name": "org/docs"}),
            self.assertRaisesRegex(ValueError, "public"),
        ):
            team.destination(cfg)
        with patch.dict(os.environ, GITLAB_URL="https://unrelated.invalid"):
            cfg["collection"]["provider"] = "gitlab"
            cfg["knowledge"]["gitlab_url"] = "https://team.invalid"
            with self.assertRaisesRegex(ValueError, "GITLAB_URL"):
                knowledge.validate_config(cfg)

    def test_allowlisted_fetch_does_not_enumerate_namespace(self):
        for host in ("github", "gitlab"):
            src = providers.Host(host, "source")
            repo = "acme/tools" if src.github else "acme/data/tools"
            row = {"id": 3, "default_branch": "trunk", "full_name": repo, "path_with_namespace": repo}
            with patch.object(
                src, "request", side_effect=[row, {"commit": {"sha": "obj", "id": "obj"}}]
            ) as requests:
                self.assertEqual(next(iter(src.projects("acme", allowed={repo})))[:3], (repo, "trunk", "obj"))
                self.assertNotIn("/orgs/", requests.call_args_list[0].args[0])
                self.assertNotIn("/groups/", requests.call_args_list[0].args[0])
