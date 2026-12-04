---
name: status
description: Show where you, the team and the milestone stand, and suggest the next action
args: "[--me] [--milestone <id>]"
roles: [dev, lead]
---
## Goal
Give the user a short, accurate picture: what they are working on, what the team is doing, what is queued or blocked, how the milestone is going, and what needs attention. For a lead, start with the chores the Lead section lists.

## Steps
1. Get the report:
   `forge status --json`
   Add `--me` when the user only cares about their own work (it keeps the Me and Queue sections). Add `--milestone <id>` to look at one milestone.
2. Read the sections: Me, Team, Queue, Blocked, Milestone, Health, and Lead.
3. Read `data.lead`. The key is always present. It is `null` unless the user is a lead, and always `null` with `--me`. When it is set, present its `items` first, in the order given: that order is the order to handle them. For each item give its `summary`, its milestone's lead (`owner`) when it is not the user, and its `command`. A `null` command means a decision, a review or an edit: say which one (an escalation to settle, an `arch:` or `plan:` PR to review and merge, specs to finish, a proposal with no milestone to place in a plan or close). Tell the lead to handle the items top to bottom. Do not reorder, merge or drop items.
4. Write a concise summary of the other sections in plain words. Lead with what needs action. Then list the rest in a few lines.
5. Suggest next actions, based on what you see:
   - drift or a pending sync on my task: `/forge-sync`;
   - my claim is stale: `forge reclaim <n>` (ask first);
   - my PR has failing CI: look at the failure, then `/forge-dev`;
   - a PR is waiting for review and I am a reviewer candidate: `/forge-review <pr>`;
   - handoffs are waiting, or the queue has ready tasks: `/forge-next`;
   - proposals are waiting: for a lead, they are an item of the Lead section; for anyone else, just say that proposals are waiting for the lead;
   - `blocked:conflict` tasks: say who must act;
   - health warnings (CLI version, profile constraints, newer presets): `/forge-setup`.
6. Optional, only when the lead asks why an architecture is flagged as possibly outdated:
   `forge arch drift status <milestone> --json`
   It lists, in `data.milestones`, the components of `docs/architecture/<milestone>.md` that had commits on the default branch since the file last changed, with the commit count and the changed files. Explain it as "these components moved, so re-check the design", not as "the design is wrong". The decision belongs to `/forge-architect <milestone> --update`, with the lead.

## Exit codes
- `forge status`:
  - `0`: the report was produced, with or without warnings. Include the warnings that matter.
  - `5`: a precondition failed (no `.forge/config.yml`, `gh` not logged in, shallow clone, or `--agent` names an agent the profile does not have). Read `messages` and tell the user the fix. `/forge-setup` helps with logins and profiles.
  - `1`: another error, such as a failed fetch. Report `messages`.
  - `2`, `3` and `4` are not expected. Report the output.
- `forge arch drift status`:
  - `0`: computed, stale or not. A warning that the fetch failed means it used the local copy of the default branch, which may be out of date: say so.
  - `1`: `.forge/zones.yml` is missing or invalid, or the milestone has no architecture file. Report `messages`.
  - `5`: no `.forge/config.yml`, or no default-branch ref. Report `messages` and the hint.
  - `2`, `3` and `4` are not expected. Report the output.

## Guardrails
- Read-only. Do not run any command that changes state to "fix" what you see, including the commands of the Lead section. Suggest them and wait.
- Report what the CLI says. Do not guess task states from labels, and do not judge whether an architecture is outdated yourself.
- Keep it short. Do not paste the whole JSON.

## Subagents
None. Do this work yourself.

## Final report
Tell the user, in this order:
- for a lead: what the Lead section lists, in its order, each item with its command (or the decision it needs);
- what else needs action now;
- my current task, with last activity and CI state;
- the team: who works on what, stale claims, PRs in review, handoffs waiting;
- the queue: how many tasks are ready, and the next three you would claim;
- the milestone: done and total, and uncovered acceptance criteria;
- the suggested next action, as one command.
