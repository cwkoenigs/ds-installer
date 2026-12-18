# DS and Team Knowledge for Mac

Use Git and uv. Setup installs Python 3.12 and the tools in your home directory.
No GitHub login is required. The first installation needs package downloads.

## Update an existing install

Quit the old CLI or stop the local website with Control-C first.

```sh
cd ~/ds-installer &&
git pull --ff-only &&
sh install.sh &&
cd ~/ds-work/current &&
./ds-preview /
```

## First installation

```sh
git clone https://github.com/cwkoenigs/ds-installer.git ~/ds-installer &&
sh ~/ds-installer/install.sh &&
cd ~/ds-work/current &&
./ds-preview /
```

Choose **/check** to see the connected wiki, **/find** to look up published
knowledge, or **/create** to start a project. Exit with **/exit**.

## After creating a project

When you see **Project ready**, setup is complete. Press Enter on
**Open in Cortex Code** to start working in that folder. If Cortex Code
is unavailable, the CLI offers VS Code when installed. Use `/edit` to open
the current project later. Neither editor is required.

Use `/run` for the optional sample and tests. Use `/check` for team guidance.
You can work locally without registering the project or publishing anything.

To resume later, run `~/ds-work/current/ds-preview` from your project folder.
You do not have to create the project again.

## Open the website

```sh
~/ds-work/current/tk open --port 0
```

Use `~/ds-work/current/tk preview --port 0` to work with private drafts instead.
Use the **Agent prompt** page for seeding. Stop the website with Control-C.
Agent integration is optional: `sh ~/ds-installer/install.sh --agents` installs
the user-level team skill for Codex and Claude Code. It refuses to overwrite
different skills. Restart your agent to use it.

## What changes on update

Git pull updates the distribution checkout. Running the installer switches
`~/ds-work/current` to new code after setup succeeds. Use the current launchers,
not a copy from a previous release. If setup fails, check the error and rerun
the same installer; no need to delete the previous installation.

Your wiki is at `~/ds-work/team-knowledge`. For an original installation,
this links to the wiki in `~/ds-work/Team-Knowledge-Mac/team-knowledge`.
**Keep the original directory.** The installer doesn't move your projects,
replace wiki files or modify your Git history, remotes, CI or hosted site.
Previous releases stay in place. Existing custom `DS_TK` settings still select
your external launcher instead of the bundled reader.

Keep work files out of this public installer checkout. A new wiki starts empty
with no remote. Use only approved private destinations for work content.
