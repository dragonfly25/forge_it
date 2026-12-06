---
name: next
description: Pick and claim the next available task, then load its context. With auto, work through several tasks in a row
args: "[task-id] [--stack] [--reclaim] [--agent <id>] | auto [N]"
roles: [dev]
---
## Goal
Interactive mode (the default): claim the next task that fits you, load its full context, and agree an implementation outline with the user before any code is written.

Auto mode (`auto [N]`): claim, implement, self-review and ship up to N tasks in a row, without asking the user between steps. See "Auto mode" below. Use it only when the user wrote `auto`.

## Steps
These steps are for interactive mode. If the first argument is `auto`, go to "Auto mode".

1. Optional preview. Use it when the user asks what is available, or you want to check before claiming:
   `forge next --dry-run --json`
2. Claim a task. Pass the task id only when the user named one:
   `forge next --json`
   `forge next --task M1-T07 --json` (or `--task 42`, or `--task "#42"` with quotes: an unquoted `#` starts a shell comment)
   Add `--stack` only when the user agrees to build on a dependency that is still in review (see Exit codes, `3`). It also works with `--task` and `--dry-run`.
   Add `--reclaim` only when the user wants to take over a stale task. Add `--agent <id>` only when the user names an agent.
   Add `--delegation off|auto|on` only when the user states how the code should be written for this task (`off`: you write it, `on`: delegate it to `forge-implementer`). Otherwise leave it out: an earlier choice saved for this task stays in effect, and without one the profile and the project decide.
3. Load the full context (task metadata, issue body, spec sections for the covered ACs, zones and their paths, dependency summaries, ADRs, the delegation decision, and the latest handoff note if there is one):
   `forge task show --json`
   If you passed `--delegation` in step 2, pass the same value here, for example `forge task show --delegation off --json`. Forge saves the choice in the task's local state until release or handoff (a new `--delegation` replaces it), so `forge ship` and `forge status` report the decision you followed.
4. Read the code the task touches. Keep your own context small (see Subagents).
5. Summarize for the user: the task id and title, what must be true when done (`done_when`), the zones, the dependencies, the handoff note if any, the delegation decision from `data.delegation` (`delegate` and `reason`), and the worktree path to work in. If `data.stacked_on` is not empty, say that the task is stacked on those dependencies: its code builds on their unmerged work.
6. If `data.restack` is not empty, tell the user. Each entry is an open stacked PR of theirs whose dependencies have all merged. It needs `/forge-sync`, then `/forge-ship`, in its worktree. Offer to do it before the new task. Do not do it without the user's answer.
7. Propose an implementation outline: files to change, order of steps, tests to write, risks. If `data.delegation.delegate` is true, outline it as briefs for `forge-implementer`.
8. Ask the user to confirm the outline. Do not write code before they confirm.

## Auto mode
`/forge-next auto [N]` is meant to run unattended. The coding tool should run in a permission mode that does not ask before every command. The user chooses that mode. Forge does not change it, and neither do you. If your tool asks before each command, tell the user once, in one line, then go on.

Count. `N` is the number of tasks to ship. The default is 5. The maximum is 10: if the user asks for more, use 10 and say so. If `N` is not a whole number above 0, ask the user before you start. This is the only question auto mode allows.

Loop. Repeat until N tasks are shipped or a stop condition is met. Do not ask the user for confirmation between steps or between tasks.

1. Preview. This claims nothing:
   `forge next --stack --dry-run --json`
   If `messages` say "you already hold #n", do not claim another task. Finish the held task first: go to step 4 (load its context), then follow steps 5 to 8 for it, including `/forge-dev`, the self-review and ship. Then go back to step 1.
2. Restack first. If `data.restack` is not empty, do it before you claim. For each entry, in its `worktree`:
   `forge sync --repo <worktree> --json`
   `forge ship --repo <worktree> --json`
   - If `worktree` is null, run nothing for that entry. Skip it and list it in the final report as "restack by hand".
   - If a call exits non-zero, report it and skip that entry. Do not retry it, and do not loop on it. Say in the report what the exit code and `messages` were. A sync left in progress there is for the user to finish with `/forge-sync`.
   - A restacked PR is not a new task: it does not count toward N.
   If the preview exited `3`, the restack is the last thing you do: then stop.
