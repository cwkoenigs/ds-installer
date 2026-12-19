"""Two real Git databases and a simulated host API. No external network or tokens."""

import base64
import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_operations import clone_layout, commit

import guide
import knowledge as k
import providers
import team


class Delivery(unittest.TestCase):
    @patch.dict(
        os.environ,
        GIT_ALLOW_PROTOCOL="file",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        KNOWLEDGE_REVIEW_TOKEN="test",
        KNOWLEDGE_SOURCE_TOKEN="test",
    )
    def test_lost_review_api_response_retries_without_second_push_on_both_hosts(self):
        for provider in ("github", "gitlab"):
            with self.subTest(provider=provider):
                self.exercise(provider)

    def exercise(self, provider):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            author = clone_layout(base / "author")
            remote = base / "server.git"
            reader = base / "reader"
            gh = provider == "github"
            group = "studio" if gh else "org/engineering"
            target = group + "/knowledge"
            source = group + "/measurements"
            config = author / "knowledge.toml"
            config.write_text(
                f'[knowledge]\nbranch="main"\nrepository="{target}"\nurl=""\n[collection]\nnamespace="{group}"\nprovider="{provider}"\nrepositories=["{source}"]\n[creation]\ndirectory="../projects"\n'
            )
            commit(author, "Configure host")
            orig = k.published(author)
            k.git(base, "clone", "-q", "--bare", "--no-local", str(author), str(remote))
            k.git(base, "clone", "-q", "--no-local", str(remote), str(reader))
            url = k.repository_url(k.config(author)) + ".git"
            for root in (author, reader):
                k.git(root, "config", "url." + remote.as_uri() + ".insteadOf", url)
            content = b"# Replays\n\nUse a stable batch key."
            oid = hashlib.sha1(b"blob " + str(len(content)).encode() + b"\0" + content).hexdigest()
            reviews = []
            attempted = []

            def api(host, path, payload=None):
                if payload is not None:
                    self.assertEqual(host.role, "review")
                    attempted.append(payload)
                    if len(attempted) == 1:
                        raise TimeoutError("Simulated loss after successful Git push")
                    name = payload["head" if gh else "source_branch"]
                    reviews.append(
                        {
                            "head": {"repo": {"full_name": target}, "ref": name},
                            "source_branch": name,
                            "html_url": "PR1",
                            "web_url": "MR1",
                        }
                    )
                    return reviews[-1]
                if host.role == "review":
                    if "/branches/" in path:
                        return {"protected": True, "commit": {"sha": orig, "id": orig}}
                    if "/pulls?" in path or "/merge_requests?" in path:
                        return reviews
                    return {
                        "private": True,
                        "visibility": "private",
                        "full_name": target,
                        "path_with_namespace": target,
                        "default_branch": "main",
                    }
                if "/branches/" in path:
                    return {"commit": {"sha": "a" * 40, "id": "a" * 40}}
                if "/tree" in path:
                    rows = [
                        {
                            "path": "docs/notes/batches.md",
                            "mode": "100644",
                            "type": "blob",
                            "sha": oid,
                            "id": oid,
                        }
                    ]
                    return {"tree": rows} if gh else rows
                if "/blobs/" in path:
                    return {
                        "encoding": "base64",
                        "content": base64.b64encode(b"# Replays\n\nUse a stable batch key.").decode(),
                    }
                return {
                    "id": 10,
                    "full_name": source,
                    "path_with_namespace": source,
                    "default_branch": "trunk",
                }

            with (
                patch.dict(os.environ, KNOWLEDGE_HOST=provider, KNOWLEDGE_REPO=target),
                patch.object(providers.Host, "request", api),
                patch.object(team, "ROOT", author),
            ):
                with self.assertRaises(TimeoutError):
                    team.maintain(True)
                self.assertFalse(guide.review({"scaffold": "analysis", "purpose": "Replays"}, reader)["topics"])
                original_branch = k.git(
                    remote, "for-each-ref", "--format=%(refname:short)", "refs/heads/curate"
                )
                old = k.git(remote, "rev-parse", original_branch)
                # Recreate a cold runner after the lost API call.
                cold = base / "cold"
                k.git(base, "clone", "-q", "--single-branch", "--no-local", str(remote), str(cold))
                k.git(cold, "config", "url." + remote.as_uri() + ".insteadOf", url)
                with patch.object(team, "ROOT", cold):
                    self.assertEqual(team.maintain(True), "PR1" if gh else "MR1")
                    self.assertIn("Existing review", team.maintain(True))
                self.assertEqual(k.git(remote, "rev-parse", original_branch), old)
                self.assertEqual(len(reviews), 1)
                self.assertEqual(k.git(remote, "rev-parse", "main"), orig)
                k.git(author, "merge", "--ff-only", original_branch)
                k.git(author, "push", "-q", str(remote), "main")
                result = guide.review({"scaffold": "analysis", "purpose": "Replays"}, reader)
                self.assertIn("stable batch key", result["topics"][0]["summary"])
                self.assertEqual(k.git(reader, "rev-parse", "HEAD"), orig)
