# A day as a lead

This guide shows which commands a lead runs day to day, and why, through short scenarios. For the full workflow from an empty repository, read the [guide for the lead](lead.md). For the rules the CLI enforces, read the [protocol](../protocol.md).

## The one habit

Run the status command, and read its **Lead** section from top to bottom.

| Where | Command |
|---|---|
| Claude Code | `/forge-status` |
| Codex | `$forge-status` |
| Terminal | `forge status` |

The Lead section is the last section of the report. It lists what is waiting for you, in the order to handle it, and the command to run for each item. A small example (the wording is illustrative):

```
Lead  ana-r
  2 task(s) blocked by a conflict: #12 M1-T03, #15 M1-T07
  2 proposal(s) waiting: #40, #41
    -> /forge-plan M1 --update
  M2 specs are not ready: specs/m2/payments.md (2 open questions)
  M1 is 75% done (15/20): time to plan M2
    -> /forge-plan M2
```

Only leads see this section. You are a lead when `.forge/team.yml` gives you the role `lead`, or when `plans/roadmap.yml` names you as the `lead` of a milestone. Developers see the other sections only.

Items without a `->` line are not a command: they need a decision or an edit from you.

## The running example

Ana (`ana-r`) leads a small team. Ben and Chiara are developers, each working with their own agent.

- **M1, Editor base**, is in progress: 20 tasks, developers run `/forge-next` every day.
- **M2, Payments**, is next in `plans/roadmap.yml`. Its spec `specs/m2/payments.md` exists but is still a draft. Ana wrote `docs/architecture/M2.md` some weeks ago, when she designed M1.

## 1. The morning check

**Situation.** Ana starts her day.

**What she runs.** First `git pull` on the default branch: the Lead section reads the specs and the architecture files from her working tree. Then `/forge-status`.

**What she sees.** The report: Me, Team, Queue, Blocked, Milestone, Health, and Lead at the end. Her agent leads with the Lead items.

**What she does.** She handles the items from the top. Each scenario below is one kind of item.

## 2. A developer is blocked by a conflict

**Situation.** Ben's sync hit a file outside his zones. Forge labeled his task `blocked:conflict` and mentioned the upstream author and the leads.

**What Ana sees.** `1 task(s) blocked by a conflict: #12 M1-T03`, with no command.

**What she does.** She reads the comment on issue #12. It names the files and the upstream PRs. She decides who changes what: Ben adapts his code, or the upstream author changes theirs. She says so on the issue.

**What happens next.** When the way forward is agreed, Ben runs `/forge-sync` again. A sync that pushes clears the label, and the item disappears.

## 3. A developer proposed a task

**Situation.** While building M1-T07, Chiara's agent found work the plan missed. It filed a proposal: an issue labeled `status:proposed`.

**What Ana sees.** `1 proposal(s) waiting: #40` and `-> /forge-plan M1 --update`.

**What she does.** She reads issue #40.

- **Accept**: she runs `/forge-plan M1 --update`. The agent adds a task with `proposal: 40` and opens a `plan: M1` PR. After the merge, the `forge-plan-apply` workflow turns issue #40 into the task.
- **Reject**: she comments on the issue and closes it.

Either way, the item disappears.

## 4. An `arch:` or `plan:` PR is waiting

**Situation.** Ana ran `/forge-architect M2` yesterday. The PR `arch: M2` is open.

**What she sees.** `PR #31 arch: M2 is open: review and merge it`, with no command.

**What she does.** She reads the design on GitHub, asks the team for comments, changes it if needed, and merges it. While the PR is open, the Lead section shows no other architecture item for M2.

`plan:` and `chore(release):` PRs are not listed in the Lead section. Review them the same way: like code. `/forge-review <pr>` is for task PRs.

## 5. M1 passes 70%: prepare M2

**Situation.** 15 of the 20 tasks of M1 are done. M2 has no task issues yet. Forge now tells Ana to prepare M2, so developers have tasks when M1 ends.

Before the threshold, the Lead section says nothing about M2.

The items come in the order of the work: specs, then architecture, then plan. Ana handles them one at a time, and each one disappears when it is done.

### Step 1: finish the specs

**She sees.** `M2 specs are not ready: specs/m2/payments.md (2 open questions)`, with no command.

**She does.** She answers each open question in the spec and marks it `RESOLVED`. Then she sets `status: ready` and merges the change through a PR. `/forge-architect` and `/forge-plan` stop on a draft spec, so this comes first.

### Step 2: the architecture

What she sees depends on the state of `docs/architecture/M2.md`. At most one of these items appears:

| She sees | It means | She runs |
|---|---|---|
| `M2 has no architecture yet` | No `M2.md`, and `planning.architecture: required` | `/forge-architect M2` |
| `docs/architecture/M2.md cannot be read: ...` | The file is broken | `forge arch validate M2`, then fix the errors |
| `M2 architecture is still a draft` | `status: draft` | `/forge-architect M2` |
| `M2 architecture may be outdated: ...` | `ready`, with architecture drift | `/forge-architect M2 --update` |

Each command opens or updates a PR `arch: M2`. Merge it (scenario 4).

### When the architecture may be outdated

Ana wrote `M2.md` weeks ago. Since then the team merged M1 work into the zones of two components that M2 relies on.

**She sees.** `M2 architecture may be outdated: api, store changed in 7 commit(s) since it was written` and `-> /forge-architect M2 --update`.

**To see the details**, she runs `forge arch drift status M2`. It lists each component that moved, the number of commits and the changed files. It counts only commits on the default branch since `M2.md` last changed. Changes in contract zones do not count: plan validation and sync already guard them.

This is a signal to re-check, not a verdict. The components moved. The design may still hold.