3. Claim:
   `forge next --stack --json`
   Stackable tasks come after every ready task, so a ready task is always preferred. Note `data.stacked_on` for the report (non-empty means the task is stacked).
4. Load the context:
   `forge task show --json`
   Note `data.stack_base` (`issue`, `id`, `branch`, or null). The claim output carries the same field.
5. Implement the task following `/forge-dev`: its steps, its delegation decision, its zones and guardrails. Skip the outline: do not ask the user to confirm it. Write tests for each `done_when` item and run the project checks.
6. Self-review the diff against the `/forge-review` checklist: every `covers` criterion, every `done_when` item and its test, zones, contracts, component and interfaces, `.forge/rules.md`. Use `forge-reviewer` if it is available. Fix the blocking findings and run the checks again. Do at most two review and fix rounds.
   Diff range. If `data.stack_base` is set, review only your own commits: `git diff origin/<stack_base.branch>...HEAD`. Otherwise use `git diff origin/<default>...HEAD`. Give the reviewer subagent the same range. Never change files of the dependency below the base: they belong to another task and another PR.
7. Ship:
   `forge ship --json`
   On exit `2`, fix the cause (checks, your own conflicts) following `/forge-sync` and `/forge-ship`, commit, and run ship again. Retry at most twice. If it still exits `2`, stop the loop. The task stays claimed, so the user can take it over with `/forge-dev`.
8. Record the task, its PR, whether it is stacked and the outcome. Count it as shipped. Go back to step 1.

Stop conditions. Stop the loop, and write the final report, when:
- N tasks are shipped;
- `forge next` exits `3`: nothing to claim (handle `data.restack` first if it is not empty);
- any call exits `4`: an escalation. Do not retry. (A restack call is the exception: report it and skip, see step 2.);
- any call exits `1` or `5`, except where a step above says to retry or skip;
- the checks still fail after two fix attempts, or ship still exits `2` after two retries. Leave the task claimed;
- the task needs something you cannot decide alone: a file outside its zones, a contract you do not own, or a spec that is unclear. Do not guess. Run `forge escalate --reason "<what and why>" --json` when the cause belongs to someone else, and leave the task claimed.

Auto mode never:
- merges, approves or requests changes on a PR (merging stays human);
- reclaims a task, or uses `--reclaim`, `--any-tier` or `--force-resolve`;
- pushes by hand, or creates a PR with `gh`: only `forge ship` publishes;
- marks a stacked PR ready or retargets it yourself: `forge ship` does it after the dependencies merge;
- weakens, skips or deletes a check or a test to get a pass;
- asks the user between tasks.

## Exit codes
- `forge next` `0`: claimed, resumed, or "you already hold #n". In interactive mode, continue with step 3. Work in the worktree path from `data`. In auto mode, a task you already hold counts as the first task of the loop: finish it before you claim another (step 1).
- `forge next` `3`: nothing to claim. Read the counts of exclusions in `data` and say why in plain words (blocked by dependencies, zones held by others, tier mismatch, in review). Then:
  - If the exclusions include the reason `stackable`, the blocking dependency is in review: its code exists on its task branch, but is not merged. Say it in plain words, name the dependencies from the detail, and offer `forge next --stack --json`. Explain what it does: the new task is built on the unmerged work of that dependency, and its pull request is a draft that targets the dependency's branch. Forge retargets it to the default branch after the dependency merges. If the dependency's review asks for changes, the stacked task needs a `/forge-sync`. Claim with `--stack` only if the user agrees.
  - If the detail says the dependencies in review are on separate branches, the task cannot be stacked. Say so and suggest waiting for a merge or asking the lead.
  - If `data.restack` is not empty, tell the user to sync and ship those PRs (see step 6).
  - If stale claims exist, offer `--reclaim`. If tasks need a tier you cannot serve, offer `--any-tier` only if the user agrees. Otherwise suggest `/forge-status` or asking the lead. Do not retry in a loop.
