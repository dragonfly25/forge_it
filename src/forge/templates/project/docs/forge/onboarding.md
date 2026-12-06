# Onboarding: from install to your first merged task

This guide takes you from a fresh machine to a merged pull request. It works with any AI agent that can run shell commands and read files.

## How you talk to Forge

Forge has twelve commands for your agent. You can invoke each one in three ways:

| Where | How | Example |
|---|---|---|
| Claude Code | slash command, with the `forge-` prefix | `/forge-next` |
| Codex | skill, with the `forge-` prefix | `$forge-next` |
| Any agent | plain words; the agent reads `AGENTS.md` | "take the next task" |

The prefix avoids clashes with built-in commands such as `/status` and `/review`. Whatever you use, the agent reads the same instructions in `.forge/prompts/`.

The agent coordinates through the `forge` CLI. The CLI never calls an AI model. It does the exact work: claims, sync, pull requests, status.

## 1. Install

You need:
- git 2.38 or newer;
- the GitHub CLI `gh`, logged in with repository access (`gh auth login`);
- macOS, Linux or Windows (native, or WSL). On native Windows you also need Git for Windows.

The simplest way is the install script. It checks git and `gh`, installs `uv` if it is missing, then installs Forge. Set `FORGE_VERSION` to the version this project uses. Without it, the script installs the newest release tag.

On macOS and Linux:

```bash
curl -fsSL https://raw.githubusercontent.com/dragonfly25/forge_it/main/install.sh | FORGE_VERSION={{forge_install_ref}} bash
```

On Windows, in PowerShell:

```powershell
$env:FORGE_VERSION = "{{forge_install_ref}}"; irm https://raw.githubusercontent.com/dragonfly25/forge_it/main/install.ps1 | iex
```

On Windows, the project's checks run in `cmd.exe`, so they must work there too. If a check needs `bash`, ask the lead to move it into a script that runs on every platform.

If you already have `uv`, install the CLI directly, pinned to the same version:

```bash
uv tool install --python 3.12 "git+https://github.com/dragonfly25/forge_it@{{forge_install_ref}}"
```

With pipx instead:

```bash
pipx install "git+https://github.com/dragonfly25/forge_it@{{forge_install_ref}}"
```

Check it works: `forge --version`.

If the Forge repository is private, the lead also adds a repository secret for CI: create a fine-grained personal access token with read-only access to the contents of `dragonfly25/forge_it`, and add it to this project as the Actions secret `FORGE_INSTALL_TOKEN`. The Forge workflows install from the public URL when the secret is not set.

## 2. Clone and set up your machine

```bash
git clone https://github.com/{{repo}}.git
cd <repo>
forge setup
```

`forge setup` does these things:
1. Checks git, `gh`, Python and the Forge version the project needs.
2. Finds the AI tools you have (Claude Code, Codex, a local model runtime).
3. Proposes which model each tool uses for each tier (`strong`, `standard`, `light`). Accept the defaults or edit them. The result is your personal profile, stored outside the repository. It holds labels only, never credentials.
4. Turns on git rerere, which remembers conflict resolutions.
5. Writes the machine-level agent files (the subagents), which git ignores.
6. Runs the project's setup commands.

Run `forge setup --check` any time to see what is wrong. Change a model later with `forge profile set <agent>.<tier>=<model>`. Inside an agent session you can also ask for `/forge-setup`.

## 3. See where the project stands

Open your agent in the repository and run `/forge-status` (Claude), `$forge-status` (Codex) or ask "what is the status?". You see your current task, what the team is doing, the queue and the milestone.

## 4. Take a task

Run `/forge-next`. Forge picks the best available task for you and claims it. The claim is exclusive: nobody else can take the task, or work in its zones, while you hold it.

The agent shows the task, its zones and an implementation outline. Read it. Reply "go" when you agree, or tell it what to change. It does not write code before you confirm. If every open task waits for a pull request in review, it offers to build on that work (`/forge-next --stack`): see the FAQ.

The task lives in its own worktree, in the folder `<repo>-worktrees/task-<n>`. Work there.

## 5. Build it

Run `/forge-dev`. The agent implements the task inside its zones, writes tests for each `done_when` item, makes small commits and runs the project checks. If it finds work the task does not cover, it files a proposal instead of doing it. The lead decides what happens to proposals.

On a long session, the agent sends heartbeats so your claim does not look stale.

### Who writes the code: delegation modes

Forge can have your main agent write the code itself, or act as lead and delegate the code to a subagent, `forge-implementer`. The lead plans, briefs, checks the diff and runs the tests. The subagent runs on the `standard` tier, so the bulk of the code costs less per token. Delegation uses more tokens in total. There are three modes:

| Mode | What happens |
|---|---|
| `off` | Your main agent writes the code. Fewest tokens. |
| `auto` | Delegate only when the task is big: size `M`, or two or more zones. This is the default. |
| `on` | Always delegate the code. |

Delegation needs Claude Code or Codex, and the machine-level subagent files. Other agents work as `off`.

The mode comes from, most specific first:
1. The command: `/forge-dev --solo` means `off` and `/forge-dev --delegate` means `on`, for this task (saved locally until release or handoff). A new flag replaces the saved choice.
2. Your profile: `forge profile set delegation=off`. `forge setup` asks for it too.
3. The project: the `delegation` section of `.forge/config.yml`. The lead sets the default and which modes members may choose.

`forge task show` prints the decision for your task, with the reason. `forge status` shows it. The pull request records it.

