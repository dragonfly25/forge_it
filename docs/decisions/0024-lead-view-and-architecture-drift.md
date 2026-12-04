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
- **Baseline**: the last commit on the default branch that changed `<M>.md`. Editing the file resets it. A file not yet committed on the default branch gets a `problem` and is not stale.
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

The signal says "these components moved". It is not a verdict. `/forge-architect <M> --update` (an agent, with the lead in the loop) decides whether the design actually needs to change.

### 3. Lead section in `forge status`

- **Who sees it.** The caller is a lead when they are a member with role `lead` in `.forge/team.yml`, or the `lead` of at least one milestone in `plans/roadmap.yml`. Non-leads get `"lead": null` and no section.
- **Scope.** Omitted with `--me`. Not filtered by `--milestone`. It is the last section.
- **Cost.** Read-only. It adds no GitHub API call.
- **Specs and architecture files** are read from the lead's working tree.
- **`health.proposals` and `blocked.by_conflict` stay where they are.** The `plan`, `status` and `release` prompts read them. The Lead section repeats them as chores.

JSON: `"lead": {"login", "threshold", "items": [{"kind", "milestone", "owner", "summary", "command", "details"}]}`. `owner` is the roadmap lead of the item's milestone, or `null`. `command` is what to run, or `null` when the action is not a command.

Items, in output order. That order is also the order to handle them:

| `kind` | When | `command` |
|---|---|---|
| `escalations` | open tasks labeled `blocked:conflict` | `null` (decide who resolves each) |
| `release` | a milestone has every counted task done and its GitHub milestone is still open | `/forge-release <M>` |
| `architecture_pr` | an open PR titled `arch: M<n>` | `null` (review the PR) |
| `proposals` | open issues labeled `status:proposed` | `/forge-plan <milestone> --update` |
| `spec_not_ready` | next milestone: a roadmap spec is missing, not `ready`, or has unresolved open questions | `null` (edit the specs) |
| `architecture_missing` | next milestone: no `<N>.md` and `planning.architecture: required` | `/forge-architect <N>` |
| `architecture_invalid` | next milestone: `<N>.md` cannot be read | `forge arch validate <N>` |
| `architecture_draft` | next milestone: `<N>.md` has `status: draft` | `/forge-architect <N>` |
| `architecture_drift` | next milestone: `<N>.md` is `ready` and has architecture drift | `/forge-architect <N> --update` |
| `plan_next` | milestone M reached the threshold and the next one is not planned | `/forge-plan <N>` |

**Preparing the next milestone.** The last six items appear only when the roadmap exists, a milestone M has `done / total >= threshold`, and the next milestone N in roadmap list order has no task issues yet. They follow the order of the work: specs, then architecture (at most one architecture item, and none while an `arch: N` PR is open), then the plan. Before the threshold nothing about N is shown. Progress counts tasks as the Milestone section does: dropped and proposed tasks are excluded.

### 4. Prompts and docs

- `/forge-status` presents the Lead section first, in order, each item with its command, and never runs the commands itself. It may call `forge arch drift status --json` when the lead asks why an architecture is flagged.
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

- **Compatibility.** This ships as Forge 0.3.0. Forge rejects unknown config keys, so a project that writes `planning.next_milestone_threshold` needs a CLI that knows it: 0.3.0 or newer. Such a project should raise its `forge_version` pin (for example `">=0.3,<0.4"`). New projects from `forge init` 0.3.0 get the key and a matching pin. Projects that do not write the key are unaffected.
- **Existing projects** get the updated `status.md` prompt by running `forge init` again (it never overwrites a changed file without `--force`), then `forge adapters generate`.
- **Limits of the signal.**
  - It fires whenever a component's zones changed, including changes that do not affect the design. It means "re-check", not "wrong".
  - With merge commits instead of squash merges, the count is commits, not PRs.
  - Specs and architecture files are read from the local working tree, so a stale checkout gives a stale Lead section.
  - Changes in contract zones never count as architecture drift.
  - "Next milestone" is defined by the list order of `plans/roadmap.yml`.
- **Two meanings, two names.** Task "drift" (ADR 0010) is unchanged. Every name, help text and message for the new signal says "architecture drift".
- **Nothing is automatic.** Forge never merges, plans, designs or releases on the lead's behalf. The Lead section and `arch drift status` only suggest.
