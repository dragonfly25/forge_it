# 0024 — Lead view in `forge status` and architecture drift

- Status: accepted
- Date: 2026-12-04

## Context

ADR 0019 has the lead design a milestone's architecture (`docs/architecture/<M>.md`) before its plan. Two problems remained after 0.2.0:

1. **The architecture of a later milestone goes out of date unnoticed.** While M1 is built, the code under the components that `M2.md` relies on keeps changing. Nobody notices unless the lead runs `/forge-architect M2 --update` by hand at the right moment.
2. **The lead has no single list of chores.** Escalations sit in the Blocked section, proposals in Health, a finished milestone is visible only as `done == total`, and spec §9.2 says to plan milestone N+1 "when milestone N is about 70% done", with nothing that measures it. The lead has to piece this together.

The guiding principle of this work: make the lead's life simpler, not more complicated. The CLI stays deterministic (spec §2) and adds no stored state.

"Drift" already has a meaning in Forge (ADR 0010): upstream commits that touch a task's zones, shown in the Me section and by the radar. The new signal is a different computation, so it is always called **architecture drift**.

## Decision

### 1. Config key `planning.next_milestone_threshold`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `planning.next_milestone_threshold` | number, above 0 and at most 1 (an integer `1` is accepted) | `0.7` | The share of a milestone's tasks that must be done before Forge tells the lead to prepare the next milestone. |

A missing key, or a missing `planning` block, gives `0.7`. The key lives under `planning`, not in a new top-level `architecture` block, because the Lead section uses it with or without architecture files. `forge init` writes it with `0.7`.

### 2. `forge arch drift status [MILESTONE] [--json]`

For each milestone that has `docs/architecture/M<n>.md` (or only the one given), the command lists the components of that file that had commits on the default branch since the file was last changed.

- **Components considered**: those declared in `<M>.md`, plus the producers and consumers of its interfaces, resolved through `overview.md`. Unknown ids are skipped (`forge arch validate` reports them).
- **A changed path counts** for a component when it matches one of the component's zones and matches no contract zone. Interfaces in contract zones are already protected by plan validation and by sync escalation (ADR 0011).
- **Commits**: merge commits are excluded. With squash merges, one commit is one PR.
- **Baseline**: the commit through which the last change to `<M>.md` entered the default branch, found on its first-parent history. With squash merges it is the squash commit. With merge commits it is the merge commit of the `arch:` PR, not the edit on the PR branch. So merging the `arch:` PR resets the baseline in both workflows. A file not yet committed on the default branch gets a `problem` and is not stale.
- **No GitHub.** It fetches the default branch. When the fetch fails (offline), it warns and uses the local `origin/<default>`. A shallow clone gives a warning.
- **Read-only.** There is no stored state, no issue, no label and no workflow.

`data`:

```json
{
  "ref": "origin/main",
  "sha": "<sha>",
  "milestones": [
    {
      "milestone": "M2",
      "file": "docs/architecture/M2.md",
      "status": "ready",
      "baseline": {"sha": "<sha>", "date": "<iso>"},
      "stale": true,
      "commits": 7,
      "components": [{"id": "api", "zones": ["app/api"], "commits": 5, "files": ["..."], "files_total": 12}],
      "problem": null
    }
  ],
  "stale": ["M2"]
}
```

`baseline` is `null` when there is no baseline. `files` lists at most 10 paths; `files_total` is the full count.

Exit codes:

| Code | When |
|---|---|
| `0` | Computed, stale or not. Also when there are no architecture files (an info message says so). |
| `1` | Other errors: `zones.yml` missing or invalid, an invalid milestone argument, or an explicit milestone with no file. |
| `5` | A precondition failed: no `.forge/config.yml`, or no default-branch ref. |

A CLI outside `forge_version` is a warning.

