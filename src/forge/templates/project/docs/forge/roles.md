# Roles: lead and dev

`.forge/team.yml` gives each person one or both roles. Every member can do the developer work. The lead has extra duties.

## Dev

A dev takes tasks and delivers them.

- Set up the machine: `/forge-setup`.
- Claim a task: `/forge-next`. To work through several tasks without confirming each step: `/forge-next auto`.
- Implement it inside its zones: `/forge-dev`.
- Keep the branch current: `/forge-sync`.
- Open the pull request: `/forge-ship`.
- Review other people's pull requests: `/forge-review <pr>`.
- Hand a task off when blocked or out of tokens: `/forge-handoff`.
- Propose work the plan missed. The agent files it as a proposal; the dev does not do it unprompted.
- Escalate when a conflict or failing check belongs to someone else.
- Choose how the code is written: `off`, `auto` or `on` (delegation), within what the project allows. See `onboarding.md`.

A dev does not change the plan, the architecture, the zones or the project config on their own.

## Lead

The lead is the person responsible for one milestone. The role rotates between milestones.

A project can have several leads. A lead who joins after the project is set up skips `forge init` and `/forge-configure`: see "For a lead who joins a project that already uses Forge" in `onboarding.md`.

- **Configure**: fill `.forge/config.yml`, `team.yml` and `zones.yml` with `/forge-configure`, then check them with `forge config validate`. Run `/forge-configure --update` when the codebase changes shape. The agent proposes, and writes only after the lead agrees. The changes arrive as a pull request.
- **Own the architecture**: for each milestone, design the components and the interfaces with `/forge-architect <milestone>`. It writes `docs/architecture/<milestone>.md`, updates `docs/architecture/overview.md` and runs `forge arch validate <milestone>`. The design arrives as a pull request titled `arch: <milestone>`. Run `/forge-architect <milestone> --update` when the specs or the code change the design.
- **Plan**: turn specs into a roadmap with `/forge-plan roadmap <spec-file>`, and a merged architecture into a task plan with `/forge-plan <milestone>`. The order is roadmap, architecture, merge, plan. The plan never adds a component or an interface. Plans arrive as pull requests for the team to read. For a large milestone, the lead's agent writes the skeleton itself and hands the detail to `forge-planner` subagents (`forge-arch-writer` for the architecture), one per batch, in parallel. The batch size comes from `planning.max_tasks_per_agent` and `planning.max_components_per_agent`. The lead can raise the tier of these subagents with `models.min_tier_for: {planner: strong}` (the key `arch-writer` works the same way); `min_tier_for.plan` and `min_tier_for.architecture` apply only to the main agent.
- **Approve the plan**: merging the plan pull request makes the `forge-plan-apply` workflow create the task issues. The lead can run `forge plan apply <milestone>` by hand if needed.
- **Own the zones**: add or change zones in `.forge/zones.yml` when the codebase grows (`/forge-configure --update` helps). Mark interface areas as contract zones.
- **Triage proposals**: each proposal is an issue labeled `status:proposed`. The lead accepts it by adding a task with `proposal: <issue number>` to the plan, or rejects it by closing the issue with a comment.
- **Decide escalations**: when a task is labeled `blocked:conflict`, the lead helps decide who changes what.
- **Watch the health**: `/forge-status` shows stale claims, proposals waiting, version mismatches and profile problems.
- **Release**: when every task of the milestone is closed, run `/forge-release <milestone>`.
- **Own the project config**: `.forge/config.yml` (checks, resolvers, model constraints, delegation policy) and `.forge/team.yml`.
- **Set the delegation policy**: the `delegation` section of `.forge/config.yml` sets the project default and the modes members may choose (`default: auto`, `allowed: [off, auto, on]`). Devs pick their own mode inside it, in their profile or for one task. The lead can raise the tier of `forge-implementer` with `models.min_tier_for: {implementer: strong}`.

### Your day as a lead

Pull the default branch, then run `/forge-status` (`$forge-status` in Codex, `forge status` in a terminal). Read the **Lead** section, at the end of the report, from top to bottom. It lists what is waiting for you, in the order to handle it, with the command to run. Only leads see it: members with the role `lead` in `.forge/team.yml`, and the `lead` of a milestone in `plans/roadmap.yml`.

| The Lead section shows | Run |
|---|---|
| Tasks blocked by a conflict | No command: read the issue comments and decide who changes what. |
| An open `arch: <milestone>` PR | No command: review the design and merge it. |
| An open `plan: <milestone>` or `plan: roadmap` PR | No command: review the plan and merge it. |
| Proposals waiting for a milestone | `/forge-plan <milestone> --update` to accept (a task with `proposal: <issue number>`); close the issue to reject. |
| Proposals waiting with no milestone | No command: add a task with `proposal: <issue number>` to a plan, or close the issue. |
| A milestone with every task closed | `/forge-release <milestone>` |
| Next milestone: specs not ready | No command: answer the open questions, mark them `RESOLVED`, set `status: ready`. |
| Next milestone: no architecture, or a draft | `/forge-architect <milestone>` |
| Next milestone: the architecture cannot be read | `forge arch validate <milestone>`, then fix the errors it lists. |
| Next milestone: the architecture may be outdated | `/forge-architect <milestone> --update` |
| Time to plan the next milestone | `/forge-plan <milestone>` |

In the terminal, items are numbered and each command is on the next line, after `->`. An item of a milestone led by someone else ends with `(lead: <login>)`.

The "next milestone" rows are for the first milestone in `plans/roadmap.yml` that is not planned yet (it has no task issue other than dropped or proposed ones). They appear from the start for the first milestone of the roadmap. For a later one, they appear once the milestone before it has `planning.next_milestone_threshold` of its tasks done (default `0.7`, in `.forge/config.yml`). While its `plan:` PR is open, only the PR is listed. "May be outdated" means the code under its components changed since `docs/architecture/<milestone>.md` was last changed on the default branch: re-check it, the design may still hold. This is normal for the milestone being built, and matters for milestones not planned yet. `forge arch drift status` shows which components and files moved. The release row appears only when the milestone has no open task issue left.

The section only suggests. Nothing is merged, designed, planned or released without you. When it lists nothing, it prints `✓ nothing is waiting for you`: look at the Team, Blocked and Health sections, or let the team work.

## Who may do what

| Action | Dev | Lead |
|---|---|---|
| Claim, build, sync, ship, review | yes | yes |
| Propose new work | yes | yes |
| Write the architecture | no | yes |
| Write and apply plans | no | yes |
| Accept proposals | no | yes |
| Edit zones, config and team | no | yes |
| Release a milestone | no | yes |

The table is a convention. Forge does not check the lead role for planning: `forge arch validate`, `forge plan validate` and `forge plan apply` run for anyone with access, and `forge-plan-apply` runs the last two (`forge plan validate` and `forge plan apply`) in CI. Only `forge release` checks the role, and its check is soft: it warns when the person is neither the milestone's `lead` in `plans/roadmap.yml` nor a team member with the role `lead`, and it carries on. Treat the warning as a stop.

`forge release <milestone> --version X.Y.Z` runs in two steps, and the lead runs the same command both times:
1. When every task of the milestone is closed, it opens a release pull request `chore(release): vX.Y.Z` that adds the changelog section. Forge never pushes to the default branch. The team reviews and merges the pull request like any other.
2. After the merge, the same command tags the merged commit `vX.Y.Z`, creates the GitHub release and closes the GitHub milestone.

It stops with exit code 5 when tasks are still open (it lists them), when `--version` is missing (the hint suggests the next version), or when the version was already released for another milestone.
