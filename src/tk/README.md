# Team Knowledge

Team Knowledge turns committed project documents into a reviewed, searchable Zensical site and a source of context for coding agents. It runs without a model account, database, plugin server or application-specific library.

## Read without installing anything

Open the **private wiki repository on its default branch** or the team's
published Zensical site. You do not need DS, TK, a model account or a local
copy of the source projects. On the site, check the revision on the home page.

- [Find a topic](wiki/index.md) and read the complete page, not just a search snippet.
- [Find a project](wiki/project-sources.md) by purpose or owner. Follow the cited
  commit for its implementation, tests and exceptions. A missing owner is unknown.
- [Check the standards](standards/README.md). Only rules in `standards/accepted/`
  whose scope applies to the work are requirements. Project findings and imported
  handbooks are evidence, even if their source labels them accepted.

For an existing clone whose `origin` is the trusted **team wiki**, the following
reads the remote default branch without switching branches or changing files.
It prints the revision to cite and lists the accepted rules. An empty list
means this revision has no accepted rules.

```sh
git fetch --no-tags --no-recurse-submodules origin HEAD &&
reviewed=$(git rev-parse --verify 'FETCH_HEAD^{commit}') &&
printf 'Reviewed wiki: %s\n' "$reviewed" &&
git --no-pager show "${reviewed}:wiki/index.md" &&
git ls-tree -r --name-only "$reviewed" -- standards/accepted/
```

Only after success, read a listed page with `git show "${reviewed}:PATH"`.
If the fetch fails, do not present an old checkout as current. This procedure
does not apply to the public installer or a work-document draft.

