# 0025 — Stacked claims, bottleneck lint and `/forge-next auto`

- Status: accepted
- Date: 2026-12-06

## Context

A real project (80 tasks in M1) stopped completely: every M1 task depended, directly or through others, on M1-T01 (repository scaffolding), and M1-T01 sat in review. Spec §7.2 says a task is `blocked` while any `depends_on` task is not closed, and `forge next` never claims a blocked task. So one pull request waiting for one reviewer left the whole team idle.

The rule itself is sound: a task cannot be built on code that does not exist. But in review the code does exist, on `task/<n>`. Forge had no way to build on it. The plan also gave no warning that one task gated almost the whole milestone.

Users also asked for an unattended mode: claim, implement, self-review and ship several tasks in a row without confirming each step.

## Decision

### 1. Stacked claims: `forge next --stack`

A task is **stackable** when all of the following hold:

- its status is `blocked`, and its milestone is active;
- every dependency that is not closed is **in review**: an open pull request exists from `task/<dep>`, and `origin/task/<dep>` was fetched;
- the branch tips of those dependencies are ordered by ancestry: one tip, the **stack base**, contains all the others.

Every other `forge next` rule still applies (no `blocked:conflict`, zones known, tier, zone overlap).

- Without `--stack`, a stackable task is excluded with the new reason `stackable`. Its detail names the dependencies in review and says to claim it with `--stack`. A blocked task that is not stackable keeps reason `blocked`. If the tips diverge, the detail says the dependencies in review are on separate branches.
- With `--stack`, stackable tasks become candidates. They are ordered after every non-stacked candidate, and then by the usual ADR 0009 order. A task that is ready is always preferred to stacked work.
- **Zone overlap.** A holder whose task branch tip is an ancestor of the stack base does not count against a stacked candidate: its changes are already under the base. These are the dependencies being stacked on and anything they are stacked on in turn. Every other holder counts as usual.
- **Claim commit.** The claim commit's parent is the stack base tip instead of the default branch tip. Everything else in the claim (lease, pending record, verification) is unchanged. The claim's JSON data gains `stacked_on`, a list of `{issue, id}` objects (empty when not stacked), and `stack_base`, an object `{issue, id, branch}` for the stack base (or null). `forge task show --json` carries `stack_base` too. The agent uses it as the self-review range: `git diff origin/<stack_base.branch>...HEAD`.
- **Opt-in.** Stacking is a flag, not the default. If a dependency's review asks for changes, the stacked task must be rebased onto the new tip, and the developer should choose that knowingly. The flag is also accepted with `--dry-run` and `--task`.

### 2. The task's upstream and fork point (sync)

`forge sync` computes the task's **upstream** on every run:

- **stacked**: a task counts as stacked only when its fork point is not an ancestor of the default branch, that is, its branch carries another branch's commits under its own. While such a task has at least one dependency that is not closed, the upstream is the stack base computed as in §1 (`refs/remotes/origin/task/<base>`). If an unclosed dependency is no longer in review (its pull request was closed without a merge, or its branch is gone), sync stops with exit 5. The hint says to wait until the dependency is back in review or merged, or to escalate.
- **not stacked**: the upstream is `origin/<default>`, as before. A task that was never stacked keeps syncing onto the default branch even if a dependency is reopened. Sync only warns.

The **fork point** is the parent of the oldest commit on the branch, between the merge base with the default branch and `HEAD`, whose `Forge-Task` trailer names this task. For a task that was never stacked this is the merge base, so nothing changes. If the fork point is an ancestor of the upstream, sync runs the usual `git rebase <upstream>`. Otherwise it runs `git rebase --onto <upstream> <fork>`, which replays only the task's own commits. This covers a dependency that was squash-merged, rebased or amended after review. A dependency merged with a merge commit needs no special case.

The classification uses the task's own files (`fork..HEAD`, plus uncommitted changes) instead of `merge-base..HEAD`. `sync.json` records `onto` and `fork`, so `--continue` and `--abort` stay correct.