**Text view.** With one milestone given and stale, the output ends with a hint: `-> /forge-architect <M> --update` when `<M>.md` is `ready`, `-> /forge-architect <M>` when it is `draft`. With no milestone given there is no per-milestone hint. A footer says that commits are expected under a milestone that is being built, and that a milestone not planned yet should be re-checked with `/forge-architect <M> --update`. Architecture drift is normal for the milestone under development. It matters for milestones not planned yet.

The signal says "these components moved". It is not a verdict. `/forge-architect <M> --update` (an agent, with the lead in the loop) decides whether the design actually needs to change.

### 3. Lead section in `forge status`

- **Who sees it.** The caller is a lead when they are a member with role `lead` in `.forge/team.yml`, or the `lead` of at least one milestone in `plans/roadmap.yml`. Non-leads get `"lead": null` and no section.
- **Scope.** Omitted with `--me`: `data.lead` is then `null`, and `team.yml` and `roadmap.yml` are not read. Not filtered by `--milestone`. It is the last section.
- **Cost.** Read-only. It adds no GitHub API call.
- **Specs and architecture files** are read from the lead's working tree.
- **`health.proposals` and `blocked.by_conflict` stay where they are.** The `plan`, `status` and `release` prompts read them. The Lead section repeats them as chores. Each `health.proposals[]` entry gains a `milestone` key (additive): the GitHub milestone of the proposal issue, or `null`.

JSON: `"lead": {"login", "threshold", "items": [{"kind", "milestone", "owner", "summary", "command", "details"}]}`. `owner` is the roadmap lead of the item's milestone, or `null`. `command` is what to run, or `null` when the action is a decision, a review or an edit.

Items, in output order. That order is also the order to handle them:

| `kind` | When | `command` |
|---|---|---|
| `escalations` | open tasks labeled `blocked:conflict` (one item) | `null` (decide who resolves each) |
| `architecture_pr` | an open PR titled `arch: M<n>` | `null` (review and merge the PR) |
| `plan_pr` | an open PR titled `plan: M<n>` or `plan: roadmap`; `milestone` is `null` for `plan: roadmap` | `null` (review and merge the PR) |
| `proposals` | open issues labeled `status:proposed`, one item per milestone | `/forge-plan <M> --update`; `null` for proposals with no milestone |
| `release` | see "Release" below | `/forge-release <M>` |
| `spec_not_ready` | milestone N to prepare: a roadmap spec is missing, not `ready`, or has unresolved open questions | `null` (edit the specs) |
| `architecture_missing` | N: no `<N>.md` and `planning.architecture: required` | `/forge-architect <N>` |
| `architecture_invalid` | N: `<N>.md` cannot be read | `forge arch validate <N>` |
| `architecture_draft` | N: `<N>.md` has `status: draft` | `/forge-architect <N>` |
| `architecture_drift` | N: `<N>.md` is `ready` and has architecture drift | `/forge-architect <N> --update` |
| `plan_next` | N is not planned yet | `/forge-plan <N>` |

Proposals come before release because a proposal usually targets the milestone about to be released. A PR summary reads ``PR #33 `plan: M2` is open: review and merge it`` (`is open (draft)` for a draft). Proposals without a milestone read `1 proposal(s) waiting with no milestone: #42`: the lead accepts one by adding a task with `proposal: <issue>` to a plan, or closes the issue.

**Release.** The `release` item appears only when every counted task of the milestone is done, its GitHub milestone is open, and the milestone has no open task issue at all. An open proposed task, or a task issue with a broken block, hides the item, because `forge release` would refuse.

**Which milestone is prepared.** The last six items form one chain for one milestone N, at most one chain per report. Roadmap list order decides:

- A milestone is *planned* when it has at least one task issue that is neither dropped nor proposed.
- N is the first roadmap milestone that is not planned.
- The chain is shown when N is the first roadmap entry (a fresh project), or when the previous roadmap entry has `done / total >= threshold`. Progress counts tasks as the Milestone section does: dropped and proposed tasks are excluded. Before the threshold nothing about N is shown.
- If a later roadmap milestone is already planned, N was skipped on purpose and nothing is shown.
- The chain follows the order of the work: specs, then at most one architecture item, then the plan.
- While a `plan: N` PR is open, nothing of N's chain is shown. While an `arch: N` PR is open, only N's architecture item is hidden.