- `forge next` `5`: a precondition failed. Common causes and actions:
  - CLI version outside `forge_version`: ask the user to install the pinned version.
  - no profile, or the profile login differs from the `gh` login: run `/forge-setup`.
  - an incomplete claim of yours on #n: run `forge next --task <n> --json` to complete it.
  - dirty working tree or a diverged local branch: show `messages`, ask the user. Do not stash, reset or delete anything yourself.
- `forge next` `1`: a GitHub or git failure, or an invalid `--delegation` mode (use `off`, `auto` or `on`). Report `messages`.
- `forge task show` `0`: use the context. `5`: no current task (claim one first). `1`: report.
- Auto mode, `forge sync --repo <worktree>` and `forge ship --repo <worktree>` for a restack (step 2): `0` means done, record the PR. Any other exit code: report it with `messages`, skip that entry, and do not retry.
- Auto mode, `forge ship` for the task you work on (step 7):
  - `0`: done. Record the PR.
  - `2`: you must act. Conflicts, failing checks or unzoned files. Fix following `/forge-sync` and `/forge-ship`, then retry. At most two retries, then stop.
  - `4`: escalation. Stop the loop. Tell the user who was mentioned.
  - `5`: a precondition failed, for example a dependency left review (its PR was closed without a merge, or its branch is gone). Stop the loop and report `messages`.
  - `1`: report `messages`. If ship says that re-running completes the remaining steps, run it once more. Otherwise stop.
- Otherwise `2` and `4` are not expected from these calls. Report the output to the user.

## Guardrails
- Claim at most one task at a time. If you already hold a task, tell the user and suggest `/forge-dev`, `/forge-ship` or `/forge-handoff`. In auto mode, finish and ship the task you hold before you claim the next one.
- Interactive mode only: do not write code before the user confirms the outline.
- Do not claim by creating branches or pushing by hand. Only `forge next` claims.
- Do not use `--any-tier` or `--reclaim` unless the user agreed. In auto mode, never use them.
- Use `--stack` in interactive mode only after the user agrees. Auto mode uses it by design.
- If the context is unclear or the task looks wrong, ask the user. In auto mode, do not guess: stop and report.

## Subagents
- If `forge-explorer` is available, delegate step 4 of the interactive steps to it: ask for a compact summary of the relevant code, specs and ADRs for the task's zones. Otherwise read them yourself and keep notes short.
- Writing the outline stays with you (the main agent). Writing the code is decided by `data.delegation` and handled in `/forge-dev`. Do not start it here in interactive mode.
- Auto mode: `/forge-dev` decides whether `forge-implementer`, `forge-test-writer` and `forge-explorer` are used. For the self-review, delegate to `forge-reviewer` if it is available, and check its findings yourself. Without subagents, do all of it yourself.

## Final report
Interactive mode. Tell the user:
- the task claimed (id, title, issue number, tier, size), whether it is stacked (and on which tasks), or why nothing was available;
- the zones and the worktree path;
- the delegation decision (delegate or not, and why);
- any `data.restack` entries and what to run for them;
- the outline you propose, and the question: "Shall I start?";
- any handoff note and any warning from the call.

Auto mode. Tell the user:
- a table with one row per task: task id, PR URL, stacked (yes or no, and on which task), outcome (shipped, left claimed, escalated);
- the restacked PRs you synced and shipped, if any, the ones that failed (exit code and `messages`), and the ones to "restack by hand" (no worktree);
- why the loop ended: N reached, nothing to claim, escalation, failure, or checks that kept failing;
- what the user must do next: the PRs to review (stacked PRs are drafts with no reviewers until their dependencies merge), the tasks left claimed and what blocked them, the escalations and who was mentioned. Remind them that merging is theirs.