**She runs** `/forge-architect M2 --update`. The agent:

1. reads the existing `M2.md` and finds what changed in the specs and the code since it was written;
2. proposes the smallest set of changes and waits for her go;
3. updates the files, validates them and opens the PR `arch: M2`;
4. lists which plan tasks the change affects, if M2 already has a plan.

Merging the PR changes `M2.md` on the default branch, and that resets the baseline. The item disappears.

If the agent finds that nothing needs to change, the item stays until `M2.md` changes on the default branch. Ana can merge a small edit that records the check, for example one line in `## Context`.

### Step 3: the plan

**She sees.** `M1 is 75% done (15/20): time to plan M2` and `-> /forge-plan M2`.

**She runs** `/forge-plan M2` after the `arch: M2` PR is merged. The agent writes `plans/M2.yml`, validates it and opens the PR `plan: M2`. When she merges it, the `forge-plan-apply` workflow creates the GitHub milestone and one issue per task. M2 now has task issues, so the M2 items disappear.

## 6. Every task of M1 is closed

**Situation.** The last M1 task PR was merged. The GitHub milestone M1 is still open.

**What Ana sees.** `M1 has every task closed (20/20): release it` and `-> /forge-release M1`.

**What she does.** She runs `/forge-release M1`. It works in two steps:

1. The agent asks her for the version and opens the PR `chore(release): vX.Y.Z` with the changelog section. She gets it reviewed and merged.
2. She runs `/forge-release M1` again. Forge tags the merged commit, creates the GitHub release and closes the milestone. The item disappears.

## 7. A new lead joins mid-project

**Situation.** Dario joins to lead M3. The project already uses Forge.

**What he does.**

1. Installs Forge, runs `gh auth login`, clones the repository and runs `forge setup`.
2. Checks that `.forge/team.yml` lists him with `roles: [dev, lead]`, or that `plans/roadmap.yml` names him as the `lead` of M3. If neither does, he adds himself in a PR. Without one of them, the Lead section does not appear.
3. Runs `/forge-status`. The Lead section shows every waiting item, for all milestones. Each item carries the milestone's lead (`owner` in the JSON), so he can tell his items from Ana's.

He skips `forge init` and `/forge-configure`. See [Joining as a lead](lead.md#joining-as-a-lead).

## 8. Nothing is listed

**Situation.** The Lead section says nothing is waiting.

**What it means.** No escalation, no proposal, no open `arch:` PR, no milestone to release, and the current milestone is below the threshold.

**What to do.** Nothing, or a quick look at the other sections:

- **Team**: stale claims (anyone can take them over with `forge reclaim <n>`), PRs in review, handoffs waiting;
- **Blocked**: tasks waiting on dependencies;
- **Health**: a CLI outside `forge_version`, profile problems, unknown labels, issues without metadata.

Then let the team work.

## How Forge decides what to show

> - **The threshold.** Forge suggests preparing the next milestone when a milestone has `done / total >= planning.next_milestone_threshold`. The default is `0.7` (70%). Dropped and proposed tasks do not count. The next milestone is the next one in the list of `plans/roadmap.yml`, and only if it has no task issues yet.
> - **Who is a lead.** A member with the role `lead` in `.forge/team.yml`, or the `lead` of a milestone in `plans/roadmap.yml`.
> - **Nothing happens without you.** Forge never merges, plans, designs or releases on your behalf. Each command opens a PR or asks for your go.
> - **Read-only.** The Lead section and `forge arch drift status` change nothing. They add no GitHub API call to `forge status`. The section is omitted with `--me` and ignores `--milestone`.

To change the threshold, edit `.forge/config.yml` through a PR:

```yaml
planning:
  next_milestone_threshold: 0.8   # above 0, at most 1. Default 0.7.
```

The key needs Forge 0.3.0 or newer. Raise `forge_version` (for example `">=0.3,<0.4"`) in the same PR.

## Cheat sheet

| I want to… | Run… | What it does |
|---|---|---|
| See what is waiting for me | `/forge-status` | The report, with the Lead section last |
| Set up or adjust the project config | `/forge-configure` (`--update` after a refactor) | Proposes `config.yml`, `team.yml`, `zones.yml`; opens a PR |
| Turn a project description into milestones | `/forge-plan roadmap <spec-file>` | Writes `plans/roadmap.yml` and the specs; PR `plan: roadmap` |
| Design a milestone | `/forge-architect <M>` | Writes `docs/architecture/<M>.md` and `overview.md`; PR `arch: <M>` |
| Re-check a design after the code moved | `/forge-architect <M> --update` | Changes only what moved; PR `arch: <M>` |
| Plan a milestone's tasks | `/forge-plan <M>` | Writes `plans/<M>.yml`; PR `plan: <M>` |
| Change a plan, or accept a proposal | `/forge-plan <M> --update` | Smallest change to the plan; PR `plan: <M>` |
| Review a task PR | `/forge-review <pr>` | Checks ACs, zones, contracts and tests; submits the review |
| Release a finished milestone | `/forge-release <M>` | Release PR, then tag, GitHub release and closed milestone |
| See which architectures may be outdated | `forge arch drift status` | Components with commits since each `<M>.md` last changed |
| Check an architecture file | `forge arch validate <M>` | Offline check of `<M>.md` and `overview.md` |
| Check a plan file | `forge plan validate <M>` | Offline check of `plans/<M>.yml` |

In Codex, write `$forge-<name>` instead of `/forge-<name>`.

## Related

- [Guide for the lead](lead.md): the full workflow, formats and checks.
- [Protocol, section 10](../protocol.md#10-status-and-radar): the status report.
- [ADR 0024](../decisions/0024-lead-view-and-architecture-drift.md): the Lead section and architecture drift.
