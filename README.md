# DS and Team Knowledge for Mac

This repository distributes two commands: **`ck`** creates and opens projects,
and **`tk`** manages team knowledge. Your wiki and project repositories are
separate from this installer.

**Saw `canon-lib` during setup?** It's the terminal UI library used by `ck`.
It comes with the installer. You don't need to clone Canon, sign in to its
repository, or update the library separately.
[What ships and who maintains it](#how-canon-lib-is-maintained).

## Already have the wiki folder?

If `tk` is installed, open Terminal **inside your existing wiki clone** and run:

```sh
tk adopt .
```

Dot means **this folder**. If `adopt` is unknown, [update the tools](#update-or-repair)
first. From somewhere else, run `tk adopt` and drag the folder into Terminal.
No GitLab URL or second clone is needed.
Check the selected path and branch with `tk status`. Use `tk open` for the
wiki or `tk ingest` to start a private draft.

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

Keep two separate private repositories: **ds-tools** distributes the installer
and packaged software. **team-knowledge** holds your reviewed wiki. Never put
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
the caller's folder if none exists. Only the installer and its bundled
release are transferred, not separate upstream development repositories.
Your team can distribute that release immediately. To build its own replacements,
it also needs [the source and build process](#how-canon-lib-is-maintained).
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

1. Run **`tk ingest`**. Drag one approved file or project folder into the
   Terminal prompt and press Return. Or give it an HTTPS **project** clone
   URL without credentials. These are alternatives, not a checklist:

   ```sh
   tk ingest "$HOME/Documents/Operations guide.pdf"
   tk ingest .                   # from the source project, not the wiki
   tk ingest https://gitlab.example.com/group/project.git --dry-run
   ```

   Remove `--dry-run` to save the previewed inputs. A repository supplies
   its committed README.md and eligible Markdown, text and reStructuredText
   files under docs/, not working edits or code. For a local clone, fetch
   first if needed: TK uses the last fetched default branch when available.
   A URL uses a temporary shallow clone with your existing Git access.
   This is a snapshot, not registration for scheduled collection. Run the
   same command to refresh. TK will not replace a manually edited copy.
2. Run **`tk preview`**. Review the filenames, then click **Draft with Cortex**.
   Cortex Code uses Sonnet 5.5 (`claude-sonnet-5-5`). If only Codex is
   installed, you’ll see **Draft with Codex**. When both are present you
   can choose either. Keep Terminal running. Open a generated page and
   follow its citations back to the named document and line or page.
3. After checking the citations, a maintainer in a current wiki checkout can
   run `tk preview --check` and use the printed `tk preview --stage` command.
   Review the branch before sharing it through your normal Git review.

**What the agent receives:** opening the preview does not invoke a model.
A click sends extracted text from previously uncited inputs to the selected
CLI's provider. Use only accounts and documents approved for this audience.
TK checks each quoted passage against the source before it writes new local
pages. This checks the citation, not the interpretation. No automatic
publishing, policy changes, or replacement of your existing drafts.

**No copy and paste needed.** From Terminal, `tk draft` runs the same action.
Use `tk draft --agent codex` to choose Codex explicitly. Cortex requires
batch access through your Snowflake account. After a Cortex error, switching
to Codex requires a new click or command; TK never resends text silently.
If neither CLI is installed, `tk preview --prompt` is still available.

The built-in reader handles UTF-8 Markdown, text, reStructuredText, CSV,
TSV and selectable text in Mac PDFs. Export scans and other formats to
searchable PDF or text first. Each request takes up to 180,000 UTF-8 bytes,
skipping whole files rather than cutting passages. Check the notices for gaps.
Use `tk find --inputs "cutoff"` for local source text, `tk find --draft "cutoff"`
for drafts, and `tk find "cutoff"` for published knowledge. Only separately
approved standards are requirements.

## Website and coding agents

```sh
tk open
```

This opens the published wiki. For local draft work, use
`tk preview` and choose **Draft with Cortex** or **Draft with Codex**. Use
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

## How canon-lib is maintained

### What gets installed and why

The Mac installer puts a prebuilt Python package (a wheel) in the release's
isolated Python 3.12 environment under `ds-work`. It does not install Canon
globally, add it to your projects, or connect your wiki to a Canon service.

| Component | What it uses |
| --- | --- |
| `ck` (the DS project CLI) | `canon_lib.ui_style` for terminal colors, labels and status messages; `canon_lib.widgets` for interactive form fields. Reusing these keeps the project UI consistent. |
| `tk` (Team Knowledge) | Its own terminal helpers and Zensical for the website. It does not import `canon_lib` directly. |
| Team standards | Reviewed content in the wiki repository. Installing a library version does not approve or change policy. |

The bundle includes the **library package**, not just the two modules DS
imports. It does **not** include the Canon handbook or the Canon repository.
Seeing `canon-lib` in the install log means uv is installing the bundled wheel,
not fetching a private Canon checkout. Python and other packages may still
need initial downloads.

### Check exactly what shipped

The current bundle includes **`canon-lib` 0.2.0** (tag `canon-lib-v0.2.0`,
commit `f4113e7`). The archive is the source of truth for each release.
From the **installer checkout**, verify its checksum, list the three source
revisions and print the bundled wheel's version and hash:

```sh
shasum -a 256 -c Team-Knowledge-Mac.zip.sha256
unzip -p Team-Knowledge-Mac.zip Team-Knowledge-Mac/REVISIONS.txt
unzip -p Team-Knowledge-Mac.zip Team-Knowledge-Mac/runtime/requirements.txt | grep '^\./canon_lib-'
```

To compare with the **active installation**, run these from the workspace
shown by `tk where`:

```sh
cat ds-work/current/Team-Knowledge-Mac/REVISIONS.txt
ds-work/current/Team-Knowledge-Mac/runtime/.venv/bin/python -I -c 'from importlib.metadata import version; print(version("canon-lib"))'
```

### Who updates it

A new Canon commit does **not** flow automatically to workstations. The
release maintainer chooses when to ship it. An installer update can show
`canon-lib` in the log even when its version has not changed. Teammates only need the
[normal tools update](#update-or-repair). Don't run `pip install -U` in the
managed environment: local changes are not a team release and may be replaced
on repair.

1. **Canon maintainer:** change the source blocks, not the generated modules
   under `lib/src/canon_lib`. Regenerate with `python3 scripts/build_lib.py`,
   run `python3 scripts/build_lib.py --check` and the library tests, then
   bump the version in `lib/pyproject.toml`, commit and tag the reviewed release.
2. **DS maintainer:** update the `canon-lib[tui]` Git reference in DS's
   `pyproject.toml`, run `uv lock`, review the resolved commit in `uv.lock`,
   test `ck` and commit both files. The Mac builder uses the exact locked
   commit's `lib/` tree, not the tip of the Canon branch.
3. **Release maintainer:** build from clean, reviewed DS and Team Knowledge
   source checkouts. Use an empty Team Knowledge starter, never a populated
   company wiki. The Canon checkout must contain the locked commit.

   From the **DS source root**, with the other two source checkouts beside
   it under the example names below:

   ```sh
   out=$(mktemp -d) &&
   uv run --locked python scripts/build_work_mac.py \
     --kit ../team-knowledge --canon ../canon \
     --output "$out/Team-Knowledge-Mac.zip" &&
   (cd "$out" && shasum -a 256 Team-Knowledge-Mac.zip > Team-Knowledge-Mac.zip.sha256 &&
     shasum -a 256 -c Team-Knowledge-Mac.zip.sha256)
   ```

4. **Tools repository maintainer:** review the archive and checksum in
   `$out`. Check the source revisions and confirm there is no team data.
   Test a clean install and an upgrade with a disposable wiki. Submit the ZIP
   and matching checksum together for review in the tools repository. Update
   the version note above when the pin changes. After merge to `main`,
   `tk update` or `ck update` installs the reviewed release.

**What the GitLab handoff does not transfer:** this repository contains the
installer and a built release, not the full DS, Team Knowledge and Canon development
repositories. Moving it to GitLab gives your team control of distribution,
not an automatic feed of upstream fixes. For independent builds, retain
access to those sources or mirror them internally, including the pinned
Canon revision and tags. If the Canon host changes, update DS's Git dependency
URL and lockfile before rebuilding. The build script lives in DS, not here.