If you run out of tokens or time, run `/forge-handoff`. Anyone can then continue from your note. See the FAQ.

## 6. Stay in sync

Run `/forge-sync` at least once a day, and whenever status reports drift. It rebases your branch on the default branch. Most of the time nothing conflicts. When something does, the agent resolves it so that both changes survive, or escalates when the problem is not yours.

## 7. Ship

Run `/forge-ship`. Forge syncs, runs the checks, and opens a pull request for you. It lists any file outside your zones, lists conflict resolutions, and requests a reviewer, preferring someone whose AI provider differs from yours.

## 8. Review and merge

A teammate runs `/forge-review <pr-number>`. Their agent checks the pull request against the acceptance criteria, `done_when`, zones, contracts and tests, then submits a review. When the pull request is approved and CI is green, merge it with the project's merge method (squash by default). The merge closes the task's issue. The next refresh unblocks the tasks that depended on it.

Then run `/forge-next` again.

## For a lead who joins a project that already uses Forge

A project can have more than one lead, for example a second lead or the lead of a later milestone. If the project already has `.forge/config.yml`, it is already set up: do not run `forge init` or `/forge-configure` to set it up again. `/forge-configure --update` stays available for later changes.

1. Install Forge (section 1) and log in with `gh auth login`.
2. Clone the repository and run `forge setup` (section 2).
3. Check that `.forge/team.yml` lists your GitHub login with `roles: [dev, lead]`. If it does not, add yourself in a pull request.
4. Run `/forge-status` to see where the project stands, then continue from the step the work has reached in the planning order below (step 4 of the next section): specs and roadmap, then architecture, then the plan of each milestone. The milestones you lead have your login as `lead` in `plans/roadmap.yml`.

Forge does not lock planning to one lead. Every lead can configure, plan and release. Agree with the other leads who leads which milestone.

## For the first lead: adopt Forge in a new project

One lead does this once, when the project starts using Forge. The lead runs `forge init`, then:
1. Runs `/forge-configure` (Codex: `$forge-configure`). The agent reads the codebase and proposes the three project files. After the lead agrees, it writes them, runs `forge config validate`, goes through the warnings with the lead and opens a PR.
   - `.forge/config.yml`: repository, checks, setup commands, model constraints.
   - `.forge/team.yml`: one entry per person.
   - `.forge/zones.yml`: the areas of the codebase, with contract zones for shared interfaces.

   The lead can also edit these files by hand. Run `forge config validate` afterwards. It checks the three files together and warns about placeholders, files that match no zone and zones that match no file.
2. Merges the PR (or commits and pushes the files, with `AGENTS.md` and the generated adapter files).
3. Runs `forge setup` on their own machine.
4. Plans the work in this order. Each step arrives as a pull request:
   1. `/forge-plan roadmap <spec-file>` writes the roadmap and one spec per feature.
   2. `/forge-architect M1` writes the milestone's architecture, `docs/architecture/M1.md`: its components, the interfaces between them, the data model and the decisions. It also updates `docs/architecture/overview.md`, the map of the whole system, and runs `forge arch validate M1`. The pull request is titled `arch: M1`.
   3. Merge the `arch: M1` pull request.
   4. `/forge-plan M1` turns the architecture into tasks. It never invents a component or an interface. When a plan merges, a workflow creates the task issues.

   A large milestone is planned by several agents. The lead's agent writes the plan's skeleton (ids, dependencies, zones, components) and checks it with `forge plan validate M1 --skeleton`. `forge plan split M1` then cuts the tasks into batches of at most `planning.max_tasks_per_agent` (default 10). One `forge-planner` subagent per batch writes the description, `done_when` and tier in parallel, and `forge plan assemble M1` merges their work into `plans/M1.yml`. `/forge-architect` does the same with `forge arch split M1` and one `forge-arch-writer` per batch of at most `planning.max_components_per_agent` components (default 3). Without subagents, the agent does the batches one at a time.

   Repeat steps 2 to 4 for each milestone. When specs or code change the design, run `/forge-architect M1 --update`, then `/forge-plan M1 --update`. The `planning.architecture` key in `.forge/config.yml` decides whether the architecture is `required` (the default for new projects) or `optional`. See the FAQ.

Run `/forge-configure --update` later, for example after a refactor that moves directories. It changes only what drifted. See `roles.md` for what the lead does through the project.

## Command reference

| Command | What it does |
|---|---|
| `/forge-setup` | Check the machine, create the profile |
| `/forge-configure` | Lead only. Fill and validate the config, team and zones |
| `/forge-plan` | Lead only. Roadmap and milestone plans |
| `/forge-architect` | Lead only. Write or update a milestone's architecture |
| `/forge-next` | Claim the next task and load its context |
| `/forge-dev` | Implement the current task |
| `/forge-sync` | Rebase on the default branch and resolve conflicts |
| `/forge-ship` | Open or update the pull request |
| `/forge-review` | Review a pull request |
| `/forge-status` | Where everyone stands |
| `/forge-handoff` | Pass the task to someone else |
| `/forge-release` | Lead only. Release a finished milestone |

`docs/forge/commands.md` has the full generated CLI reference. `forge init` writes it. After you edit a prompt in `.forge/prompts/`, run `forge docs` and commit the result, together with `forge adapters generate` for the adapter files. Generate the reference with the Forge version that `.github/workflows/forge-ci.yml` installs (`{{forge_install_ref}}`). CI runs `forge docs --check` with that version, so a file generated by another version can fail the check.
