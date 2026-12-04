"""The Lead section of ``forge status``: coordination chores waiting for a lead.

The section is shown only when the caller is a lead: a member with role ``lead`` in
``.forge/team.yml`` or the ``lead`` of at least one milestone in ``plans/roadmap.yml``
(logins compared case-insensitively). Any lead sees every chore, as in
:func:`forge.core.release.is_lead` where a team lead is lead of every milestone.

Each chore is a :class:`LeadItem` with a one-sentence summary and, when there is one, the
command to run. Items come in do-order:

1. ``escalations``: open tasks labeled ``blocked:conflict`` (one item);
2. ``architecture_pr``: open pull requests titled ``arch: M<n>``;
3. ``plan_pr``: open pull requests titled ``plan: M<n>`` or ``plan: roadmap``;
4. ``proposals``: open ``status:proposed`` issues, one item per GitHub milestone (natural
   order), then one item for those without a milestone;
5. ``release``: milestones whose counted tasks are all done, with no open ``forge:task``
   issue left (the check of ``forge release``) while their GitHub milestone is still open;
6. the "prepare milestone N" chain (at most one): N is the first roadmap milestone that is not
   planned, when no later roadmap milestone is planned, no ``plan: N`` pull request is open,
   and N is the first roadmap entry or the previous entry reached
   ``planning.next_milestone_threshold``. It holds ``spec_not_ready``, one architecture item
   (``architecture_missing``, ``architecture_invalid``, ``architecture_draft`` or
   ``architecture_drift``; none while an ``arch: N`` pull request is open) and
   ``plan_next``.

Everything is computed from data :func:`forge.core.report.build_status` already read (no
extra GitHub call) plus files of the working tree and the local git history. This module
never imports typer, rich or :mod:`forge.core.report`.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from forge.core.arch_drift import architecture_drift
from forge.core.architecture import architecture_path, load_architecture
from forge.core.config import ForgeConfig
from forge.core.errors import ConfigError
from forge.core.git import Git, GitError
from forge.core.github import PullRequest
from forge.core.graph import natural_key
from forge.core.plan import Roadmap
from forge.core.spec import load_spec
from forge.core.team import Team
from forge.core.zones import ZonesConfig

LEAD_SECTION = "lead"
"""Name of the section in ``data["sections"]``."""

ARCH_PR_RE = re.compile(r"^arch:\s*(M\d+)\b")
"""Title of an architecture pull request: ``arch: M2`` (trailing text allowed)."""

PLAN_PR_RE = re.compile(r"^plan:\s*(M\d+|roadmap)\b")
"""Title of a plan pull request: ``plan: M2`` or ``plan: roadmap`` (trailing text allowed)."""

ROADMAP_PLAN = "roadmap"
"""What ``plan: roadmap`` plans: the roadmap itself, not a milestone."""

ESCALATIONS = "escalations"
ARCHITECTURE_PR = "architecture_pr"
PLAN_PR = "plan_pr"
PROPOSALS = "proposals"
RELEASE = "release"
SPEC_NOT_READY = "spec_not_ready"
ARCHITECTURE_MISSING = "architecture_missing"
ARCHITECTURE_INVALID = "architecture_invalid"
ARCHITECTURE_DRAFT = "architecture_draft"
ARCHITECTURE_DRIFT = "architecture_drift"
PLAN_NEXT = "plan_next"

KINDS: tuple[str, ...] = (
    ESCALATIONS,
    ARCHITECTURE_PR,
    PLAN_PR,
    PROPOSALS,
    RELEASE,
    SPEC_NOT_READY,
    ARCHITECTURE_MISSING,
    ARCHITECTURE_INVALID,
    ARCHITECTURE_DRAFT,
    ARCHITECTURE_DRIFT,
    PLAN_NEXT,
)
"""Every item kind, in output order."""


# --------------------------------------------------------------------------- inputs


class TaskLike(Protocol):
    """A task as the Blocked section lists it (``forge.core.report.TaskRef``)."""

    @property
    def issue(self) -> int: ...

    @property
    def id(self) -> str: ...

    @property
    def title(self) -> str: ...

    @property
    def url(self) -> str: ...


class ProposalLike(Protocol):
    """A proposal as the Health section lists it (``forge.core.report.Proposal``)."""

    @property
    def issue(self) -> int: ...

    @property
    def title(self) -> str: ...

    @property
    def task(self) -> str | None: ...

    @property
    def url(self) -> str: ...

    @property
    def milestone(self) -> str | None: ...


@dataclass(frozen=True)
class MilestoneProgress:
    """Counted tasks of one milestone (the Milestone section's rules: no dropped, no
    proposed tasks) and how many of them are done."""

    done: int
    total: int

    @property
    def ratio(self) -> float:
        """``done / total``; 0 without counted tasks."""
        return self.done / self.total if self.total else 0.0


@dataclass(frozen=True)
class LeadInputs:
    """Everything :func:`build_lead_section` reads.

    ``progress`` maps every milestone with counted tasks to its progress.
    ``planned_milestones`` holds every milestone with at least one ``forge:task`` issue (valid
    block or not) that is neither dropped (closed as not planned) nor labeled
    ``status:proposed``. ``open_task_milestones`` holds every GitHub milestone with at least
    one open ``forge:task`` issue (valid block or not), as ``forge release`` checks it.
    ``pulls`` are the open pull requests, ``open_milestones`` the open GitHub milestones,
    ``conflicts`` the open tasks labeled ``blocked:conflict``. ``default_sha`` is the fetched
    default-branch commit used for architecture drift.
    """

    login: str
    team: Team | None
    roadmap: Roadmap | None
    config: ForgeConfig
    progress: Mapping[str, MilestoneProgress]
    planned_milestones: Collection[str]
    open_task_milestones: Collection[str]
    open_milestones: Collection[str]
    pulls: Sequence[PullRequest]
    proposals: Sequence[ProposalLike]
    conflicts: Sequence[TaskLike]
    repo_root: Path
    git: Git
    zones: ZonesConfig | None
    default_sha: str


# --------------------------------------------------------------------------- output


@dataclass(frozen=True)
class LeadItem:
    """One chore. ``milestone`` is ``None`` for cross-milestone chores; ``owner`` is the
    roadmap lead of that milestone when known; ``command`` is what to run, or ``None`` when
    the chore is a decision without a command."""

    kind: str
    milestone: str | None
    owner: str | None
    summary: str
    command: str | None
    details: Mapping[str, Any] = field(default_factory=dict)

    def to_data(self) -> dict[str, Any]:
        """JSON form."""
        return {
            "kind": self.kind,
            "milestone": self.milestone,
            "owner": self.owner,
            "summary": self.summary,
            "command": self.command,
            "details": dict(self.details),
        }


@dataclass(frozen=True)
class LeadSection:
    """The chores waiting for lead ``login``, in do-order. ``threshold`` is
    ``planning.next_milestone_threshold``."""

    login: str
    threshold: float
    items: tuple[LeadItem, ...]

    def to_data(self) -> dict[str, Any]:
        """JSON form."""
        return {
            "login": self.login,
            "threshold": self.threshold,
            "items": [item.to_data() for item in self.items],
        }


# --------------------------------------------------------------------------- who


def is_lead_login(login: str, team: Team | None, roadmap: Roadmap | None) -> bool:
    """True when ``login`` has role ``lead`` in the team or leads a roadmap milestone.

    Logins are compared case-insensitively.
    """
    who = login.casefold()
    if team is not None:
        member = team.member(login)
        if member is not None and member.is_lead:
            return True
    if roadmap is not None:
        return any(m.lead is not None and m.lead.casefold() == who for m in roadmap.milestones)
    return False


# --------------------------------------------------------------------------- builder


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def _owner(roadmap: Roadmap | None, milestone: str) -> str | None:
    entry = roadmap.find(milestone) if roadmap is not None else None
    return None if entry is None else entry.lead


def build_lead_section(inputs: LeadInputs, warnings: list[str]) -> LeadSection | None:
    """Build the Lead section; ``None`` when ``inputs.login`` is not a lead.

    Never raises for content problems: an unreadable spec or architecture becomes an item,
    and architecture drift that cannot be computed becomes a warning appended to
    ``warnings``.
    """
    if not is_lead_login(inputs.login, inputs.team, inputs.roadmap):
        return None
    arch_prs = _pull_items(inputs, ARCH_PR_RE, ARCHITECTURE_PR)
    plan_prs = _pull_items(inputs, PLAN_PR_RE, PLAN_PR)
    items: list[LeadItem] = []
    items.extend(_escalations(inputs))
    items.extend(arch_prs)
    items.extend(plan_prs)
    items.extend(_proposals(inputs))
    items.extend(_releases(inputs))
    architecture_open = {item.milestone for item in arch_prs if item.milestone is not None}
    plan_open = {item.milestone for item in plan_prs if item.milestone is not None}
    items.extend(_next_milestone(inputs, architecture_open, plan_open, warnings))
    return LeadSection(
        login=inputs.login,
        threshold=inputs.config.planning.next_milestone_threshold,
        items=tuple(items),
    )


def _escalations(inputs: LeadInputs) -> list[LeadItem]:
    tasks = list(inputs.conflicts)
    if not tasks:
        return []
    listed = ", ".join(f"#{t.issue} {t.id}" for t in tasks)
    return [
        LeadItem(
            kind=ESCALATIONS,
            milestone=None,
            owner=None,
            summary=(
                f"{len(tasks)} task(s) blocked by a conflict: {listed}; decide who resolves each"
            ),
            command=None,
            details={
                "count": len(tasks),
                "tasks": [
                    {"issue": t.issue, "id": t.id, "title": t.title, "url": t.url} for t in tasks
                ],
            },
        )
    ]


def _releases(inputs: LeadInputs) -> list[LeadItem]:
    """Milestones ``forge release`` would accept: every counted task done, no open
    ``forge:task`` issue at all (a broken block or an open proposal also stops a release),
    and the GitHub milestone still open."""
    items: list[LeadItem] = []
    for milestone in sorted(inputs.progress, key=natural_key):
        progress = inputs.progress[milestone]
        if progress.total <= 0 or progress.done != progress.total:
            continue
        if milestone not in inputs.open_milestones:
            continue
        if milestone in inputs.open_task_milestones:
            continue
        items.append(
            LeadItem(
                kind=RELEASE,
                milestone=milestone,
                owner=_owner(inputs.roadmap, milestone),
                summary=(
                    f"{milestone} has every task closed ({progress.done}/{progress.total}): "
                    "release it"
                ),
                command=f"/forge-release {milestone}",
                details={"done": progress.done, "total": progress.total},
            )
        )
    return items


def _pull_items(inputs: LeadInputs, pattern: re.Pattern[str], kind: str) -> list[LeadItem]:
    """One item per open pull request whose title matches ``pattern`` (group 1: the
    milestone, or ``roadmap`` for a roadmap plan, which has no milestone)."""
    items: list[LeadItem] = []
    for pr in sorted(inputs.pulls, key=lambda p: p.number):
        if pr.state != "open":
            continue
        match = pattern.match(pr.title)
        if match is None:
            continue
        target = match.group(1)
        milestone = None if target == ROADMAP_PLAN else target
        draft = " (draft)" if pr.draft else ""
        items.append(
            LeadItem(
                kind=kind,
                milestone=milestone,
                owner=None if milestone is None else _owner(inputs.roadmap, milestone),
                summary=f"PR #{pr.number} `{pr.title}` is open{draft}: review and merge it",
                command=None,
                details={"pr": pr.number, "title": pr.title, "url": pr.url, "draft": pr.draft},
            )
        )
    return items


def _proposals(inputs: LeadInputs) -> list[LeadItem]:
    """One item per GitHub milestone (natural order), then one for proposals without one."""
    groups: dict[str, list[ProposalLike]] = {}
    loose: list[ProposalLike] = []
    for proposal in inputs.proposals:
        if proposal.milestone is None:
            loose.append(proposal)
        else:
            groups.setdefault(proposal.milestone, []).append(proposal)
    items: list[LeadItem] = []
    for milestone in sorted(groups, key=natural_key):
        items.append(
            _proposals_item(
                groups[milestone],
                milestone=milestone,
                owner=_owner(inputs.roadmap, milestone),
                where=f"for {milestone}",
                command=f"/forge-plan {milestone} --update",
            )
        )
    if loose:
        items.append(
            _proposals_item(
                loose, milestone=None, owner=None, where="with no milestone", command=None
            )
        )
    return items


def _proposals_item(
    proposals: Sequence[ProposalLike],
    *,
    milestone: str | None,
    owner: str | None,
    where: str,
    command: str | None,
) -> LeadItem:
    listed = ", ".join(f"#{p.issue}" for p in proposals)
    return LeadItem(
        kind=PROPOSALS,
        milestone=milestone,
        owner=owner,
        summary=f"{len(proposals)} proposal(s) waiting {where}: {listed}",
        command=command,
        details={
            "count": len(proposals),
            "issues": [
                {"issue": p.issue, "title": p.title, "task": p.task, "url": p.url}
                for p in proposals
            ],
        },
    )


# --------------------------------------------------------------------------- next milestone


def _next_milestone(
    inputs: LeadInputs,
    architecture_open: Collection[str],
    plan_open: Collection[str],
    warnings: list[str],
) -> list[LeadItem]:
    """The chain of the one milestone to prepare, or nothing.

    N is the first roadmap milestone that is not planned. Nothing is shown when a later
    roadmap milestone is planned (N was skipped on purpose), when a ``plan: N`` pull request
    is open (it stands for the chain), or when N is not the first roadmap entry and the
    previous entry has not reached the threshold.
    """
    roadmap = inputs.roadmap
    if roadmap is None:
        return []
    entries = roadmap.milestones
    index = next((i for i, e in enumerate(entries) if e.id not in inputs.planned_milestones), None)
    if index is None:
        return []
    if any(e.id in inputs.planned_milestones for e in entries[index + 1 :]):
        return []
    target = entries[index]
    if target.id in plan_open:
        return []
    if index == 0:
        plan = _plan_first(target.id, target.lead)
    else:
        previous = entries[index - 1]
        progress = inputs.progress.get(previous.id)
        threshold = inputs.config.planning.next_milestone_threshold
        if progress is None or progress.total <= 0 or progress.ratio < threshold:
            return []
        plan = _plan_after(target.id, target.lead, previous.id, progress)
    items: list[LeadItem] = []
    spec_item = _spec_item(inputs, target.id, target.specs, target.lead)
    if spec_item is not None:
        items.append(spec_item)
    if target.id not in architecture_open:
        arch_item = _architecture_item(inputs, target.id, target.lead, warnings)
        if arch_item is not None:
            items.append(arch_item)
    items.append(plan)
    return items


def _plan_first(milestone: str, owner: str | None) -> LeadItem:
    return LeadItem(
        kind=PLAN_NEXT,
        milestone=milestone,
        owner=owner,
        summary=f"{milestone} is the first milestone: time to plan it",
        command=f"/forge-plan {milestone}",
        details={"after": None, "done": None, "total": None, "progress": None},
    )


def _plan_after(
    milestone: str, owner: str | None, after: str, progress: MilestoneProgress
) -> LeadItem:
    percent = progress.done * 100 // progress.total
    return LeadItem(
        kind=PLAN_NEXT,
        milestone=milestone,
        owner=owner,
        summary=(
            f"{after} is {percent}% done ({progress.done}/{progress.total}): "
            f"time to plan {milestone}"
        ),
        command=f"/forge-plan {milestone}",
        details={
            "after": after,
            "done": progress.done,
            "total": progress.total,
            "progress": round(progress.ratio, 2),
        },
    )


def _spec_item(
    inputs: LeadInputs, milestone: str, specs: Sequence[str], owner: str | None
) -> LeadItem | None:
    entries: list[dict[str, Any]] = []
    labels: list[str] = []
    for path in specs:
        if not (inputs.repo_root / path).is_file():
            entries.append({"path": path, "status": None, "open_questions": 0, "missing": True})
            labels.append(f"{path} (missing)")
            continue
        try:
            spec = load_spec(inputs.repo_root, path)
        except ConfigError as exc:
            entries.append(
                {
                    "path": path,
                    "status": None,
                    "open_questions": 0,
                    "missing": False,
                    "problem": exc.message,
                }
            )
            labels.append(f"{path} (cannot be read)")
            continue
        if spec.is_ready:
            continue
        unresolved = len(spec.unresolved)
        entries.append(
            {"path": path, "status": spec.status, "open_questions": unresolved, "missing": False}
        )
        reasons: list[str] = []
        if spec.status != "ready":
            reasons.append(spec.status)
        if unresolved:
            reasons.append(_plural(unresolved, "open question"))
        labels.append(f"{path} ({', '.join(reasons)})")
    if not entries:
        return None
    return LeadItem(
        kind=SPEC_NOT_READY,
        milestone=milestone,
        owner=owner,
        summary=f"{milestone} specs are not ready: {', '.join(labels)}",
        command=None,
        details={"specs": entries},
    )


def _architecture_item(
    inputs: LeadInputs, milestone: str, owner: str | None, warnings: list[str]
) -> LeadItem | None:
    file = architecture_path(milestone).as_posix()
    if not (inputs.repo_root / file).is_file():
        if inputs.config.planning.architecture != "required":
            return None
        return LeadItem(
            kind=ARCHITECTURE_MISSING,
            milestone=milestone,
            owner=owner,
            summary=f"{milestone} has no architecture yet",
            command=f"/forge-architect {milestone}",
            details={"file": file},
        )
    try:
        architecture = load_architecture(inputs.repo_root, milestone)
    except ConfigError as exc:
        return LeadItem(
            kind=ARCHITECTURE_INVALID,
            milestone=milestone,
            owner=owner,
            summary=f"{file} cannot be read: {exc.message}",
            command=f"forge arch validate {milestone}",
            details={"file": file, "problem": exc.message},
        )
    if architecture.status != "ready":
        unresolved = len(architecture.unresolved)
        suffix = f" ({_plural(unresolved, 'open question')})" if unresolved else ""
        return LeadItem(
            kind=ARCHITECTURE_DRAFT,
            milestone=milestone,
            owner=owner,
            summary=f"{milestone} architecture is still a draft{suffix}",
            command=f"/forge-architect {milestone}",
            details={"file": file, "open_questions": unresolved},
        )
    return _drift_item(inputs, milestone, file, owner, warnings)


def _drift_item(
    inputs: LeadInputs, milestone: str, file: str, owner: str | None, warnings: list[str]
) -> LeadItem | None:
    if inputs.zones is None:
        warnings.append(
            f"architecture drift of {milestone} not computed: no valid .forge/zones.yml"
        )
        return None
    try:
        drift = architecture_drift(
            inputs.git, inputs.repo_root, inputs.zones, milestone, inputs.default_sha
        )
    except GitError as exc:
        warnings.append(f"architecture drift of {milestone} not computed: {exc.message}")
        return None
    if drift.problem is not None:
        warnings.append(f"architecture drift of {milestone} not computed: {drift.problem}")
        return None
    if not drift.stale:
        return None
    names = ", ".join(c.id for c in drift.components)
    return LeadItem(
        kind=ARCHITECTURE_DRIFT,
        milestone=milestone,
        owner=owner,
        summary=(
            f"{milestone} architecture may be outdated: {names} changed in "
            f"{drift.commits} commit(s) since it was written"
        ),
        command=f"/forge-architect {milestone} --update",
        details={
            "file": file,
            "commits": drift.commits,
            "components": [{"id": c.id, "commits": c.commits} for c in drift.components],
        },
    )


__all__ = [
    "ARCH_PR_RE",
    "KINDS",
    "LEAD_SECTION",
    "PLAN_PR_RE",
    "LeadInputs",
    "LeadItem",
    "LeadSection",
    "MilestoneProgress",
    "ProposalLike",
    "TaskLike",
    "build_lead_section",
    "is_lead_login",
]
