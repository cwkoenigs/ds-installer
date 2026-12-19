# DS and Team Knowledge

**Installed from GitHub?** Run `ck` for projects or `tk open` for the wiki.
After creating a project, Enter requests an editor window and returns to
the shell. Samples and tests are optional under `/run`. Run `ck` again from
your project to work there. Use `tk preview` for drafts. The rest of this
guide is for a standalone archive, not an installed workstation.

## Standalone archive

Use this folder as a side-by-side installation. You need Git, uv and access to Python package downloads. Move it to a permanent folder outside an existing Git repository before setup. On macOS open Terminal in that folder and run:

```sh
sh Setup.command
sh Walkthrough.command
./ds-preview --json create first-forecast --type ml --no-install --no-git --dry-run
```

A successful plan has `ok: true`, `dry_run: true` and a knowledge revision. It creates no project and contacts no Snowflake service. Zero accepted standards is normal in a new wiki. Run `./ds-preview /` for the interactive menu. Use the leading `./` so your original command is not selected. No system installation or shell profile change is necessary.

## Optional: let your coding agent use the same workflow

Use the standalone walkthrough first if you just want to explore. On a trusted
workstation, run **`sh Setup.command --agents`** instead of normal setup or
afterwards. It adds the same `team-knowledge` skill to the current user's
Codex and Claude Code skill folders. It never replaces a different skill.
A new kit starts with an empty wiki. If you have a team checkout, set `DS_TK`
to its trusted absolute launcher before installing the skill. The skill pins
that choice and this kit's launcher, not the current shell's `ds` command.
The skill applies across projects: use a separate profile for a different team.

Start a fresh session in the intended project or its parent. Try:

> Preview a Python library called daily-audit in this folder. Which standards
> apply? Cite the current revision and separate requirements from examples.
> Don't create anything yet.

Check the destination and evidence. If the wiki is empty, expect no standards.
An agent should find exceptions in full pages, not guess from a search snippet.
Recording a new note is local and opt-in. It is not publication or policy.
To disconnect, remove only the generated `team-knowledge` skill copies from
`~/.agents/skills` and `~/.claude/skills` (or your configured Claude folder).
Keep customized files. Normal setup and the CLI work without the skill.

## Watch a finding become a standard

The walkthrough pauses at five steps; press Return to proceed or Ctrl-C to stop.
It creates disposable Git repositories using synthetic data and simulates the
two reviewers. No remote is contacted. To run without pauses use
`sh Walkthrough.command --auto`. Use a fresh kit; it verifies the bundled wiki
files before copying them. Your own documents and drafts are never imported.

In `./ds-preview /`, use **/find** to search, **/create** to start a project,
**/check** to see current policy and collection status and **/record** to
preview a local note. Select Save local note to write it. You still review and
commit in the project. Creating a folder never adds it to a collector.
For an existing project, use **/open** before **/check**. The check separates
local note edits from committed versions and those indexed by the wiki. A
recognized, unregistered private project gets a maintainer handoff when the
wiki supports registration via CI. Merely checking does not open a review.

## Start the wiki

1. Run `./tk preview`. Leave that Terminal window open. You can also open `team-knowledge/Preview.command` on a Mac.
2. Copy only approved work files into `team-knowledge/work-documents/`. Open the **team-knowledge** subfolder in your company-approved coding agent. Paste the prompt from the preview.
3. Refresh the browser to inspect citations and open questions. Nothing automatically goes to GitHub, GitLab or Snowflake. The agent may use a hosted model according to its settings. Review before sharing.

Use `./tk open` for the normal wiki. It reads only published material. For team deployment, read `team-knowledge/DEPLOY.md`. Only the inner wiki is initialized as a Git repository. It starts with no remote. Connect it to your company’s private repository, never your personal GitHub. Do not commit this outer installation folder, any credentials, original documents, or private drafts.

## Use an existing corporate wiki

Set `DS_TK` to the absolute path to its trusted tk launcher in this shell. Both commands will use it instead of the empty copy. Use `GITLAB_URL` for a self-managed GitLab as described in the deployment guide. Reopen a fresh shell to return to the local defaults. If you already set either variable, check it before using the kit.

## Safety and rollback

The name ds-preview does not disable live deployments. Do not use deploy or promote against real targets until the work environment and permissions are verified. Docker and Snowflake tools are optional for local work. Existing user-level DS settings may still be read. Test in an authorized non-production environment first.

For upgrades extract a new folder, run setup and point it at the same approved corporate wiki. The original ds stays untouched. Keep your previous folder until all local work and drafts are backed up. Never replace your only wiki or reuse an old environment in a different directory.
