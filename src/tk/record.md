# Record a lesson

Write once in the project where the work happened. Use a normal branch and review. There is no second form to submit to the wiki.

## What did you learn?

| Situation | Where it belongs | What to keep |
|---|---|---|
| A surprising result or a fix | `docs/notes/<topic>.md` | Evidence, interpretation and limits |
| A choice between alternatives | `docs/adr/NNN-<choice>.md` | Status, trade-off and how to verify it |
| Something shipped | `docs/log.md` | Date, change, reason and a link to the work |

Use the project's existing convention where it differs. Add only the file you need. Link it from the project guide if useful. Do not commit private data, secrets or raw production extracts.

## Give this to your agent

```text
Read this project's guide and the relevant change. Is there a lesson that
the next person could not learn from the code alone? If not, stop.

Draft a short finding in docs/notes/, a decision in docs/adr/ or a line
in docs/log.md. Prefer updating an existing record to duplicating it.
Identify the evidence and its limits. For a decision, include its status,
the rejected alternative and the trade-off. Do not invent approval.
Show the proposed change for review. Do not edit the team wiki.
```

## Example finding

A synthetic example for `docs/notes/late-closeout.md`:

```markdown
# A late closeout can look like zero orders

A failed transfer omitted West from the daily report. Replaying the
same input after the transfer restored the row.

Mark that report incomplete and rerun for the original date. A depot
that explicitly sent zero needs no correction.

This applies to feeds where each depot must report, not optional events.
```

## What happens after merge?

The collector reads the project’s default branch. The curator can connect a finding to another project's evidence in a wiki review. Publishing that page does not set a standard. A separate review decides whether other projects should adopt the practice.
