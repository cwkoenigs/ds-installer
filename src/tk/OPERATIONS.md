# Recovery and maintenance

Run from a trusted, up-to-date knowledge checkout. The default branch is the source of truth; a pending repair does not publish itself.

| Failure | Automatic behavior | Recovery or escalation |
|---|---|---|
| Transient 429, timeout or server error | Bounded retries for safe reads, never blind retries of a write | The next scheduled job rechecks the same source revisions. Check host status if failures persist. |
| Duplicate or overlapping run | Deterministic branch identity, existing review check and serialized CI job | Resolve any older review. Inspect unknown remote branches instead of force-pushing. |
| Missing or incorrect derived index | Maintenance proposes a repair from the checked manifest | Review the repair diff. Only the two generated indexes are rebuilt. |
| Broken local site asset, absent search index or damaged render | Workstation verifies file hashes and rebuilds the served site from Git on the next page request | Use `python3.12 team.py doctor --site --repair` to rebuild the static copy with Zensical installed. |
| Invalid replacement build | Validate search, navigation and local-only exclusions before replacing a known-good site | Fix the bad input; rebuild. No new version is promoted on failure. |
| Source disappeared, login expired, private scope changed | Stop without guessing a deletion or presenting a stale lookup as current | Restore access and rerun. Retirement requires a deliberate reviewed migration. |
| Suspected credential, duplicate standard, bad manifest, missing authoritative topic or malformed rule | Stop; do not infer policy, rewrite history or fabricate evidence | Investigate the commit. Revert via a reviewed branch and rotate any exposed credential at its issuer. |
| Old, ambiguous or competing practices | Show source state, revision and review warnings. Exclude expired and retired references from recommendations. | An owner resolves meaning. Matching labels are a signal, not semantic conflict detection. |

## Routine commands

- `python3.12 team.py doctor`: local snapshot health and review warnings. Add `--online` to exercise actual host reads. Add `--site` to verify the generated site.
- `python3.12 team.py maintain`: prepare a repair or collection branch, without pushing. `--submit` is the CI path. A blocked or failed command exits nonzero. Treat failed jobs as alerts; route the host's pipeline-failure notifications to the owning team.
- `python3.12 team.py doctor --repair`: create an isolated repair branch when generated indexes drift. A pending repair returns status 2 until reviewed and merged. No source repositories, uncommitted edits, access permissions or standards are changed.
- `python3.12 team.py check` and `python3.12 team.py build`: validate content, then build. Use `python3.12 -m unittest discover -s tests` for the regression suite.

## Rollback

Pause collection by disabling KNOWLEDGE_ENABLED. Record the failing revision and the last known good commit from the home page or deployment record. Restore the previous protected site deployment if needed. Create a review branch from the latest main, use `git revert` on the bad commit, check the diff and validation results, and merge through normal review. Do not reset a shared branch. Confirm the site revision, search and reader output, then resume collection. Back up the private repository including history and periodically verify a restore into an isolated private directory. Protect backup access like the original.

The repair boundary is deliberate: no background agent edits its own source code, authorizes access, approves its own work, or claims an unavailable source is correct.
