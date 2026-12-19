# How team knowledge moves

A project owns its evidence. The wiki connects projects, and people decide which practices become standards.

## Start with the question

[Check guidance](guide.md) for your project type or search for a process, data source or error. Compare [reference material](library/index.md) with [accepted standards](standards/index.md). Source approval and team adoption are separate.

## Bring in a handbook

Run the following from the knowledge repository, using a trusted local Git repository, a short source label and the relative paths you want to share:

```sh
python3.12 team.py ingest ../engineering-handbook handbook shared/guidebook.md docs/adr
```

Review the printed branch before merging it. For automatic collection, connect your private Git host using the deployment guide in the checkout. Do not use the private starter for a wider audience until the source material has been reviewed.

## Verify the original

Open [Connected repositories](projects.md) to see the actual branch, source commit, project guide and documented code or test links. Check the source before relying on a detail. A matching topic is a starting point, not proof.

## Record a finding

[Write a short note](record.md) where the work happened. When it reaches an approved source's default branch, the collector can propose a wiki revision. There is no hook to install in that project.

## Review and publish

[Review the diff](reviews.md) against the evidence. Merging an article makes it readable, not mandatory. Adopting a standard requires a separate decision. A new project records the guidance it started with; existing projects are not rewritten.

## If something fails

Check [source health](health.md). Failed reads stop publication rather than deleting knowledge. A repair of generated indexes follows the same review path. Ask a maintainer to investigate lost permissions, missing originals or conflicts.

## Propose a team standard

Start with a short rule written for one project type. Use two independent project documents, or the library ID on a current source-approved reference. A reference marked proposed is still a proposal at its origin.

```sh
python3.12 team.py propose safe-replay --type ml-pipeline \
  --title "Safe replay" --rule "Rerunning a batch must not duplicate deliveries." \
  --evidence orders:docs/notes/replay.md --evidence reports:docs/adr/restore.md
```

Use actual source IDs, or replace both evidence arguments with `--reference LIBRARY-ID`. Review the resulting branch. After that proposal is merged, `python3.12 hub.py propose safe-replay` prepares the separate adoption review. Nothing takes effect until that second merge.
