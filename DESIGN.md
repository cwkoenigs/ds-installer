# How it is built

This page is for a person or an agent about to change the code. It shows the one belief the project is built on, what
each command does in order, and what each place holds. The decisions behind it are in
[docs/wiki-design.md](docs/wiki-design.md); how to use the tools is in the [README](README.md).

## The belief

> The wiki reflects each project as it is. The model checks; it does not author project content.

```text
the wiki reflects, the model checks
├── the project speaks for itself         trusted at ingest, never rewritten
│   ├── repo_input.read                   takes the committed README and docs, not working edits
│   ├── mirror.write                      shows the README first, the documents beside it
│   └── mirror.stamp                      picks up a new ingest while the wiki is open
├── a quotation proves a finding          no passage, no finding
│   ├── drafting.locator                  finds the quotation word for word
│   ├── consistency.statements            drops a statement whose quotation is not there
│   └── decisions.decided                 drops a decision whose quotation is not there
├── the model compares, the code counts   no prompt holds a counting rule
│   ├── consistency.JUDGES                asks for three verdicts and keeps the majority
│   ├── knowledge.QUORUM                  needs three projects before most of them set a norm
│   └── decisions.settle                  names who drifts
├── what was settled stays settled        until its document changes
│   ├── consistency.remembered            reads a document once
│   ├── consistency.pair_key              judges a pair once
│   └── consistency.current               hides a finding when its document changes
├── the answer lives in the project       nothing to accept in the wiki
│   ├── notes.write                       puts open findings in the project's checkout, uncommitted
│   ├── repo_input.FINDINGS               never reads those notes back as the project's words
│   └── decisions.EXCEPTION               ties a project's own record to a standard
├── only a standard is approved           by a person, on a branch
│   ├── decisions.proposal                refuses wording that names a project
│   ├── hub.branch                        puts a proposal on a branch of its own
│   └── knowledge.rules                   reads only the published branch
└── nothing happens unseen                private until someone acts
    ├── ingest.check_private              keeps inputs out of Git
    ├── safety.screen                     stops a suspected secret
    ├── drafting.Unavailable              never switches provider by itself
    ├── creator.plan                      previews a project; create must match the preview
    └── engine.go                         prints a deploy's plan before its first step
```

One project, from left to right:

```text
repository → tk ingest → snapshot → tk open → its own pages → tk curate, tk decisions → findings → tk notes → repository
```

## The flow

`[model]` sends text to the chosen agent CLI, `[network]` leaves the Mac, `[writes]` changes a file.

**`tk`: the path that carries the belief**

```text
tk
├── ingest SOURCE             take a copy of a project or document
│   ├── audience              settle which wiki it is for
│   ├── repo_input.read       read the committed README and docs [network, for a URL]
│   ├── check_private         confirm Git ignores the destination
│   └── store                 save the snapshot and its receipt [writes]
├── open                      show the wiki, or open its hosted URL [network, for a hosted wiki]
│   ├── portal.build          collect the published pages [writes]
│   ├── mirror.write          add each ingested project, on this Mac only [writes]
│   ├── portal.compile_site   build the site with Zensical [writes]
│   └── server.Handler        serve it on 127.0.0.1 and watch for changes
├── curate [PROJECT]          check one project against itself
│   ├── documents             gather its readable documents
│   ├── statements            list what each new document states [model]
│   ├── findings              compare the statements, three times [model]
│   ├── verdicts              judge each new pair, three times [model]
│   └── run                   keep the majority, save the report [writes]
├── decisions                 check the projects against each other
│   ├── records               gather the decision records
│   ├── clauses               gather the accepted standards
│   ├── decided               list what each new record decided [model]
│   ├── grouped               put the same question together [model]
│   ├── judged                judge each new pair, three times [model]
│   ├── exceptions            read the "Exception to:" lines
│   └── settle                count, name who drifts, save the report [writes]
├── notes REPO                take the findings back to the project
│   ├── match                 find the snapshot this checkout belongs to
│   ├── build                 write the note and the draft records in memory
│   └── write                 replace docs/team-findings/, commit nothing [writes]
└── propose [TOPIC]           turn a shared decision into a proposed standard
    ├── candidates            find what most projects decided alike
    ├── proposal              draft the wording [model]
    └── hub.branch            commit it to proposal/ID in the wiki [writes]
```

**`tk`: the published wiki and new projects**

```text
tk
├── find WORDS                         search what is published [network, for a hosted wiki]
│   ├── published_pages                gather standards, topics, references and projects
│   └── guide.rank_references          rank them by the words
├── check                              show the standards that apply here [network, for a hosted wiki]
│   ├── guide.review                   compare the project's receipt with the wiki
│   └── onboard.status                 show whether the wiki collects this project
├── record TITLE                       save a finding in the project
│   ├── safety.screen                  stop a suspected secret
│   └── record                         add one file to docs/notes/ [writes]
├── new TYPE NAME                      start a project
│   ├── creator.plan                   preview every file and standard
│   └── creator.create_project         write and commit it [writes; network, for a remote]
└── adopt, connect, init, disconnect   choose which wiki this Mac uses [writes]
```

