# Standards

Each rule is a Markdown page. Its filename is the rule ID and its folder is the status: `proposed`, `accepted` or `retired`. Keep exactly one copy. The example below shows the format, not a live policy.

```md
+++
version = 1
applies_to = ["analysis", "ml-pipeline"]
sources = ["orders:docs/notes/late-file.md", "forecast:docs/adr/hold-batch.md"]
+++

# Wait for the complete batch

Hold the report when a required file is late. Rerun the original date when it arrives.
```

Use a project type, `python` or `*` for scope. Project-led proposals need distinct documents from two projects. Identical Git blobs count once. In projects with a creation receipt, the generated README and project guide are context, not independent evidence. Cite the actual finding, decision, contract or other source. The curator only writes proposals. A reviewer checks the evidence, scope and any matching starter files, then reviews a separate branch that moves the page to `accepted`. Only the published branch supplies rules to new projects. Increase the version when changing an accepted rule. Move superseded rules to `retired` to stop inheriting them.

A team may also adopt a practice already approved by its source. Use `python3.12 team.py propose RULE-ID --type analysis --title "Short title" --rule "A narrow instruction." --reference LIBRARY-ID`. The proposal pins the original content digest. An expired, competing or changed source cannot be adopted with the old proposal. For a project-led proposal replace `--reference` with two `--evidence repo:docs/path.md` arguments. See `team.py propose --help`.

After the first review is merged, `python3.12 hub.py propose RULE-ID` prepares a separate adoption review. On hosted checkouts add `--submit` to either command to open a review. Require the verification job in branch protection. It checks eligibility, prevents direct acceptance, and requires a version increase when an adopted rule or its recipe changes. An unchanged standard remains authoritative even when an original changes; the standards page flags changed library evidence for an owner.

A standard may also come from what most ingested projects decided. `tk propose TOPIC` drafts a candidate from the Applied decisions page onto a `proposal/<id>` branch. Its evidence is a count, `sources = ["applied:3-of-4"]`: the records behind it are private inputs, so none is cited and no check re-reads them. The count must be a majority of at least three projects. The reviewer is the only check on the wording.

## Evidence changes during review

New project proposals pin the Git blob of each cited document. Re-check the
originals before adoption. A changed or withdrawn document, expired or retired
source, or unresolved source conflict blocks a new adoption. A different
commit that leaves the cited files unchanged does not invalidate the review.
An existing accepted rule stays in force until separately revised or retired.
