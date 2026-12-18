# DS and Team Knowledge for Mac

Type `ck` for the project menu or `tk open` for the team website.
Run either from any directory. There is no launcher path or username to enter.
The commands use the active installation under your own Mac home folder.

**A normal first install creates an empty local wiki.**
It doesn't connect to a company, publish a project or replace an existing DS tool.

You need Git and uv. Setup uses Python 3.12 (downloaded by uv if needed).
Allow package downloads on the first run. No GitHub browser login is needed
for this installer. If you already have a private team wiki, see "Join a team"
below before first setup.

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

For a **new** workstation, if a maintainer has given you a trusted private
Team Knowledge repository, clone it into the empty destination **before**
first setup. Use your own normal Git read access, never a collector token.
For a self-managed GitLab host, set `GITLAB_URL` to the team's HTTPS origin
in the environment used by your terminal and agent.

```sh
printf 'Trusted private wiki clone URL (no embedded credentials): ' &&
IFS= read -r wiki_url &&
mkdir -p ~/ds-work &&
git clone -- "$wiki_url" ~/ds-work/team-knowledge
```

Paste the URL at the prompt. If the clone fails, stop.
Then run **First install**. Check `tk status --json` for
the expected provider and branch before working. Do not replace
an existing wiki. For a separate trusted checkout, the CLI also honors
`DS_TK` set to that checkout's absolute `tk` launcher path.

For a new team, the maintainer sets up a separate private repository, protected
reviews and collection following `~/ds-work/team-knowledge/DEPLOY.md`.
A project isn't shared just because it exists locally. Hosting, credentials,
scheduled jobs and access-controlled publishing are separate from workstation setup.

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