**`tk`: the earlier path, where the model drafts pages**

```text
tk
├── draft               write cited pages from the inputs
│   ├── evidence        gather sources no page cites yet
│   ├── invoke          ask for pages, up to twenty batches [model]
│   └── render          keep the claims whose quotation is found [writes]
└── preview             read the drafts
    ├── work.build      build the private site [writes]
    ├── --check         list what is uncited or broken
    └── --stage TOKEN   commit the drafts to an import/ branch [writes]
```

**`ck`: every command is one line of `COMMANDS` in `src/ds/cli.py`**

```text
ck
├── (no command)                           open the menu, shell.py
├── create NAME                            start a project from a template
│   ├── render_project                     fill the template's files
│   ├── knowledge.preview                  ask tk which standards apply
│   ├── place_skeleton                     write the files [writes]
│   ├── make_environment                   run uv sync [network, writes]
│   └── make_repository                    make the first commit [writes]
├── run                                    run a command, or replay RUNBOOK.md
├── projects, open, recent, info, status   find a project on this Mac and describe it
├── find, check, record                    ask tk, through tk --json
├── deploy job|ml-job|service|task         run one engine.Flow, in this order
│   ├── prepare                            settle names, contact nothing
│   ├── show_plan                          print the plan; --dry-run stops here
│   ├── check                              look at Snowflake, change nothing [network]
│   ├── local                              build the image or wheel [writes]
│   ├── remote                             push, upload and submit [network, writes]
│   └── record                             add a line to .ds/deployments.jsonl [writes]
├── promote model                          copy a model version, the same Flow [network, writes]
├── deploy logs, history                   read what was deployed
└── dev                                    describe, check and extend ck itself
```

**`install.py`: puts both commands on a Mac**

```text
install.py
├── install_source    find the release and check its hash
├── build             unpack it and make its environment [network, writes]
├── wiki_location     find the wiki, or the place for one
├── bind_wiki         tie the release to that wiki [writes]
├── validate          check the wiki and both commands before switching
├── switch            make this release current [writes]
└── replace_command   link ck and tk, or put everything back [writes]
```

## The layout

**This repository**

```text
ds-installer/
├── dev                      run, test and build from this checkout
├── install.sh, install.py   the first install
├── update.py, launch.sh     tk update, and the installed tk command
├── handoff.py               move the tools to a company GitLab
├── src/
│   ├── ds/                  ck: projects and Snowflake
│   ├── tk/                  tk: the wiki
│   └── canon_lib/           the look both share
├── mac/                     what a Mac user double-clicks
├── scripts/                 builds the release
├── tests/                   installer tests; tk's own are in src/tk/tests/
├── docs/wiki-design.md      the decisions behind tk
└── Team-Knowledge-Mac.zip   the built release, committed
```

**The installed workspace** (made by `install.py`)

```text
ds-work/
├── bin/              ck and tk
├── current           link to the release in use
├── releases/         this release and the one before
├── team-knowledge/   the wiki, unless another was adopted
└── projects/         new projects, unless setup ran in a folder of its own
```

**The wiki** (made by `tk adopt` or `tk init`)

```text
team-knowledge/
├── standards/               one rule per page: proposed, accepted, retired
├── wiki/                    topic pages
├── state/manifest.json      which repositories were collected, at which commit
├── knowledge.toml           the wiki's settings
├── *.py, web/, templates/   a copy of tk's code, for the hosted site
├── work-documents/          ingested snapshots, ignored by Git
│   ├── NAME-ID/             one project or document, with its receipt
│   └── .checks/             the reports of curate and decisions
└── work-draft/              drafted pages, ignored by Git
```

**A project** (what the tools leave in it)

```text
project/
├── standards.json          the standards it started with
├── RUNBOOK.md              commands kept by ck run
├── .ds/deployments.jsonl   what was deployed, from which commit
└── docs/
    ├── notes/              findings a person saved with tk record
    └── team-findings/      open findings written by tk notes
```

## What this page was drawn from

Read whole: the Python modules of `src/tk` (not `terminal_tokens.py`), its rules and prompts, the installer, update and
handoff scripts, the release scripts, the README, the design page, and in `src/ds`: `cli`, `create`, `knowledge`,
`projects`, `shell`, `core`, `engine`, `generate` and `config`. Read in part: `run`, `task`, `deploy` and `promote`.
Not read: the rest of `src/ds`, `src/canon_lib`, `mac/`, `launch.sh`, the web scripts and styles, the templates, and
the bodies of the tests. Change this page in the same pull request as the code it describes.
