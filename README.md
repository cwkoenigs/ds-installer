# DS and Team Knowledge for Mac

**Run setup from the folder where you want to work.** The installer uses
the Terminal's current folder, not your username or the location of the script.
`ck` opens the project menu and `tk open` opens the wiki.

## First install

Open Terminal in your chosen folder (for example, your Developer folder).
You need Git, uv and initial package downloads. Setup uses Python 3.12.
No GitHub sign-in is needed for this installer.

```sh
git clone https://github.com/cwkoenigs/ds-installer.git ds-installer &&
sh ds-installer/install.sh
```

Stay in the parent folder. If you already have the installer here, use
[Update or repair](#update-or-repair). If it lives elsewhere, call the
script by its path from the folder you want. A different starting folder
means a separate installation, not a move. No existing files are migrated.

In a normal work folder, the result is:

```text
your-folder/
  ds-installer/      public tools checkout
  ds-work/           launchers, Python environment and releases
  team-knowledge/    local Git wiki and private drafts
  my-project/        created only when you choose to start a project
```

An existing wiki named `team-knowledge` here is reused. If it is an empty
clone, setup adds the starter **inside the clone**, preserving its Git origin
and branch. An unrelated, nonempty folder is never replaced. Running setup
inside an empty or initialized wiki clone uses the clone itself. The tool and
project folders in that case are ignored by Git. No installation pushes files.

The installer prints the paths it chose. Open a new Terminal tab and type
**`ck`**. The menu works from anywhere. Run `ck doctor` and `tk status` to
check the project parent and wiki. A configured project parent or an explicit
`ck create NAME --dir PATH` takes precedence.

**Keep the install entirely local:** use `sh ds-installer/install.sh --local`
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

## Update or repair

Quit the previous CLI and stop local websites with Control-C. Return to
the **same workspace folder**. Run the following there, not from inside
the installer checkout. For a local-only install keep using `--local`.

```sh
git -C ds-installer pull --ff-only &&
sh ds-installer/install.sh
```

Open a new Terminal tab and type `ck`. If the installer folder doesn't exist,
use **First install** instead. If setup
was interrupted, fix the reported problem and run `sh ds-installer/install.sh`
again. Re-running checks the installed files and rebuilds damaged tools beside
the previous runtime. Do not delete your wiki or projects.

To return to the previous intact runtime after an upgrade:

```sh
sh ds-installer/install.sh --rollback
```

Rerun normal setup to return to the downloaded version. Rollback does not undo
wiki edits, agent settings or project changes. It needs a retained, unchanged
previous runtime. Restart the CLI or website after switching.

## Website and coding agents

```sh
tk open
```

This opens the published wiki. For local draft work, use
`tk preview` and follow **Agent prompt**. Use
only documents and agents approved for this audience. Stop with Control-C.

Optional: from the same folder, run `sh ds-installer/install.sh --agents`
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
tk connect .
tk status
```

Or run `tk connect "/path/to/your wiki"` from anywhere. You do not need to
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
   Run `tk connect .` inside an existing clone, or paste its HTTPS URL into `tk connect`.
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
