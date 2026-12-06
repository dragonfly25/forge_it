# FAQ

## Why `/forge-next` and not `/next`?

Claude Code has built-in commands such as `/status` and `/review`. The `forge-` prefix keeps Forge's commands from clashing with them, and keeps your own command names free. In Codex the same commands are skills: `$forge-next`.

Every agent can also work from plain words. `AGENTS.md` maps phrases like "take the next task" or "sync my branch" to the same instructions in `.forge/prompts/`. If you type `/next` as plain text in an agent without that command, the agent still finds the right prompt.

## My task is blocked by a conflict. What now?

Forge labels a task `blocked:conflict` when a sync finds a conflict it cannot safely resolve: a file outside your zones, or a contract you do not own. Forge aborts the rebase, so your branch is as it was. It comments on your issue and on the upstream issues, and mentions the people involved.

What to do:
1. Read the comment on your issue. It lists the files and the upstream pull requests.
2. Talk to the author of the upstream change, or the lead.
3. When the way forward is agreed, run `/forge-sync` again. A sync that pushes clears the label.

You can also escalate by hand: `forge escalate --reason "<what and why>"`.

## Everything is blocked by one PR in review. What can we do?

A task is `blocked` while any task it depends on is not closed. If an early task (often the repository scaffolding) waits for a reviewer, every task behind it waits too, and `/forge-next` finds nothing to claim.

The code of that early task already exists on its branch, `task/<n>`. You can build on it. When `/forge-next` finds nothing to claim but sees tasks that could be stacked, it tells you which dependencies are in review. Say yes, or ask for it up front:

```bash
forge next --stack
```

This claims a **stacked** task:
- Forge starts your branch from the branch of the dependency in review, not from the default branch.
- Your pull request is a draft that targets the dependency's branch. It has no reviewers yet, and its body says it is stacked.
- A task that is ready is always preferred. Stacked tasks come last.
- It works when every dependency still open is in review and their branches line up on one line of history. If they sit on separate branches, the task cannot be stacked: wait for a merge.

After the dependency merges, `/forge-next` shows a notice for each of your stacked PRs. Run `/forge-sync` and then `/forge-ship` in that worktree. Forge moves your own commits onto the default branch, retargets the PR, marks it ready and requests reviewers. If the dependency's review asks for changes, run `/forge-sync` too: your branch follows the dependency's branch until it merges.

Stacking is a choice, not the default, because a review of the dependency can change the code you built on. Stacked chains can grow deep. Each layer is reviewed only after the layer below it has merged.

For the lead: `forge plan validate` warns `bottleneck` when one task gates at least half of the other tasks of a milestone (milestones of 6 tasks or more). Keep that task small, review it first, split it if you can, or merge it yourself before you open the milestone to the team.

## How do I run several tasks without confirming each step?

Use auto mode:

```text
/forge-next auto
/forge-next auto 3
```

The agent claims a task, implements it, reviews its own diff against the review checklist, fixes the blocking findings and ships it. Then it takes the next one. It does this for 5 tasks by default, and for at most 10. It uses `forge next --stack`, so it keeps working while a dependency is in review. It does not ask you between tasks.

It stops when the count is reached, when nothing is left to claim, when a conflict needs a person (escalation), on a failure, or when checks still fail after two fix attempts. A task it could not finish stays claimed, and you can continue it with `/forge-dev`. At the end it gives you a table: each task, its PR, whether it is stacked, and why the loop ended.

Merging stays with people. Auto mode never merges, approves, reclaims a task or forces a conflict resolution. You still review every PR it opens.

It is meant to run unattended. For that, run your coding tool in a permission mode that does not ask before every command. You choose the mode, and Forge does not change it. Pick one you trust for this repository. Read your tool's documentation for the available modes.

## I ran out of tokens in the middle of a task.

Run `/forge-handoff` before the session ends, if you can. The agent writes a note (done, remaining, decisions, gotchas, next step, how to verify). Forge commits your work in progress, pushes it, posts the note on the issue and frees the task.

Anyone can continue with `/forge-next`. Tasks in handoff come first, and the note is printed with the task context. It can be another account, another provider or another person.

If you cannot run the command at all, the lease runs out after 24 hours (the default `lease_hours`). The task then shows as stale, and anyone can take it over (see the next question). Work you committed but never pushed stays on your machine.

## A task looks stale. How do I take it over?

A claim is stale when it has had no activity for `lease_hours` (24 by default). `/forge-status` and the radar workflow flag stale tasks.

Take it over with `forge reclaim <issue-number>`, or `forge next --reclaim`. A fresh claim of someone else cannot be taken: the command says when it becomes stale. Taking over posts a comment that names the previous owner, and you continue from the branch they left.

To avoid going stale yourself, let your agent run `forge heartbeat` on long sessions, or run `/forge-sync` regularly.

## Forge says my version does not match. What do I do?

The project pins the CLI version in `.forge/config.yml` (`forge_version`). If yours is outside the range, `forge next`, `forge ship` and similar commands stop with exit code 5. `forge status` and `forge setup --check` only warn, so you can still diagnose.

Install the version the project uses:

```bash
uv tool install --force "git+https://github.com/dragonfly25/forge_it@{{forge_install_ref}}"
```

If the lead bumped `forge_version` in a pull request, the new range is in that file. Install a version in it. If the range is too old for your needs, ask the lead to update it.

## The Forge workflows fail at "Install Forge". What do I do?

If the Forge repository is private, the workflows cannot install it with the default token. Create a fine-grained personal access token with read-only access to the contents of `dragonfly25/forge_it`, and add it to this project as the repository secret `FORGE_INSTALL_TOKEN` (Settings > Secrets and variables > Actions). The workflows use it when it is set and the public URL otherwise; they never print it.

## How do I add a zone?

