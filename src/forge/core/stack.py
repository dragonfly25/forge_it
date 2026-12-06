"""Stacked work: building a task on dependencies that are still in review (ADR 0025).

A task is *stacked* while at least one of its ``depends_on`` tasks is not closed. It can be
claimed (``forge next --stack``) when every such dependency is in review (an open pull
request from ``task/<dep>``, its branch fetched) and their branch tips are ordered by
ancestry: the tip that contains all the others is the **stack base**.

This module holds the shared, mostly pure pieces:

- :func:`stack_base` decides whether a task's open dependencies can be stacked on, and on what;
- :func:`fork_point` finds where a task's own commits start on its branch, and
  :func:`is_stacked_branch` whether the branch is stacked at all (the fork point is not on
  the default branch);
- :func:`branch_stack` combines both for an existing branch (sync, ``forge task show``);
- the pull-request marker of a stacked PR (:func:`stacked_note`, :func:`stacked_on`,
  :func:`strip_stacked_note`).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, replace

from forge.core.git import Git
from forge.core.github import GitHubClient
from forge.core.refresh import TaskRecord
from forge.core.tasks import TRAILER_TASK, TaskMetadata

STACKED_MARKER_RE = re.compile(r"<!-- forge:stacked-on #([1-9][0-9]*) -->")


@dataclass(frozen=True)
class StackDep:
    """A dependency that is not closed: its issue number and task id."""

    issue: int
    task_id: str

    def to_data(self) -> dict[str, object]:
        """JSON form."""
        return {"issue": self.issue, "id": self.task_id}


@dataclass(frozen=True)
class StackBase:
    """Where a stacked task builds: the dependency whose branch tip contains the others.

    ``issue``/``task_id`` name that dependency, ``tip`` is its ``origin/task/<issue>`` sha and
    ``deps`` lists every dependency that is not closed (sorted by issue number).
    """

    issue: int
    task_id: str
    tip: str
    deps: tuple[StackDep, ...]

    @property
    def branch(self) -> str:
        """The base task branch name (``task/<issue>``)."""
        return TaskMetadata.branch_name(self.issue)

    def to_data(self) -> dict[str, object]:
        """JSON form (``stack_base`` of a claim and of the task context)."""
        return {"issue": self.issue, "id": self.task_id, "branch": self.branch}


@dataclass(frozen=True)
class NotStackable:
    """A task with open dependencies that cannot be stacked, and why (a human detail)."""

    detail: str
    deps: tuple[StackDep, ...] = ()


def stack_base(
    meta: TaskMetadata,
    *,
    records_by_id: Mapping[str, TaskRecord],
    open_heads: Collection[str],
    tips: Mapping[int, str],
    is_ancestor: Callable[[str, str], bool],
) -> StackBase | NotStackable | None:
    """Return the stack base of ``meta``, why it has none, or ``None`` when not stacked.

    ``records_by_id`` maps task ids to their record (the lowest issue number on a duplicate
    id), ``open_heads`` holds the head branches of open pull requests, ``tips`` the fetched
    ``origin/task/<n>`` tips by issue number, and ``is_ancestor(a, b)`` tells whether commit
    ``a`` is an ancestor of (or equal to) ``b``.

    ``None`` means every dependency is closed. A dependency id that is unknown, a dependency
    with no open pull request or no fetched branch, or dependency tips on separate branches
    give :class:`NotStackable`.
    """
    open_deps: list[StackDep] = []
    for dep_id in meta.depends_on:
        record = records_by_id.get(dep_id)
        if record is None:
            return NotStackable(f"dependency {dep_id} is unknown")
        if record.issue.state == "closed":
            continue
        open_deps.append(StackDep(record.issue.number, dep_id))
    if not open_deps:
        return None
    deps = tuple(sorted(set(open_deps), key=lambda d: d.issue))
    not_in_review = [
        d
        for d in deps
        if TaskMetadata.branch_name(d.issue) not in open_heads or d.issue not in tips
    ]
    if not_in_review:
        names = ", ".join(f"{d.task_id} (#{d.issue})" for d in not_in_review)
        return NotStackable(f"dependencies not in review: {names}", deps)
    base = deps[0]
    for dep in deps[1:]:
        if is_ancestor(tips[base.issue], tips[dep.issue]):
            base = dep
        elif not is_ancestor(tips[dep.issue], tips[base.issue]):
            return NotStackable(
                f"dependencies in review are on separate branches: {base.task_id} "
                f"(#{base.issue}) and {dep.task_id} (#{dep.issue})",
                deps,
            )
    return StackBase(base.issue, base.task_id, tips[base.issue], deps)


def fork_point(git: Git, default_ref: str, head: str, task_id: str) -> str:
    """Return the commit the task's own commits start from on ``head``.

    That is the parent of the oldest commit between the merge base of ``default_ref`` and
    ``head`` and ``head`` (first parents only) whose ``Forge-Task`` trailer is ``task_id``.
    Without such a commit, the merge base itself. For a task that was never stacked the two
    are the same commit.
    """
    base = git.merge_base(default_ref, head)
    commits = git.commits(f"{base}..{head}", first_parent=True)  # newest first
    oldest = None
    for commit in commits:
        if commit.trailers.get(TRAILER_TASK) == task_id:
            oldest = commit
    if oldest is None:
        return base
    parent = git.rev_parse(f"{oldest.sha}^")
    return base if parent is None else parent


def is_stacked_branch(git: Git, default_ref: str, head: str, task_id: str) -> bool:
    """True when the branch at ``head`` is built on another branch's commits (ADR 0025).

    That is when its fork point (:func:`fork_point`) is not an ancestor of ``default_ref``:
    the commits below the task's own commits are not on the default branch. A task that was
    never stacked forks at its merge base with the default branch, so it is never stacked,
    whatever the state of its dependencies (one reopened after a merge, say). A stacked task
    whose base dependency was merged with a merge commit is not stacked any more either.
    """
    return not git.is_ancestor(fork_point(git, default_ref, head, task_id), default_ref)


def remote_task_tips(git: Git, remote: str = "origin") -> dict[int, str]:
    """The fetched ``refs/remotes/<remote>/task/<n>`` tips by issue number."""
    prefix = f"refs/remotes/{remote}/task/"
    tips: dict[int, str] = {}
    for ref, sha in git.list_refs(prefix.rstrip("/")).items():
        name = ref[len(prefix) :] if ref.startswith(prefix) else ""
        if name.isdigit() and not name.startswith("0"):
            tips[int(name)] = sha
    return tips


def branch_stack(
    git: Git,
    github: GitHubClient,
    meta: TaskMetadata,
    head: str,
    records_by_id: Mapping[str, TaskRecord],
    *,
    default_branch: str,
    remote: str = "origin",
) -> StackBase | NotStackable | None:
    """What the task branch at ``head`` is stacked on; the remote refs must have been fetched.

    ``None`` when the branch is not stacked (:func:`is_stacked_branch`), or when every
    dependency known to ``records_by_id`` is closed. Otherwise :func:`stack_base` over the
    open pull requests and the fetched task branches: a :class:`StackBase`, or
    :class:`NotStackable` when an open dependency is not in review any more or the
    dependencies are on separate branches. Dependency ids missing from ``records_by_id`` are
    left out. GitHub is read (open pull requests) only for a stacked branch.
    """
    known = tuple(d for d in meta.depends_on if d in records_by_id)
    if not known:
        return None
    default_ref = f"refs/remotes/{remote}/{default_branch}"
    if not is_stacked_branch(git, default_ref, head, meta.id):
        return None
    return stack_base(
        replace(meta, depends_on=known),
        records_by_id=records_by_id,
        open_heads={pr.head for pr in github.list_pulls(state="open")},
        tips=remote_task_tips(git, remote),
        is_ancestor=git.is_ancestor,
    )


# --------------------------------------------------------------------------- PR marker


def stacked_note(base_issue: int, base_task: str, base_pr: int | None) -> str:
    """The marker line and sentence that ship puts at the top of a stacked PR body."""
    pr = f"pull request #{base_pr}" if base_pr is not None else "its pull request"
    return (
        f"<!-- forge:stacked-on #{base_issue} -->\n"
        f"> **Stacked** on {base_task} (#{base_issue}): this draft builds on {pr}, which is "
        "still in review. Forge retargets it to the default branch and marks it ready for "
        "review once that pull request is merged (`forge sync`, then `forge ship`).\n"
    )


def stacked_on(body: str | None) -> int | None:
    """The issue number named by the stacked marker in a PR body, or ``None``."""
    if not body:
        return None
    match = STACKED_MARKER_RE.search(body)
    return None if match is None else int(match.group(1))


def strip_stacked_note(body: str) -> str:
    """Remove the stacked marker line and the sentence that follows it from a PR body."""
    lines = body.splitlines(keepends=True)
    out: list[str] = []
    skip_quote = False
    for line in lines:
        if STACKED_MARKER_RE.search(line):
            skip_quote = True
            continue
        if skip_quote and line.startswith("> **Stacked** on "):
            skip_quote = False
            continue
        skip_quote = False
        out.append(line)
    return "".join(out).lstrip("\n")
