# DS + Team Knowledge · Mac installer

This public installer includes the DS preview CLI and an empty Team Knowledge wiki. Git and [uv](https://docs.astral.sh/uv/) are required. The first run downloads Python 3.12 if needed and installs dependencies. No GitHub login, SSH key, or GitHub CLI is needed.

## Install and test

Paste this into Terminal. Setup installs outside this checkout and will not overwrite an existing `~/ds-work` directory.

```sh
git clone --depth 1 https://github.com/cwkoenigs/ds-installer.git ~/ds-installer &&
sh ~/ds-installer/install.sh &&
cd ~/ds-work/Team-Knowledge-Mac &&
unset DS_TK DS_DEFAULTS DS_FAKE &&
./tk status &&
./ds-preview create first-forecast --type ml --dry-run
```

Look for `provider local`, zero projects, and a list of files for the forecast project. The dry run does not create that project or deploy anything. The installer does not replace an existing global installation.

## Open the local wiki

```sh
cd ~/ds-work/Team-Knowledge-Mac
./tk preview --port 0
```

The draft opens in a browser. Select **Agent prompt** for document seeding instructions. Use only approved materials and an approved agent. Press Control-C to stop the server. Use `./tk open --port 0` for the published view or `./ds-preview /` for the CLI menu.

**Keep work documents out of the public installer checkout.** The installed wiki is a separate local Git repository with no remote. Connect it only to a private, authorized destination. See `START-HERE.md` and `team-knowledge/DEPLOY.md` in the installed folder. The preview CLI can deploy to real infrastructure; use dry runs until your targets have been verified.

If downloads failed after extraction, retry with `cd ~/ds-work/Team-Knowledge-Mac && sh Setup.command`. Do not overwrite or move an installed wiki.