For the first milestone, `plan_next` reads `M1 is the first milestone: time to plan it`. For the others it reads `M1 is 75% done (15/20): time to plan M2`.

**Text view.** The header is `Lead  <login> · N to do`. Items are numbered. A command is printed on the next line as `-> <command>`. ` (lead: <owner>)` follows the summary when the item's milestone has a roadmap lead who is not the caller. With no items the section prints `✓ nothing is waiting for you`.

### 4. Prompts and docs

- `/forge-status` presents the Lead section first, in order, each item with its command, and never runs the commands itself. It may call `forge arch drift status --json` when the lead asks why an architecture is flagged.
- `/forge-architect <M> --update` runs `forge arch drift status <M> --json` first and uses the listed components and files as the starting list of code to re-read. It is a hint, not the full answer: specs may have changed too.
- A new guide, `docs/guides/lead-day.md`, walks the lead through the day with simple use cases. The project template `docs/forge/roles.md` gains a short "Your day as a lead" block.

### Not built: an automatic architecture-drift workflow

The original request also asked for a GitHub Actions workflow `forge-arch-drift`. It would have run Claude Code headless on every merged task PR, recorded drifts in one issue per milestone (label `forge:arch-drift`, a command `forge arch drift record`), and at the threshold run `/forge-architect <N> --update` headless to open draft `arch: <N>` PRs. It was postponed, with the user's agreement:

- Spec §1 lists "No autonomous orchestrator running headless agents" as a non-goal, planned for v2 (§19). No Forge workflow calls an LLM today.
- `/forge-architect --update` already finds what changed in the code since the architecture was written. Detecting it with an LLM on every merge duplicates that work, at a token cost per merge.
- The prompt is not headless-safe today: it checks the lead and waits for the user's go.
- A draft PR written without the lead's answers is review work, not less work.
- It would need an `ANTHROPIC_API_KEY` secret and `contents: write`, and PRs opened with `GITHUB_TOKEN` do not trigger `forge-ci`.

If the deterministic signal proves insufficient, the follow-up is one headless run at the threshold, not one per merge, as a separate decision.

## Consequences

- **Compatibility.** This change is released as Forge 0.3.0. Forge rejects unknown config keys, so a project that writes `planning.next_milestone_threshold` needs a CLI that knows it: 0.3.0 or newer. Such a project raises its `forge_version` pin (for example `">=0.3,<0.4"`) in the same PR that adds the key. Projects that do not write the key are unaffected. The version number itself is bumped in the release PR, as for 0.2.0. Until then, a build from the default branch still reports 0.2.0, and its `forge init` writes the `>=0.2,<0.3` pin together with the new key. Do not tag or distribute such a build as 0.2.x. New projects from `forge init` 0.3.0 get the key and a matching pin.
- **Existing projects** get the updated `status.md` and `architect.md` prompts by running `forge init` again (it never overwrites a changed file without `--force`), then `forge adapters generate`.
- **Limits of the signal.**
  - It fires whenever a component's zones changed, including changes that do not affect the design. It means "re-check", not "wrong".
  - An `architecture_drift` item cannot be dismissed by hand. It clears when `<N>.md` changes on the default branch or when N is planned. It can appear again after later merges until N is planned.
  - With merge commits instead of squash merges, the count is commits, not PRs.
  - Specs and architecture files are read from the local working tree, so a stale checkout gives a stale Lead section.
  - Changes in contract zones never count as architecture drift.
  - The milestone to prepare is defined by the list order of `plans/roadmap.yml`.
- **Two meanings, two names.** Task "drift" (ADR 0010) is unchanged. Every name, help text and message for the new signal says "architecture drift".
- **Nothing is automatic.** Forge never merges, plans, designs or releases on the lead's behalf. The Lead section and `arch drift status` only suggest.
