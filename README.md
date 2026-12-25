# DS and Team Knowledge for Mac

This is the **source and the installer** for `ck` (projects) and `tk` (team
knowledge). You can edit, test and build both from this repository. You do
not need another Git checkout, a Canon account or a copy of a personal wiki.

## Start developing

Already cloned the tools? From inside the tools checkout, run:

```sh
git pull --ff-only && ./dev
```

Starting fresh? From your code folder:

```sh
git clone https://github.com/cwkoenigs/ds-installer.git ds-setup &&
cd ds-setup && ./dev
```

If your team has taken ownership, use its GitLab tools URL instead. You need
Git and uv; uv provisions Python 3.12 and the locked packages. The first run
needs package downloads or a warm cache. No private GitHub access is needed.

Look for **ML scaffold preview passed**. Open the checkout in your editor.
Try `./dev ck` for the project menu or `./dev tk open` for a local empty wiki.
Edits run directly from source. No installer rebuild is needed to try them.
Development uses an ignored `.dev/` area with a separate wiki, projects and
simulated deployment tools. It does not replace the installed `ck` or `tk`.
Use synthetic data here. Agent calls and explicitly requested remote operations
are still real.

- [How it is built: the belief, the flow and the layout as trees](DESIGN.md)
- [Where to edit, test and build](#develop-and-release-the-tools)
- [Install for everyday use](#first-install-from-public-github)
- [Use your existing wiki](#already-have-the-wiki-folder)
- [Move the tools to GitLab](#move-the-tools-to-your-company-gitlab-once-on-the-work-mac)

**Keep your company wiki separate.** This tools repository contains the
empty wiki starter and code, not your team's documents or review history.
Do not push company changes to a public origin. Before making work changes,
verify `git remote -v` points to the intended private GitLab project.

## Already have the wiki folder?

If `tk` is installed, open Terminal **inside your existing wiki clone** and run:

```sh
tk adopt .
```

Dot means **this folder**. If `adopt` is unknown, [update the tools](#update-or-repair)
first. From somewhere else, run `tk adopt` and drag the folder into Terminal.
No GitLab URL or second clone is needed.
Check the selected path and branch with `tk status`. Use `tk open` for the
wiki or `tk ingest` to bring a project in.

- An existing wiki is checked and reused. An empty clone gets the starter
  locally, preserving its Git remote and branch. **Pending** means nothing
  has been published yet. Only the owner runs `tk init` to review publication.
- A new folder name creates a local wiki under an existing parent. An unrelated
  project is left alone; use `tk ingest` for its documents.
- **Do not use `--gitlab` to select a wiki.** That option transfers ownership
  of the installer itself. [Tools handoff for maintainers](#move-the-tools-to-your-company-gitlab-once-on-the-work-mac).

## First install from public GitHub

Open Terminal in your preferred workspace (for example, your Developer folder).
With Git and uv available, run this once:

```sh
uv run --no-config --no-project --python 3.12 https://raw.githubusercontent.com/cwkoenigs/ds-installer/main/update.py setup
```

Setup downloads the installer in a temporary checkout. No GitHub login,
manual clone or installer directory to maintain. Drag your existing wiki
folder into the prompt, type a new path, or press Return for the suggested
location. A custom selection replaces the default; setup doesn't create
another wiki. Setup never pushes. Repeating the command reuses the active
installation instead of installing another one. For unattended setup, put
the wiki path after `setup`.

**Prefer a regular Git clone?** From the same workspace:

```sh
git clone https://github.com/cwkoenigs/ds-installer.git ds-setup &&
sh ds-setup/install.sh
```

**Already have the installer clone?** Skip the clone command. From the
workspace, run `sh ds-setup/install.sh` using the folder name of your clone.
You can pass `--wiki "My wiki"` on first install. If your team manages the
tools in GitLab, install from that trusted tools clone instead of public GitHub.

In a normal workspace with the suggested location:

```text
your-folder/
  ds-work/           commands, Python environment and releases
  team-knowledge/    wiki and private drafts
  my-project/        only after you choose to start a project
```

The installer prints the paths it chose. Open a new Terminal tab and type
**`ck`**. The menu works from anywhere. Run `ck doctor` and `tk status` to
check the project parent and wiki. A configured project parent or an explicit
`ck create NAME --dir PATH` takes precedence.

**Keep the install entirely local:** use `sh ds-setup/install.sh --local`
instead of normal setup. To use both commands in this tab only, run
`export PATH="$PWD/ds-work/bin:$PATH"`. This mode leaves global shortcuts,
shell settings and agent profiles untouched.

**First action:** press Enter on **/create**. Choose a project type and a new
folder. Review the location, then select **Create project** (not Cancel).
No standards on an empty wiki is normal. If Git can't identify you, your files
still exist. Set your name and email in that project and follow the commit hint.

- **Project ready** means setup finished. Press Enter to open the folder in
  Cortex Code or VS Code if installed. That ends the menu and returns you to
  the normal shell. It does not start the sample or tests. If the editor asks
  whether you trust the folder, restricted mode is enough to read the README.
- To stay in the menu instead, type `/run`, choose the sample or tests and select
  **Run locally**. The result stays in the menu. Esc goes back; Ctrl+D exits.
- Come back by running `ck` from the project folder, or choose **/projects** from anywhere.
  Use `/open` for an existing repository, `/check` to see the wiki and applicable
  standards, `/find` to search, and `/record` to preview a finding. Saving is
  local; normal project review and a separate wiki review come before publication.

## Move the tools to your company GitLab (once, on the work Mac)

Keep two separate private repositories: **ds-tools** holds the editable code,
tests, build scripts and packaged installer. **team-knowledge** holds your reviewed wiki. Never put
work documents, projects, credentials or wiki data in the tools checkout.

1. In GitLab, create a **blank private project** such as `ds-tools`, without
   a README, license or initial commit. Copy its **Clone** URL. You need Git
   read/write access and permission to create `main`.
2. In Terminal, from your Developer folder, run:

   ```sh
   git clone https://github.com/cwkoenigs/ds-installer.git ds-tools &&
   sh ds-tools/install.sh --gitlab
   ```

   This is a full clone, not a shallow clone. If you already have a clean,
   up-to-date public clone, run just the second command using its folder name.
   A tools clone already pointing at GitLab supplies its own URL.
   You do not need to find the original install location.
3. If asked, paste the **tools** URL (HTTPS or SSH, no token). Check the destination,
   workspace and GitLab visibility. Type **MOVE** to confirm. Return cancels.
   To check without transferring anything, add `--dry-run`.
4. Run `tk where`. **Updates** should show GitLab. Run `tk status` to check
   your separate wiki. If it isn't selected, run `tk adopt .` inside its
   existing clone. An empty wiki can stay pending until its owner runs `tk init`.

The command pushes only the installer’s `main` history, verifies the exact
commit on GitLab and replaces this clone’s GitHub fetch and push URL. It
doesn't delete history, force-push, delete the GitHub project or change other
clones. It switches the active Mac installation in place, or installs in
the caller's folder if none exists. The transfer includes this repository's
source, shared UI, tests and release builder. After handoff, maintain
[the source and future releases](#develop-and-release-the-tools) in GitLab.
The tool does not move your wiki, its CI settings or independent projects.
The tool cannot confirm GitLab visibility for you.

**Interrupted?** Rerun `sh ds-tools/install.sh --gitlab` with the same URL.
An exact copy is recognized without another push. Different existing GitLab
content stops the transfer. Until `tk where` confirms GitLab, do not run
`tk update` or `ck update`.

**Maintainers:** protect `main` and review changes in GitLab. Anyone who can
change that branch can distribute executable updates. Use normal Git pushes
and merge requests from the tools clone. There is no ongoing GitHub sync.
Your wiki's own reviews, CI credentials and schedules are independent.

**Teammates:** clone the trusted GitLab **tools** repository, not the public
installer. From the folder where you want to work:

```sh
git clone "<your GitLab tools clone URL>" ds-tools &&
sh ds-tools/install.sh
```

Open a new Terminal tab. Run `tk where` to verify the GitLab address, then
`tk connect` to select the private **wiki**. The installation remembers the
tools origin even when launched from an unrelated project. Use your regular
Git credential helper or SSH agent; don't embed tokens in Git URLs.

## Update or repair

From any Terminal folder, including inside a project:

```sh
tk update
```

`ck update` does the same thing. Both download a temporary copy of `main`
from the **Updates** address shown by `tk where`. If a new runtime is needed,
the installer builds and checks it before switching both commands. A GitLab
installation never falls back to GitHub. Restart any open CLI or preview afterward.

**You don't need `git pull` for `tk update`.** It leaves your installer clone,
wiki, projects and agent profiles alone. Use `tk status` to check the selected
wiki. Updating the tools does not publish documents or change team standards.

### Update using an existing installer clone

If `tk update` reports **Could not download the installer** but regular Git
works, use the checkout you already have. Run this from the **Workspace**
printed by `tk where`. Replace `ds-setup` with your installer folder name
(for example, `ds-tools` on GitLab). Check that its `origin` matches **Updates**.

```sh
git -C ds-setup pull --ff-only &&
sh ds-setup/install.sh
```

Here `git pull` refreshes the clone; the second command installs that copy.
Don't run either step in the wiki. No second `tk update` is needed.

### First update from an older public GitHub release

These recovery commands are for the public installer **only**. On GitLab,
use the trusted tools checkout and rerun its installer from your workspace.

If the installed command doesn't recognize `update`, use this **once** in
any Terminal where `ck` or `tk` is available. It locates the workspace from
the installed shortcuts. If no installation can be identified, it stops; it
never installs into the current directory as a fallback.

```sh
uv run --no-config --no-project --python 3.12 https://raw.githubusercontent.com/cwkoenigs/ds-installer/main/update.py
```

If downloads from GitHub's raw file host are blocked, use Git and Python instead:

```sh
temp=$(mktemp -d) &&
git clone --quiet --depth 1 https://github.com/cwkoenigs/ds-installer.git "$temp" &&
python3 -IB "$temp/update.py"
```

### Roll back a release

From the workspace shown by `tk where`, run `sh ds-setup/install.sh --rollback`
using your installer folder name. This restores the previous runtime, including
its bundled library versions, if it is intact and from the same update source.
It does not undo edits to your wiki, projects or agent settings.

## Start with a document or project

No special "standards PDF" is required. Use a real document you already
have or a project's documentation. **Select the destination wiki first.**
If you cloned it already, run `tk adopt .` inside that clone once.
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
[docs/wiki-design.md](docs/wiki-design.md).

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

## Website and coding agents

```sh
tk open
```

This opens the published wiki. For local draft work, use
`tk preview` and choose **Draft with…**. Use
only documents and agents approved for this audience. Stop with Control-C.

Optional: from your workspace, run `sh ds-setup/install.sh --agents`
(substitute your installer folder name)
to point the Codex and Claude Code user skills at this workspace. Restart
the agent and verify it sees **team-knowledge**. Only an unmodified installer
skill can be redirected; a customized skill is never replaced. Normal setup
does not change existing agent instructions.
Cortex Code installations that read Claude skills can use it too. The
generated skill pins this installation's wiki, not an incidental shell
override. Do not install it into a profile for another audience.

## Already cloned the wiki?

With the updated tools installed, run this in your existing wiki folder:

```sh
tk adopt .
tk status
```

Or run `tk adopt "/path/to/your wiki"` from anywhere. You do not need to
type the URL, clone again, or move the folder. An empty clone gets one clean
local starter commit. An initialized wiki keeps its existing content. The
selection persists for `ck`, `tk` and their linked agents in this installation.
Use `tk open` for the website. **Pending** is normal for an empty remote;
`tk init` is only for the owner when ready to publish. Publication and hosted
refresh use HTTPS Git access even if the clone's origin uses standard SSH.

## Join a team without a clone

Run **`tk connect`** from any folder. Paste the private team wiki's **HTTPS
clone URL** when prompted. Do not paste a token, a source project or the
website URL. Use your regular Git read access. GitHub.com, GitLab.com and
self-managed GitLab subgroups are supported.

- **Connected** → run `tk open`. Both `ck` and `tk` now read the team's
  published branch. Use `tk status` to check it.
- **Pending** → if you own the empty private repository, run `tk init`
  (see below). Other teammates rerun `tk connect` after the owner publishes.
- **Disconnect** → `tk disconnect` returns to the local checkout. Restart
  any open preview after switching. Downloaded Git objects may remain.

Connecting changes only your workstation's reader, not Git push destinations.
A machine already using a maintainer-configured checkout can keep it; check
`tk status`.

## Start a new team wiki (owner only)

1. Create a blank **private** GitLab or GitHub repository without a README.
   Run `tk adopt .` inside an existing clone, or paste its HTTPS URL into `tk connect`.
2. If the result is **pending**, run `tk init`. Check the repository and
   branch in the preview, and verify **Private** in the host UI. An adopted clone keeps its current branch. For URL-only setup the default
   branch is `main`; use `tk init --branch trunk` if your host requires trunk.
3. Press Enter to cancel, or type `PUBLISH` to push one empty starter commit
   using your normal Git access. It includes wiki and CI files but no work
   documents, drafts, project data, standards or local history. The owner is
   connected automatically after verification. Run `tk open` to see the wiki.

`tk init --json` never pushes. If setup is interrupted, first run `tk connect`
to check whether publication succeeded. Never overwrite an existing repository.
Protect the default branch and set up reviewed source registration, CI access
and private site hosting separately using the new repository's deployment guide.
Your teammates only need `tk connect`, not `tk init`.

## What stays on your Mac

- The runtime, versioned releases and local commands live under `ds-work` in
  the chosen folder. New uv downloads and caches are local by default; explicit
  uv configuration is respected. The installer never changes the calling shell's
  directory.
- Normal setup links `ck` and `tk` from `~/.local/bin` to the new workspace.
  The most recently installed workspace provides those shortcuts; other
  installations and their data remain in place. Existing unrelated commands
  are not overwritten. If needed, setup adds a guarded PATH entry to zsh.
  No agent profiles are edited without `--agents`.
- Running from your home directory retains the older `ds-work/team-knowledge`
  and `ds-work/projects` layout. Keep the original directory on legacy
  installs. Inside the installer checkout both are kept under the ignored
  `ds-work` tree so work cannot be accidentally staged with the installer.
- Workspace selection does not copy another wiki's connection, documents,
  projects or Git history. Use `tk connect` to join an existing hosted wiki.
  Updating a workstation does not upgrade the team's hosted code.

## Develop and release the tools

### Where to edit

| Change | Source |
| --- | --- |
| Project commands and interactive menu | [src/ds](src/ds/), starting with [cli.py](src/ds/cli.py) and [shell.py](src/ds/shell.py) |
| Project scaffolds | [DS templates](src/ds/data/templates/); [wiki-specific templates](src/tk/templates/) |
| Wiki commands, adoption and imports | [src/tk](src/tk/), starting with [cli.py](src/tk/cli.py) |
| Drafting, citations and Zensical | [drafting.py](src/tk/drafting.py), [work.py](src/tk/work.py) and [web](src/tk/web/) |
| Terminal presentation | [Local shared UI](src/canon_lib/) and [TK terminal helpers](src/tk/terminal_ui.py) |
| Installation, updates and GitLab handoff | [install.py](install.py), [update.py](update.py) and [handoff.py](handoff.py) |
| Mac packaging and source checks | [scripts](scripts/), [mac](mac/) and [tests](tests/) |

For example, edit the welcome text in the wiki code and run `./dev tk open`
again. To inspect the project CLI without contacting Snowflake, run
`./dev ck --json doctor`. For a scaffold preview run:

```sh
./dev ck create demand-demo --type ml --dry-run --no-install --no-git
```

The developer wrapper uses this checkout's Python code, not a workstation
installation. It creates a development wiki once under `.dev/wiki`. Changes
to starter *data* apply to newly initialized wikis, not existing ones. If
you need a clean seed, stop the preview and move the development wiki to a
safe location first. Never put real team knowledge into the source tree.

### How canon-lib is maintained

Earlier releases installed a separate `canon-lib` wheel. This repository
keeps just the two UI modules that `ck` uses: [ui_style.py](src/canon_lib/ui_style.py)
for colors, labels and status messages, and [widgets.py](src/canon_lib/widgets.py)
for form fields. The Python import name remains `canon_lib`, but both modules
are built into the DS wheel. Maintain them here. They do not update separately,
contact Canon or supply team policy. TK has its own terminal helpers and uses
Zensical for the website.

This source tree starts from the executable Python source and starter content
already distributed in the Mac bundle. It includes the wiki and installer
tests plus local CLI and scaffold tests. It is not a mirror of older private
repositories, their full historical test suites or their Git histories.

### Test your change

Run from the tools repository:

```sh
./dev refresh
./dev test
```

`refresh` rebuilds the command map and the portable Python starter files used
by TK. Review those changes with the underlying source. The deploy-only ML
service is not part of the portable starter. If you change dependencies,
edit [pyproject.toml](pyproject.toml), run `uv lock` and review [uv.lock](uv.lock).
The full test run exercises the editable CLI, the installer and the Team
Knowledge suite against disposable data. GitLab transport tests are simulated;
they do not verify corporate access.

### Build a release

1. Commit the reviewed source, dependency lock and generated files on your
   working branch. The builder refuses uncommitted source changes.
2. Create a local release and verify the archive:

   ```sh
   ./dev build &&
   (cd dist && shasum -a 256 -c Team-Knowledge-Mac.zip.sha256 &&
     unzip -p Team-Knowledge-Mac.zip Team-Knowledge-Mac/REVISIONS.txt)
   ```

   The builder packages committed source and a clean wiki starter, not
   your development wiki or the active installation. It does not push,
   publish or change a user's installed commands.
3. Review the contents, including the bundled templates. To distribute the
   tested version, replace **both** release files in the checkout:

   ```sh
   cp dist/Team-Knowledge-Mac.zip dist/Team-Knowledge-Mac.zip.sha256 .
   shasum -a 256 -c Team-Knowledge-Mac.zip.sha256
   ```

4. Test the candidate with a separate workspace before merging. From the
   tools checkout, this checks the new release without switching your PATH
   or editing agent profiles:

   ```sh
   tools="$PWD"
   trial=$(mktemp -d) &&
   (cd "$trial" && sh "$tools/install.sh" --local &&
     ./ds-work/bin/ck doctor && ./ds-work/bin/tk status)
   ```

5. Commit the ZIP and checksum together. Review the source and release
   commits in the same merge request. After merge to the tools repository's
   `main`, teammates can run `tk update` or `ck update`. Merging source alone
   does not change the packaged application. No external build repository
   or personal GitHub synchronization is required.

Compare the installed source revision with the release record by running
`cat ds-work/current/Team-Knowledge-Mac/REVISIONS.txt` from the workspace
printed by `tk where`. A release records the source it was built from,
not the later commit containing the ZIP. For a bad update see
[Roll back a release](#roll-back-a-release).