A dependency's PR is often reviewed for longer than the lease (24 h by default). Ship already heartbeats, but a stale claim of mine whose branch has my **open pull request** may now be synced: the open PR holds the zones (ADR 0009), and `forge next` never reclaims a task in review. A stale claim without an open PR is still refused.

### 3. Ship for a stacked task

- **Still stacked:** the pull request targets `task/<base>` and is always a draft. Its body carries the line `<!-- forge:stacked-on #<issue> -->` and a sentence saying it is stacked on the dependency's PR and will be retargeted after that PR merges. No reviewers are requested. The issue gets `status:in-review` as usual. The PR's changed files and the zone check use `fork..HEAD`, so the dependency's files are not listed as out-of-zone.
- **No longer stacked** (every dependency is closed): ship finds the open PR by head alone, whatever its base. GitHub retargets a PR when its base branch is deleted after a merge, but not always. If the base is not the default branch, ship changes it to the default branch. If the body carries the stacked marker, ship removes the marker and the sentence, marks the PR ready for review (GraphQL `markPullRequestReadyForReview`), and requests reviewers. A draft the user made with `--draft` (no marker) is left a draft, as before.
- `GitHubClient` gains `update_pull(..., base=...)` and `mark_pull_ready(number)`. `FakeGitHub` implements both.

### 4. Restack notice in `forge next`

`forge next` (claim or dry run) adds `data.restack`: my open stacked PRs (stacked marker in the body) whose dependencies are now all closed. Each entry gives `{issue, id, pr, worktree}`. It also adds one info message per PR telling the user to run `forge sync` then `forge ship` in that worktree. The CLI does nothing else with them: it stays deterministic, and the agent or the user acts.

### 5. Plan lint: `bottleneck` warning

`forge plan validate` warns `bottleneck` for a task whose transitive dependents are at least half of the milestone's other tasks, when the milestone has at least 6 tasks. Only the topmost task of a chain of bottlenecks is warned: a task none of whose transitive dependencies is warned. The hint: keep the task small and review it first (or have the lead merge it before the milestone opens to the team), split it if possible, and let developers use `forge next --stack` meanwhile. It is a warning, not an error: a scaffolding task is often unavoidable.

### 6. `/forge-next auto [N]`

The `next` prompt accepts `auto` with an optional count (default 5, at most 10). In auto mode the agent loops without asking the user:

1. `forge next --stack --dry-run --json`, which claims nothing. If its messages say "you already hold #n", finish that task first (follow `/forge-dev`, self-review, ship) instead of claiming another;
2. handle `data.restack` entries before claiming: for each, `forge sync --repo <worktree> --json` then `forge ship --repo <worktree> --json`. If `worktree` is null, run nothing and list the entry in the final report ("restack by hand"). A failed restack (non-zero exit) is reported and skipped, never retried in a loop. Stop on exit 3 of the preview (nothing to claim) after this;
3. claim with `forge next --stack --json`;
4. load the context and implement it following `/forge-dev` (no outline confirmation);
5. self-review the diff against the `/forge-review` checklist (using a reviewer subagent when one is available), and fix the blocking findings. The range is `git diff origin/<stack_base.branch>...HEAD` when `data.stack_base` is set, otherwise `origin/<default>...HEAD`. The agent never changes files of the dependency below the base;
6. `forge ship --json`;
7. repeat until N tasks are shipped or a stop condition is met.

The loop stops, with a report, on exit 3 (nothing to claim), exit 4 (escalation), exit 1 or 5 (failure or precondition), or checks that still fail after two fix attempts. In that last case the task stays claimed, so the user can pick it up with `/forge-dev`. The loop never merges, approves or reclaims, never uses `--any-tier`, and never force-resolves. Merging stays human. The final report lists each task with its PR, whether it is stacked, and why the loop ended.

The CLI does not loop: spec §2 keeps the CLI deterministic, and the loop is reasoning. Avoiding a permission prompt on every command depends on the coding tool's permission mode, which Forge does not set. `docs/forge/faq.md` explains it.

## Consequences

