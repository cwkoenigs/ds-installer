# Deploy on a private team host

Use one knowledge repository per audience. Do not point a personal pilot at work data. A wiki can disclose facts from multiple sources; source repository permissions do not follow the text into the wiki.

## Seed existing projects and handbooks

One maintainer can prepare the initial collection and configuration together. This replaces the initial `configure` command below, not the private host setup. Start from a clean extraction or a trusted, up-to-date clone of the central wiki. Do not use a demo repository.

1. Initialize the kit with `python3.12 team.py init`. Copy `seed.example.toml` to `seed.toml`. Use only the sources approved for this audience. The recipe stays on your workstation. The selected content and hosted collection settings will be in the review.
2. In the wiki section name the central repository and the projects. The default source namespace is the parent of the wiki; use `namespace` for a different source group. For GitLab set `gitlab_url` and `GITLAB_URL` to the same HTTPS origin. For GitHub remove `gitlab_url`. Supply only the read-only `KNOWLEDGE_SOURCE_TOKEN` for hosted reads. No remote is created by seeding.
3. Each reference block selects a unique label, literal paths and either a hosted `repository` or a local Git `checkout`. You can omit the wiki section for a local handbook-only seed. Local checkouts use committed snapshots; update your clone first. The collector does not copy working files or execute source code.
4. Run `python3.12 team.py seed`. Check the list and run `python3.12 team.py seed --apply PREVIEW_ID` with the printed ID. A different result, missing selection or blocked document stops the operation. Inspect the branch using the printed diff before sharing it. Use a new preview after changes.
5. For a new private repository, push the **clean** main branch first, set up protection and review, then push only the seed branch and open a PR or MR into main. For an existing wiki use normal branch review. Do not merge or publish material until it is appropriate for the entire audience. After merge, update your checkout, run the online checks below and enable scheduled maintenance.

The seed is additive. A project without eligible documents still appears in the repository list after collection. Scheduled maintenance follows registered projects and the exact hosted reference paths imported. Rerun the recipe to add new handbook files. Local-only references require a new seed or import to refresh. Removing a selection does not delete published records. Standards still require separate review.

## One-time setup

**Using the Mac installer?** Create a blank **private** project in the team
group. Leave the README option unchecked. Run `tk connect` and paste its
HTTPS clone URL without credentials. If it reports **pending**, only the
owner should run `tk init`. It previews one clean commit, not the contents
or history of the current wiki. Default branch is `main`; for a different
host default use, for example, `tk init --branch trunk`.

Check the exact host, group, repository, branch and **Private** setting in
the host UI. A successful anonymous read blocks publication; a failed one
does not prove privacy. Press Enter to cancel. Only typing `PUBLISH` at
the confirmation pushes the empty starter using your normal Git access.
`tk init --json` and noninteractive invocations are previews only. If
publication is uncertain, rerun `tk connect` first. Never force a retry.
Check branch permissions and the host default if verification fails.

