# DS and Team Knowledge for Mac

Type `ck` for the project menu or `tk open` for the team website.
Run either from any directory. There is no launcher path or username to enter.
The commands use the active installation under your own Mac home folder.

**A normal first install creates an empty local wiki.**
It doesn't connect to a company, publish a project or replace an existing DS tool.

You need Git and uv. Setup uses Python 3.12 (downloaded by uv if needed).
Allow package downloads on the first run. No GitHub browser login is needed
for this installer. Already have a private team wiki? Install normally, then run `tk connect`.

## First install

Paste the whole block into Terminal, not into the DS menu:

```sh
git clone https://github.com/cwkoenigs/ds-installer.git ~/ds-installer &&
sh ~/ds-installer/install.sh
```

Open a new Terminal tab and type **`ck`**. The command menu opens directly.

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

Quit the previous CLI and stop local websites with Control-C. Pulling alone
updates only the installer. From Terminal run:

```sh
git -C ~/ds-installer pull --ff-only &&
sh ~/ds-installer/install.sh
```

Open a new Terminal tab and type `ck`. If the installer folder doesn't exist,
use **First install** instead. If setup
was interrupted, fix the reported problem and run `sh ~/ds-installer/install.sh`
again. Re-running checks the installed files and rebuilds damaged tools beside
the previous runtime. Do not delete your wiki or projects.

To return to the previous intact runtime after an upgrade:

```sh
sh ~/ds-installer/install.sh --rollback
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

Optional: `sh ~/ds-installer/install.sh --agents` adds the team skill to
the Codex and Claude Code user skill directories. Restart the agent and
verify it sees **team-knowledge**. Setup refuses different existing skills.
Cortex Code installations that read Claude skills can use it too. The
generated skill pins this installation's wiki, not an incidental shell
override. Do not install it into a profile for another audience.

## Join a team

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
   Run `tk connect` and paste its HTTPS clone URL.
2. If the result is **pending**, run `tk init`. Check the repository and
   branch in the preview, and verify **Private** in the host UI. The default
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

- New projects default to `~/ds-work/projects`. Use `ck create NAME --dir .`
  to work under the current directory instead. Your configured project parent
  still wins. Older projects in `~/ds-projects` remain where they are.
- Your separate Git wiki is at `~/ds-work/team-knowledge`.
- Tools are under `~/ds-work/releases`. The commands in `~/.local/bin`
  follow `~/ds-work/current` on updates and rollback. Setup does not take over
  `ds`, replace existing commands or change the parent shell's directory.
  If needed it appends one guarded PATH line to your interactive zsh settings.
  For an already-open tab, run `export PATH="$PATH:$HOME/.local/bin"`.
  Verify with `command -v ck tk`. If you maintain a linked shell profile,
  add that export yourself. The original long launchers still work.

On early installs it links to `~/ds-work/Team-Knowledge-Mac/team-knowledge`;
**keep that original directory**. Setup leaves projects, wiki contents, Git
history, remotes and hosted CI in place. Updating this reader does not update
your team's server code. Keep all work files out of this public checkout.
