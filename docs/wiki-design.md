# Team wiki design: mirror, consistency, applied decisions, contracts

Agreed with Clark on 2026-12-20. This replaces the earlier draft, check and stage workflow.

## The idea

The wiki reflects each project as it is. The model checks; it does not author project content.
The goal is to stop best practices drifting between projects' ADRs.

## What the wiki holds

| Thing | What it is | Who writes it |
|---|---|---|
| Project | The repository as is: README as the front page, docs and ADRs rendered | The project. Trusted at ingest. |
| Consistency report | Places where one project's documents disagree with each other, linked to both passages | The model, verified by quotation |
| Applied decisions | One section for the whole wiki: decisions grouped by topic, one row per project, linked to the ADR | The model extracts, from ADRs only |
| Contract | A team best practice made of numbered clauses, for example `DATA-003` | Proposed from applied decisions; a person approves the wording |
| Drift finding | A project's decision differs from a contract clause, from what most projects decided, or both | The model, by comparing rows |
| Exception | A drift the project has a stated reason for | The project, in its own ADR |

## How it flows

1. `tk ingest <repo>` mirrors the project. Opening it in `tk open` shows the README and docs. Nothing to accept.
2. Curating a project into the main wiki checks it against itself (consistency report).
3. The applied decisions section compares projects with each other and with the contracts.
4. Each finding produces something back to the project, written into its checkout and never
   committed or pushed: a findings note, and a draft ADR pre-filled two ways ("align" or
   "record an exception because…").

## Rules

- Every finding is answered in the project's repository, not in the wiki UI. The project changes
  its docs or commits an exception ADR; the next ingest closes the finding or records the exception.
- An exception ADR names the clause it departs from with a line such as `Exception to: DATA-003`,
  then the reason. That line ties the project's ADR to the contract.
- A contract clause lists the projects holding exceptions and their reasons. Several projects with
  the same exception means the clause needs an "unless…" condition.
- The only human approval is on contract wording. Project content is never gated.
- A contract clause is an accepted standard: one rule per page, its ID the clause ID. There is
  no second system (Clark, 2026-12-21). A project departing from one is drift.
- A majority exists only when at least three projects decided a topic and more than half of them
  decided the same way; the others drift. With two projects or an even split the page says the
  projects differ and names no one (Clark, 2026-12-21).
- Only a standard takes an exception. Drift from the majority stays listed until the project
  aligns or the team accepts a standard for the topic (Clark, 2026-12-21).
- What is written back to a project goes in one folder, `docs/team-findings/`, never into its
  decision records (Clark, 2026-12-21). It does not name other projects.
- A project that follows the standard is never listed as drifting, even when most projects
  depart from it; the page then says the standard may need revising. (Not yet confirmed by Clark.)
- The model drafts a proposed standard's wording; Clark edits and approves it through the
  standards review (Clark, 2026-12-21). The proposal cites only a count, `applied:N-of-M`,
  because the records behind it are private inputs. No check can re-read them, so the review
  is the only check on such a proposal. The count must be a majority of at least three
  projects. (Citing a count in place of documents is not yet confirmed by Clark.)
- A decision record must itself say when a later decision replaces it. A later ADR that changes
  an earlier ADR not marked superseded is a consistency finding (Clark, 2026-12-20). The answer
  in the project is one line in the earlier record, such as "Superseded by ADR 027".

## Build order

1. Mirror: `tk open` shows each ingested project, README first, documents in the menu. Ingest no
   longer drafts.
2. Consistency report per project: `tk curate`. Built. The model first lists what each
   document states, each statement tied to a quotation that is checked word for word. It then
   compares the statements, so a finding can only point at two checked passages. The report is
   a page of the project and closes a finding when either document changes.
   The comparison runs three times and each candidate pair is then judged once with the lines
   around both passages. Statements and verdicts are kept per document version, so a rerun on
   unchanged documents keeps every finding.
3. Applied decisions, with drift against contracts and against the majority: `tk decisions`.
   Built. The model lists what each current decision record decided, each tied to a checked
   quotation, groups decisions from different projects that answer the same question, and
   judges each pair three times as the same answer, a different one, or unrelated. The
   application then counts; the model never names who drifts. The page is one section for the
   whole wiki and hides a topic when one of its records changes.
4. Exceptions, contracts and the notes back to the project. Built: `tk decisions` reads
   `Exception to:` lines and lists candidate standards; `tk notes REPO` writes the findings
   note and draft records into `docs/team-findings/`; `tk propose TOPIC` drafts a candidate as
   a proposed standard on a review branch of the wiki.

The earlier `tk draft`, `tk preview --check` and `tk preview --stage` commands stay until steps
2 to 4 replace them. Their quotation check is reused by the checks above.