After connection, run `tk open`. A second reader only needs `tk connect`.
Protect the default branch and verify CI before sharing content. No sources,
discovery, collector access or hosted Pages are enabled by this action.
Register the first project using [the registration workflow](#register-an-additional-project).
For administration use a separate trusted clone of the new private repository,
not your workstation reader. Keep drafts and source documents private.

**Manual setup instead** (for maintainers not using the Mac installer):

1. Inspect the chosen edition locally. Remove any material not suitable for everyone who may access the repository **before creating shared Git history**. Use the clean edition if the audience is uncertain. A later deletion does not remove Git history.
2. Create an **empty private** repository on the intended host. Do not initialize a README there. From a fresh extraction run `python3.12 team.py init`. Run the matching configuration command below with your real repository paths before publishing. GitLab is the default work path. Examples use main. The team clone, host default branch and configuration must agree.
3. Configure a protected default branch, a required passing verification job and human review, including code owner review for CI, configuration, agent instructions, standards and recipes. Prevent force pushes and deletion. Never give the bot protection bypass. Only trusted maintainers should be able to change CI, access protected secrets or run privileged workflows.
4. Keep publication disabled until the repository and site audiences are verified. Use a designated service identity for private sources; credentials are not bundled.

```sh
# Example: GitLab group, including a subgroup
python3.12 team.py configure gitlab company/data/team-knowledge --source company/data/forecast --source company/data/reporting --title "Data Science"
# OR GitHub organization
python3.12 team.py configure github data-team/team-knowledge --source data-team/forecast --title "Data Science"
```

Use `--namespace` to select a different source group and `--site https://...` for an authenticated site root. Use `--personal` only for a personal GitHub namespace. `--discover` explicitly opts into namespace discovery instead of an allowlist. Restrict the credential to appropriate repositories. Review scope changes like access changes. For self-managed GitLab, set `GITLAB_URL` to the HTTPS origin on every workstation before configuration and use; CI uses the server origin. Do not use a URL with embedded credentials.

```sh
git diff -- knowledge.toml
git add -- knowledge.toml
git commit -m "Select the team namespace and collection scope"
python3.12 team.py check
git remote add origin <private-https-repository-url>
git push -u origin main
```

## Keep an imported handbook current

This is optional. A one-time import does not give the collector access to the original. To refresh on schedule, first merge the selected import, then include its label and repository in the same configuration command as your project list. Example for a preloaded copy, **only if** both source repositories are present under your team's namespace with those paths:

```sh
python3.12 team.py configure gitlab company/data/team-knowledge \
  --source company/data/forecast --track standards=company/data/canon \
  --track practices=company/data/skills-os --title "Data Science"
```

Use actual names. For a clean copy use labels from your own imports. Configuration replaces the selection, so include every mapping you want to retain. A mapped handbook is excluded from general discovery. Only previously imported paths are read; new neighboring files are not opted in. The source reader needs access to each mapped repository. Moved or missing files block the refresh. Review imports before ordinary project collections; maintenance opens one review at a time and the next run picks up remaining work. Updating the library never edits an accepted rule.

## Credentials

Use the platform's secret store. Do not commit tokens, reuse a personal all-repositories token or paste credentials into an agent chat.

| Name | Scope |
|---|---|
| KNOWLEDGE_SOURCE_TOKEN | Read-only API access to the registered source repositories, repository metadata, trees and blobs. GitLab: read_api on the source scope. GitHub: selected repositories with Contents read. |
| KNOWLEDGE_REVIEW_TOKEN | Knowledge repository only. Needs API access to open a PR/MR and Git HTTPS push to review branches. GitLab: scoped project token with API and repository write privileges. GitHub: Contents and pull requests write. |
| KNOWLEDGE_ENABLED | Set to true on the host after the private destination and credentials are ready. Local profiles cannot submit. |
| KNOWLEDGE_PRIVATE_PAGES | GitLab only. Keep unset until Pages access control is enforced. |

On GitHub the workflow can use its short-lived GitHub token for review if repository policy permits Actions-created PRs. Such PRs may require a maintainer to authorize a check run. On GitLab use protected, masked variables and a runner permitted to access the private Git host; use a protected default-branch schedule. Review untrusted changes without passing them protected secrets.

## Prove it before inviting readers

- With the two credentials supplied securely to a maintainer shell, run `python3.12 team.py doctor --online`. Check the target, protected branch, reachable count and changed document count. It does not publish or prove write permission.
- GitLab: use **Build → Pipelines → New pipeline** on the protected default branch. Configure a daily GitLab pipeline schedule for that branch. GitHub: run **Actions → Team Knowledge** on the default branch; the workflow also runs at 14:17 UTC daily when enabled.
- Confirm a review opens with source revisions and the expected scope. Reject unsupported statements. Merge only the reviewed change. Run again; confirm no duplicate review. Change one harmless project note, verify it is invisible before source merge, and verify it appears after collection and a separate wiki merge.
- Verify from a second workstation using the reader and a new project preview. Confirm a signed-out browser cannot retrieve the homepage, an article, a CSS asset or the search index.

## Private site

`python3.12 -m pip install -r requirements.txt` in an isolated environment, then `python3.12 team.py build` emits the verified static site in `public/`. Never deploy the repository root. Never expose `server.py`. GitLab Pages requires version 17.10+ here. Set Pages visibility to **Only project members** and verify the host reports private Pages before setting KNOWLEDGE_PRIVATE_PAGES=true. A failed access check prevents the job publishing. For GitHub, use an approved private host with sign-in on **every** deployment URL. The bundled workflow checks the build but deliberately never enables public GitHub Pages.

## Two-person pilot

Test one approved, low-risk source with one author and an independent reader.
Use an existing private wiki and normal protected-branch reviews. The reader
needs no development tools or write credentials. Do not grant broader access
just to pass the test.

1. **Choose a real question.** Pick a project-specific exception with a
   reproducible example. Agree on the question, not the answer. Record the
   source commit, who may read it, and the published wiki revision. Check that
   an account outside that audience cannot read the site.
2. **Publish normally.** The author changes a project note through review.
   Before the project merge, verify that ordinary collection ignores the edit.
   After the merge, review and merge the wiki proposal separately. Do not
   approve a team standard just to exercise collection.
3. **Ask the reader**, without giving a page, keyword or expected result:
   “How should the next project handle this case? Show the evidence, tell me
   whether it is policy, and what you could not verify.” Ask them to use their
   normal browser or Git (see “Read without installing anything” in the wiki README). Check
   the source and wiki revisions behind the answer, not merely the wording.
4. **Correct, then withdraw** a safe test finding through the same review
   process. Use an explicitly temporary example, not a false operational rule.
   Check the reader still sees the previously published version during review.
   After each deployment, reload and repeat the question in a fresh session.
   The correction should replace the old claim. The withdrawn article should
   disappear from the current index, search and direct URL. Git history is
   retained. Simulate access loss only in the isolated test, not on live staff.
5. **Compare total work.** For each change log author, reviewer and reader
   minutes separately from pipeline wait time. Record revisions, incorrect or
   stale answers, retries, and the steps a manual Markdown edit would need.
   If the simpler path stays equally current with less total work, prefer it.

| Change | Source and wiki revisions | Reader result and citation | Active minutes (author / reviewer / reader) | Wait and retries |
| --- | --- | --- | --- | --- |
| First publication | | | | |
| Correction | | | | |
| Withdrawal | | | | |

Stop rollout on an audience leak, a draft treated as policy, stale current
advice or a lost source. Preserve the last verified build, investigate the
failed check and rerun the handoff before inviting more readers.

## Register an additional project

### From an existing project, without a write token on the workstation

1. Run `ds check` or `tk status` inside the source repository. With a recognized
   origin, an unregistered project gets a handoff to the wiki, not a change to the
   project. A missing origin, wrong namespace, exclusion or local-only collection
   does not offer this link. For older wikis use the maintainer path below.
2. Verify the wiki audience is allowed to see the documents. Give the collector
   read-only access to the private source. Do not share the CI tokens with developers.
3. An authorized maintainer uses the link on the wiki's **protected default branch**:
   - GitHub: [Run workflow](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)
     and paste the exact `owner/project` into `register_source`.
   - GitLab: check the branch and [prefilled variable](https://docs.gitlab.com/ci/pipelines/#run-a-pipeline-by-using-a-url-query-string)
     `KNOWLEDGE_REGISTER_SOURCE=group/subgroup/project` and run the pipeline.
     If pipeline variables are restricted, use the maintainer path below.
   - The wiki workflow must already be enabled. Empty input means **normal
     maintenance**, not registration. Scheduled runs ignore registration inputs.
4. The job checks the private target, protected branch and current commit, then
   uses the read-only identity to verify the named private source and its default
   branch tree. It only proposes a change to the wiki allowlist. A retry at the
   same revision reuses the existing review. Before merging, check the audience
   and the single added source. No project files, permissions or policies change.
5. After merge, the project is in scope. Run ordinary maintenance or wait for the
   schedule, then inspect and merge the separate collection review. Only then does
   `ds check` show the published source revision. An individual note can still
   be local or committed but not yet indexed.

### Maintainer fallback and provisioning

An owner authorizes the service reader on the source first. From an up-to-date hosted checkout use `python3.12 team.py register group/project` for a review branch or add `--submit` for a PR/MR with the scoped review credential. The source is not edited. Confirm the next collection reads it. If registration fails after the initial push, choose **Resume registration only** in the local creator or run only the printed registration command. It verifies the protected knowledge branch and recovers an identical remote registration branch without creating another project. For a new private repository, set workstation-only KNOWLEDGE_CREATE_PROVIDER and KNOWLEDGE_CREATE_TOKEN plus the registration credential. The creator identity must be allowed to provision private projects and push the starter including its CI definition (on GitHub, include workflow write access). Do not give the scheduled collector these capabilities. Preview, then use `creator.py ... --create --team` only when authorized to create, push and register. If the source credential cannot see the project, collection stops; it does not silently drop it.