To contribute, [write the verified finding once](record.md) in the source
project. The [two-person pilot](DEPLOY.md#two-person-pilot) checks that a second
reader receives corrections and withdrawals as well as new findings.

## Join an existing wiki

**Already cloned?** Run `tk adopt .` inside your wiki. No clone URL is
needed. From elsewhere, run `tk adopt` and drag the folder into Terminal,
or use `tk adopt "My wiki"`. The command recognizes an existing wiki, prepares
an empty clone locally using its origin and branch, or creates a missing folder
under an existing parent. It never pushes. A project or source document
belongs in `tk ingest`, not in the wiki setup step.

If you already cloned the wiki, open Terminal **inside that clone** and run:

```sh
tk connect .
tk status
```

Or use `tk connect "/path/to/your wiki"` from another directory. The dot means
the current checkout. A valid wiki is selected in place. For an empty Git
clone, the Mac installation creates one local starter commit on the existing
branch, without changing origin, cloning again or pushing. A plain empty
folder can also be initialized locally. A non-wiki project with files or Git
history is refused. Check the displayed folder before continuing.

For a new private GitLab or GitHub clone, **pending** means local setup is
done, but nothing is published. Use `tk open` locally. When the owner is ready,
`tk init` previews publication and asks for confirmation. Local files and
drafts added after setup are not part of the initial push. Git access to the
HTTPS endpoint is required for hosted publication and refresh. Use
`tk disconnect` to stop using a separately selected checkout. It is not deleted.

**No clone?** Run `tk connect` and paste the **HTTPS clone URL of the private team wiki**,
not a project URL or a Pages URL. Use normal Git read access. Never paste tokens.
GitHub.com, GitLab.com and self-managed GitLab (including subgroups) are supported.
This sets the reader for this checkout, not for every checkout on your Mac.

- **Connected**: run `tk open`. Published searches, project checks and new
  project previews refresh from the selected branch. A failed fetch reports
  an error. No project's code or shared configuration is checked out.
- **Pending**: no published branch is visible. If you own this empty private
  repository, run `tk init` from the Mac installation for a [first publication
  preview](DEPLOY.md#one-time-setup). Other readers rerun `tk connect` after
  publication, without retyping the URL.
- `tk disconnect` forgets that selection, even offline. Restart any running
  website after changing the connection. Git may retain fetched objects;
  disconnect is not a secure erase or access revocation.

The URL lives in the local wiki's Git configuration. This does not add a push
remote, sync drafts, publish a site, grant access or turn on collection.
For automation use `tk connect HTTPS_CLONE_URL --json`. A wiki already configured
by a maintainer uses its existing settings; use `tk status` to check it.

## Everyday commands

From a trusted Git clone run `./tk` for help. The command uses Python 3.12 directly or through uv. No package install, model account or background service is required for terminal lookups. If you downloaded the ZIP instead, initialize it once with `./tk open` or `./tk install`.

```sh
./tk install                  # optional: link this checkout into ~/.local/bin
tk connect .                  # adopt the current wiki checkout
tk connect                    # or paste a folder or trusted HTTPS clone URL
tk init                       # owner only: preview a blank private wiki; Enter cancels
tk status                     # which wiki and source project am I using?
tk disconnect                 # return to this checkout's own configuration
tk find "missing deliveries"  # published knowledge only
tk check --type ml-pipeline --purpose "daily demand"
tk new                        # guided preview; confirm to create locally
tk open                       # team website or local Zensical
tk curate                     # check a project's documents against each other
tk decisions                  # compare what the ingested projects decided
tk notes ~/code/my-project    # write its open findings into docs/team-findings/
tk propose TOPIC             # draft a candidate as a proposed standard, on a review branch
tk preview                    # separate private work-document preview
```

In a terminal, `tk` uses color and numbered citations to separate the answer from its sources. Set `DS_THEME=light` on light terminal backgrounds. Use `--color always` to force color or `--color never` to disable it. Automatic mode respects `NO_COLOR` and keeps pipes plain. JSON output always retains the original identifiers without terminal styling.

Keep the checkout in place and put `~/.local/bin` on your PATH. The installer refuses to replace another command. To use multiple wikis, call each checkout's launcher by absolute path instead. No agent skill is installed automatically.

In a project, run `tk check` from any subdirectory to compare its starting receipt with current rules. To document a finding, run `tk record` or supply the facts directly:

```sh
tk record "Missing deliveries" --finding "An absent file is not a zero." \
  --evidence "Replay test covers a missing day." --limits "Required daily feeds" --dry-run
```

Remove `--dry-run` to write one new note under the project's `docs/notes/`. Review and commit it there as usual. Nothing is committed or pushed by the command. It will not overwrite an existing note.

For scripts, add `--json` to any command. For example:

```sh
tk find "replay" --full --limit 3 --json
tk new analysis daily-orders --owner Analytics --purpose "Report volume" --json
tk draft --agent cortex --json  # sends new text to the selected provider
tk preview --check --json
tk find "cutoff" --draft --json
```

A fully specified `tk new` only previews unless you add `--create`. Use `--provider gitlab` to select CI files without publishing. Remote creation additionally requires `--team`, credentials and `--confirm GROUP/PROJECT`. Read failures never substitute stale published knowledge. Draft results are never mixed into published search.

`tk open` uses the configured site when available. Otherwise it and `tk preview` run a loopback server until Ctrl+C. With `--json` they print the URL without opening a browser; a local server stays in the foreground. Use `--port 0` for an available local port. Exit 0 means success (including zero search matches), 1 means review needed, 2 means invalid input or a failed command.

## Using DS alongside Team Knowledge

Use `ds create` for a full project, especially a Snowflake ML workload. Point
`DS_TK` at the absolute path of this trusted kit's `tk` launcher. A compatible
DS preview reads `tk check --json` and records the published revision, applicable
standard versions and related topic IDs in `standards.json`. From the new project
run `tk check` to read the applicable rules and detect later revisions. A receipt
is not a compliance claim. DS does not auto-register projects or install recipes.

Use `tk status` in any existing project, even without a scaffold or receipt.
Run `tk check` inside a project with a receipt to see collection status at the
**same published revision** as its standards. Local collection uses the configured
source directory. For GitHub and GitLab we match the project's own HTTPS or SSH
origin to the approved host and namespace, not a folder name or a receipt claim.
An in-scope project is not proof that the collector has access. “Published” refers
to the listed source revision and documents, not uncommitted edits or approval
as policy. To add a hosted source, a maintainer reviews [registration](DEPLOY.md).
No status check creates a remote, requests permissions or changes registration.
For a recognized but unregistered origin, the check provides the maintainer's
[CI registration steps](DEPLOY.md#register-an-additional-project). Registration
and publication still need separate reviews.

Project status and note status are independent. For eligible `docs/notes` files,
**local edits** include staged changes, **not indexed** means the committed
version was not found in this wiki snapshot, and **indexed** means the Git blob
matches. Indexed evidence is not proof of a searchable topic or adopted policy.
The check shows file paths, never the local contents of the note.

`tk new` and the wiki's creator still work with no DS installation. They combine
the portable Python code and tests exported from DS with the wiki's documentation,
CI, packaging and approved recipes. This local starter is not a Snowflake deployment.
Edit the Python examples in DS, not in [the generated snapshot](templates/portable.json).
Refresh that file with the DS checkout's `scripts/export_starters.py` and review
the diff before merging. One release snapshot is pinned to the same wiki revision
as the guidance. Existing projects keep their original files and run commands.

## Start with your work documents

No special "standards PDF" is required. Use a real document you already
have or a project's documentation. **Select the destination wiki first.**
If you cloned it already, run `tk connect .` inside that clone once.
Check the folder with `tk status`. Use a separate wiki checkout per team.

1. Run **`tk ingest`**. Drag one or more approved documents, a folder of
   documents or a project folder into the Terminal prompt and press Return.
   Or give it an HTTPS **project** clone URL without credentials. These are
   alternatives, not a checklist:

   ```sh
   tk ingest "$HOME/Documents/Team docs"     # every supported document inside
   tk ingest "$HOME/Documents/Operations guide.pdf" notes.md
   tk ingest .                   # from the source project, not the wiki
   tk ingest https://gitlab.example.com/group/project.git --dry-run
   ```

   That one command saves the inputs on this Mac. Nothing is sent to a
   model and nothing is published. Use `--dry-run` to list what would be
   read without saving anything.
   A folder that isn't a Git checkout supplies each supported document in it,
   skipping hidden files, code and agent instruction files. A document that
   fails a check (for example a suspected secret) is skipped with its reason
   and the rest continue. A repository supplies its committed README.md and
   eligible Markdown, text and reStructuredText files under docs/, not working
   edits or code. For a local clone, fetch first if needed: TK uses the last
   fetched default branch when available. A URL uses a temporary shallow clone
   with your existing Git access. This is a snapshot, not registration for
   scheduled collection. Run the same command to refresh. TK will not replace
   a manually edited copy.
2. Run **`tk open`**. Each ingested repository is listed under
   **Projects** on the home page and in the menu. Opening a project shows
   its own README. Its documents are in the menu in the repository's folder
   layout, each shown whole, and links between them work. The repository is
   taken as accurate: there is nothing to review or accept. Run the same
   `tk ingest` command again to refresh it; an open wiki picks up the change.
   Loose documents that aren't part of a repository are saved but aren't
   shown as a project.

3. Run **`tk curate`** to check a project's documents against each other
   (`tk curate NAME` when several projects are ingested). This sends the
   project's document text to the CLI you chose (`--agent`, or
   `TK_DRAFT_AGENT`). The model lists where two documents disagree. A finding
   is shown only when both passages are found word for word in the documents.
   The result is a **Consistency report** page in the project's menu, with
   each finding linked to both passages. There is nothing to accept in the
   wiki: correct the document in the project's repository, or record the
   reason in a decision record, then run `tk ingest` and `tk curate` again.
   A finding disappears as soon as one of its documents changes.
   Runs build on each other: a document is read once and a pair of passages
   is judged once, until the document changes. Running it again on the same
   documents never drops a finding and can add one it missed before.
   A later decision record that changes an earlier one counts as a finding
   until the earlier record says it was superseded.

4. Run **`tk decisions`** to compare what the ingested projects decided. It
   reads decision records only, from every ingested project, and sends their
   text to the CLI you chose. The result is one **Applied decisions** page
   for the whole wiki: decisions on the same question side by side, one row
   per project, each linked to the passage it was read from. A project
   counts as drifting when its decision departs from an accepted standard, or
   from what more than half of at least three projects decided. With two
   projects, or an even split, the page says the projects differ and names
   no one. Records marked superseded or draft are not compared.
   Drift is answered in the project's repository, like a consistency
   finding. A record is read once and a pair of decisions is judged once,
   until a record or a standard changes.
   A project answers drift from a standard by recording an exception in a
   decision record of its own, with a line such as
   `Exception to: secrets-in-vault` followed by the reason. The page then
   shows the exception in place of the drift and lists it under the
   standard. Only a standard takes an exception; drift from the majority
   stays listed until the project aligns or the team accepts a standard. A
   project that follows the standard is never listed as drifting. Topics that
   most projects decided the same way without a standard are listed as
   candidate standards.

5. Run **`tk notes REPO`** to write a project's open findings into its own
   checkout, in `docs/team-findings/`: a note listing every consistency
   finding and drift, and a draft decision record for each drift offering
   "align" or, where a standard exists, "record an exception". Nothing is
   committed or pushed, `tk ingest` never reads the folder back, and each run
   replaces what the last one wrote. Other projects are not named in it.

6. Run **`tk propose TOPIC`** to draft a candidate as a proposed standard.
   The model gets only what the agreeing projects decided on that topic, one
   sentence each, and writes a title and a rule that names no project. The
   draft goes to `standards/proposed/` on a review branch of the wiki,
   `proposal/<id>`, citing only the count, such as `applied:3-of-4`. Nothing
   is merged or accepted: edit the wording on the branch and merge it, then
   adopt it in the separate review described in the standards README.

These project pages and reports are local to this Mac. The design is in
[docs/wiki-design.md](../../docs/wiki-design.md).

### Earlier workflow: model-drafted pages

This workflow is being replaced by the design above. It still works on
request. `tk ingest --draft` or `tk draft` has a model write cited draft
pages from the saved inputs. `tk preview` shows them, and a maintainer can
run `tk preview --check` and the printed `tk preview --stage` command to
stage them, with each project's README and documents, on a review branch.

**What the agent receives:** `tk ingest --draft`, `tk draft` or a click on **Draft with…** sends extracted text
from previously uncited inputs to the installed CLI's provider. Each input is
sent once per run. Use only accounts and documents approved for this audience.
The model does the editorial work: it merges sources, reconciles names and
writes what the evidence supports, and keeps **Open questions** for real
conflicts between sources. TK checks each quoted passage against the source
before it writes new local pages. This checks the citation, not the
interpretation. No automatic publishing, policy changes, or replacement of
your existing drafts. A new page whose title matches an existing draft gets
a numbered file instead.

**Later batches:** `tk draft` drafts every source added since the last run.
Use `tk draft --agent codex` or `--agent claude` to choose a CLI for one run.
To make that the standing choice, so `tk ingest --draft` uses it too, set
`export TK_DRAFT_AGENT=codex` (or `claude`, or `cortex`) in your shell profile.
Cortex requires batch access through your Snowflake account. After a Cortex
error, switching to another CLI requires a new click, command or setting; TK
never resends text silently. Claude Code runs in print mode with no tools,
MCP servers, settings or saved session. If no CLI is installed, `tk preview --prompt` is still available.

The built-in reader handles UTF-8 Markdown, text, reStructuredText, CSV,
TSV and selectable text in Mac PDFs. Export scans and other formats to
searchable PDF or text first. Each request takes up to 180,000 UTF-8 bytes;
larger intakes go in several requests without cutting passages. Check the notices for gaps.
Use `tk find --inputs "cutoff"` for local source text, `tk find --draft "cutoff"`
for drafts, and `tk find "cutoff"` for published knowledge. Only separately
approved standards are requirements.

The [full agent instructions](WORK-SEED.md) explain citation format, coverage and
unresolved conflicts. For a standalone kit without installed shortcuts, use
`./tk` from its root after setup. Manually placing approved copies in
`work-documents/` also works. Keep originals elsewhere and don't edit managed
snapshots. One import accepts up to 250 repository documents, 512 KiB per
text file, and 16 MiB total. Changed inputs invalidate their old citations.

## Start the normal wiki

1. Unzip one release outside an existing repository. The **private edition** contains imported practices and their original status. Inspect them locally before sharing. The **clean edition** has the same code and no team content.
2. Open `Start.command` on macOS or run `sh start.sh --open` from the extracted folder. Requires Git and either uv or Python 3.12 with venv. The first run needs package access. The launcher checks the release and initializes a local Git repository. It binds to loopback, not the team network. It chooses another port if 8775 is busy.
3. If you have only uv, replace `python3.12` in the commands below with `uv run --no-project --python 3.12 python`. Browse **Library** or use **Check guidance**. Try “What should I test when a job retries?” with a project type. Follow the original evidence before relying on a statement. In a clean edition, import documents or connect a source first.
4. Create a project only if desired. Local is the default. The creator previews every file and records the knowledge revision. It never changes an existing checkout.
5. For team publication open **Administration → Deploy to your team**, or follow [Deployment](DEPLOY.md). Never expose the workstation server to other users. Use the read-only static site behind authentication.

## Alternative: seed from Git repositories

One maintainer seeds the central repository, not each teammate. Start with the clean edition. Initialize it with `Start.command` or `python3.12 team.py init`. Copy [seed.example.toml](seed.example.toml) to `seed.toml` and replace the example names. For an offline trial use the local example. The recipe is ignored by Git. Keep credentials out of it.

```sh
uv run --no-project --python 3.12 python team.py seed
```

Review the listed files. Repeat the command with `--apply PREVIEW_ID` using the ID printed by the preview. This prepares one local `seed/…` branch. It does not publish or merge it. Check the printed diff. A changed snapshot requires a fresh preview. In an isolated local trial, merge a reviewed branch into main with `git merge --ff-only seed/PREVIEW_ID` and refresh the site. For a shared wiki follow [Deployment](DEPLOY.md#seed-existing-projects-and-handbooks) instead.

Projects contribute documentation and evidence. References contribute only the selected files. Neither creates team policy. Repeating the same seed is a no-op. For a single reference import, the following command is also available.

## Import existing practices

From the initialized knowledge checkout, use a trusted Git clone and specify **only** files and folders intended for this audience. The label identifies the origin across refreshes.

```sh
python3.12 team.py ingest ../engineering-handbook handbook shared/guidebook.md docs/adr
git branch --list 'import/*'
```

The importer reads committed Markdown, text and reStructuredText on the default branch. It skips symlinks, draft/private folders, hidden paths and agent instruction files. It rejects oversized files and likely credentials rather than silently publishing them. Scan the diff for confidential material: no scanner can infer the intended audience.

Inspect the printed branch with `git diff main...BRANCH`. In a local evaluation, merge the reviewed import with `git merge --no-ff BRANCH` on main. For a shared repo, submit through the host review process instead. Repeat the import to refresh changed files, or use the deployment guide’s `--track` option to refresh these same paths on the CI schedule. A missing origin is not a deletion request. Retire an obsolete reference by an explicit reviewed change. The source path, blob digest and commit are recorded, without a dependency on the source checkout.

## Use with an agent

For the combined kit, use `sh Setup.command --agents` from its top folder.
For the standalone wiki, run `python3.12 team.py install-agent` here instead.
Choose one, not both. Each renders the same [skill template](agent/SKILL.md)
with a trusted launcher. The combined edition uses DS to create in the requested
folder and pins the previewed wiki revision. Standalone users still have TK's
portable starter. No wiki articles are copied into the skill.

The installer writes user-local `~/.agents/skills/team-knowledge/SKILL.md` and
`$CLAUDE_CONFIG_DIR/skills/team-knowledge/SKILL.md` (default `~/.claude`).
It refuses conflicting skills. Back up an existing customization before switching.
Use only in an approved environment for this team's audience. Restart the agent
in a project, not the wiki, and ask “What practices apply to this project?
Cite the published revision and distinguish evidence from policy.” A reader
uses your normal Git access, never the collection credentials. No host or agent
is contacted by installing the instructions themselves.

```sh
python3.12 guide.py --type ml-pipeline --purpose "Forecast demand with late reports"
python3.12 creator.py ml-pipeline demand-plan --owner Operations --purpose "Forecast daily demand"
```

The first command reads guidance. The second is a preview. Add `--create` for a local starter. Use `--provider github` or `--provider gitlab` to choose CI files. The other types are analysis, python-package, python-cli and streamlit-app. Use `guide.py ../projects/demand-plan` to compare a project's starting receipt with current accepted standards. A version comparison is not proof that code follows a rule.

## How decisions travel

- [Record a lesson](record.md) in the source project. Source repositories need no wiki hooks. Only a committed default branch is collected.
- Collection reads `README.md` and eligible Markdown or reStructuredText under `docs/`. Generated starter guides are navigation, not independent evidence. Code and test links are verified against tracked file names and object IDs without running the project.
- The deterministic editor preserves the original text and removes active markup. It maintains a separate topic per source record and the index. Agents can propose cross-project syntheses in review. An ambiguous update to a manually grouped topic stops for editorial review.
- Imported material, including text marked accepted **in the source**, is reference material. Only reviewed pages under `standards/accepted/` are team policy. See [Standards](standards/README.md) for the proposal and separate adoption commands. An approved, scoped recipe can contribute code and tests, but the owner must verify that the actual execution path uses it.
- A Git merge is the publication boundary. Read [Operations](OPERATIONS.md) for failure recovery and rollback.