- A team is no longer idle while a dependency is in review: developers can build on it and open draft PRs that become reviewable when it merges.
- If a dependency's review asks for changes, the stacked tasks above it need a `forge sync`. Conflicts there are ordinary sync conflicts, with the same resolvers and escalation.
- Stacked chains can grow deep, and Forge sets no limit. Each layer is reviewed only once the layer below it has merged.
- `blocked` keeps its meaning (a dependency is not closed). The `stackable` reason in `forge next` tells the user when work is possible anyway.
- A reviewer may see a draft PR targeting another task branch. The PR body explains why.
- Known limit: a dependency closed after the stack base was last synced is not in the base until the base's owner syncs. The stacked task picks it up when it is rebased onto the default branch.
- A dependency closed without a merge (`not_planned`) drops its commits from the stacked task at the next sync.

## Implementation notes (sync and ship)

- **GitHub APIs, checked 2026-12-06.** REST `PATCH /repos/{owner}/{repo}/pulls/{pull_number}` accepts `base` (a branch of the same repository) but has no `draft` field, so a draft cannot be made ready through REST. The GraphQL mutation `markPullRequestReadyForReview(input: {pullRequestId: ID!})` returns `pullRequest`. `GhCliClient.mark_pull_ready` reads the PR (`GET pulls/{n}`) for its `node_id`, skips the mutation when the PR is not a draft, and otherwise posts the mutation with `gh api -X POST graphql --input -`. A response carrying `errors` is a `GitHubError`.
- **Unknown dependency ids** are left out of the stack computation. Sync keeps its earlier warning that their zones are not considered, instead of stopping with exit 5.
- **When sync rebases.** A rebase is also needed when `origin/<upstream>` is already in the branch but the fork point is not under it. For example, a dependency was closed without a merge while the default branch did not move. Its commits are then dropped (`--onto`), so a task whose dependency is closed `not_planned` ships only its own commits. `--continue` applies the same test to the recorded `onto` and `fork`.
- **Task files.** Sync's task files and ship's changed files start at the fork point. They start at the merge base instead when the fork point is under the merge base, which happens when the upstream was merged into the branch by hand. That keeps the behaviour from before this ADR.
- **`sync.json`** keeps `version: 1` and gains `fork`, `onto_ref` and `stacked_on`. A file without them reads as a plain rebase onto the recorded `onto`.
- **Ship ordering when a PR stops being stacked:** retarget, then mark ready, then strip the marker. An interrupted run leaves the marker in place, so the next ship completes the change. If a stacked PR is not a draft (made ready by hand), ship warns and does not convert it back.

## Implementation notes (claim)

- **`stackable` vs other reasons.** A stackable task is excluded as `stackable` only when it would be a candidate with `--stack`. If another rule fails (tier, unknown zone, zone overlap with an unrelated holder), that reason is reported instead. A blocked task that is not stackable gets the detail `a dependency is not closed; <why it cannot be stacked>`.
- **Post-claim verification.** A live claim whose claim commit is already in the history of my claim commit is not a conflict: my claim is built on that task's branch. Without this rule a stacked claim always yielded to its dependency's live claim, including when an interrupted claim was completed. Claims built on the default branch are not affected.
- **Resumes of stacked work.** For a task with a branch (handoff, release or reclaim) whose dependencies are not all closed, holders whose branch tip is an ancestor of the task's own branch tip do not count for zone overlap. This is the same rule as for the stack base. A task that is both stackable and resumed gets both exemptions. Without this rule, a stacked task that was handed off could not be resumed while its dependency was in review.
- **Restack `worktree`.** It is the worktree registered on `task/<n>`. Otherwise, with worktrees enabled, it is `<worktrees_dir>/task-<n>` when that directory exists. Otherwise it is `null`, and the message says "in a checkout of task/<n>". A path that does not exist is never given.
- **Rollback without a pending record** (written by an older Forge): a claim whose parent carries no event of its own task created the branch, so a yield deletes the branch. It never resets the branch to the dependency's tip.
- **`release-claim --delete-branch`** counts the task's commits from its fork point. A stacked claim with no work can then be deleted: the dependency's commits are not the task's.