Zones are owned by the lead. The lead can run `/forge-configure --update`: the agent reads the codebase, proposes the zone changes and opens the pull request. Or edit by hand. Open a pull request that edits `.forge/zones.yml`:

1. Add the zone under `zones:` with its `paths` (globs relative to the repository root). Names use lowercase letters, digits, `-` and `_`, with `/` between parts.
2. Mark it `contract: true` if it holds interfaces others depend on (API schemas, database schema, shared types).
3. If two zones must never run in parallel although their paths differ, list them under `conflicts:`.
4. Run `forge config validate`. It reports zones that match no file (often a typo in a glob) and files that match no zone.
5. Merge it. New tasks can use the zone from then on.

`/forge-ship` warns about files that match no zone. `unzoned: error` in the same file turns that warning into a failure.

## Is the milestone architecture required?

It depends on `planning.architecture` in `.forge/config.yml`:

- `required`: `forge plan validate` (and so `forge plan apply` and the `forge-plan-apply` workflow) fails with `architecture_missing` until `docs/architecture/<milestone>.md` exists, and with `architecture_draft` until it has `status: ready`. Every task then needs a `component`, and every contract task an `implements`. `forge init` writes `required` for new projects.
- `optional`: a milestone may be planned without `docs/architecture/<milestone>.md`. `forge plan validate` prints an info message. If the file exists, it is checked exactly as with `required`.

A project created before this setting has no `planning` block. A missing block, or a missing `architecture` key, means `optional`, so existing plans and the workflow keep working with no edit. To switch, the lead adds `planning: {architecture: required}` through a pull request. The next plan change then needs `/forge-architect <milestone>` first. `forge arch validate <milestone>` always checks the file, whatever the mode.

## How does Forge plan a large milestone?

`/forge-plan <milestone>` works in four phases:
1. **Exploration**: `forge-explorer` subagents read the specs and the code in parallel.
2. **Skeleton**: the lead's agent writes the tasks with ids, dependencies, zones and components, and checks them with `forge plan validate <milestone> --skeleton`.
3. **Detail**: `forge plan split <milestone>` makes balanced batches of at most `planning.max_tasks_per_agent` tasks (default 10; 12 tasks give 6 + 6). One `forge-planner` per batch writes `description`, `done_when` and `tier` into its own file under `.forge/local/plan/<milestone>/`. `forge plan assemble <milestone>` merges them into `plans/<milestone>.yml`. With 10 tasks or fewer, one session does it all.
4. **Review**: `forge-reviewer` subagents check each batch in parallel, then `forge plan validate <milestone>` checks the whole plan.

`/forge-architect <milestone>` follows the same pattern with `forge arch split <milestone>`, `forge-arch-writer` and `planning.max_components_per_agent` (default 3). There the main agent merges the fragments by hand. If your tool has no subagents, the agent does the batches one at a time and says so. `--update` always runs in one session.

`forge plan assemble` rewrites `plans/<milestone>.yml` in a fixed format and drops YAML comments. Put reasons in the PR body.

## `/forge-status` says an architecture "may be outdated". Is it wrong?

Not necessarily. The Lead section shows this for the next milestone when code under the components of `docs/architecture/<milestone>.md` changed on the default branch since the last change to the file was merged. Changes in contract zones and merge commits do not count. This is called architecture drift. It is not the drift on your task's zones that `/forge-sync` handles. It is normal for the milestone being built, and matters for milestones not planned yet.

It means "these components moved, re-check", not "wrong". To see which components and files moved, run `forge arch drift status <milestone>`. Then run `/forge-architect <milestone> --update`: the agent starts from that list, finds what changed, proposes the smallest set of changes and waits for your go. Merging its `arch:` PR resets the signal. If the agent finds nothing to change, there is no PR and the line stays: go on to `/forge-plan <milestone>`. The line disappears as soon as the `plan:` PR is open. Until the milestone is planned, it can appear again after later merges.

## Where is my profile, and does it hold secrets?

Your profile is in `~/.config/forge/profile.yml` (or `$XDG_CONFIG_HOME/forge/profile.yml`). On Windows it is `%APPDATA%\forge\profile.yml`. It maps tiers to models for each of your agents. It holds labels only. Forge never stores credentials. Your tools keep their own logins.

Show it with `forge profile show`. Change a value with `forge profile set <agent>.<tier>=<model>`.

## How do I spend fewer tokens?

Turn delegation off. Your main agent then writes the code itself, with no briefs and no summaries passing between agents:

```bash
forge profile set delegation=off
```

For one task, use `/forge-dev --solo` (saved locally until release or handoff). The lead can set the same for the whole project with `delegation: {default: off}` in `.forge/config.yml`. If the project does not allow `off`, ask the lead to add it to `delegation.allowed`.

Other ways to cut tokens: keep tasks small, let the agent use `forge-explorer` for reading, and hand off with `/forge-handoff` instead of restarting a long session.

## When is delegation worth it?

Delegation pays off when:
- the task is big (size `M`) or touches several zones, so your main agent would fill its context with code;
- the work splits into parts with separate files, so several implementers can run at the same time;
- your lead model costs much more per token than a `standard` model.

It is not worth it for small, single-zone tasks. The briefs and the re-reading cost more than they save, and some detail is lost in the handoff. The default `auto` mode delegates only for size `M` or two or more zones. Use `/forge-dev --delegate` or `--solo` to override it for this task (saved locally until release or handoff).

Forge records the decision in the pull request. It cannot see what the agent did, so treat the line as the plan. Compare modes on real pull requests to learn what works for your team.

## A review asks me to change something after I shipped.

Make the changes in your worktree, then run `/forge-ship` again. It updates the same pull request, keeps the boxes reviewers ticked and does not add reviewers beyond what is needed.
