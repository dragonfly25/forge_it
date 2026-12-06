"""Tests for forge.core.stack: stack base, fork point and the stacked PR marker (ADR 0025)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from forge.core.git import Git
from forge.core.github import Issue
from forge.core.refresh import TaskRecord
from forge.core.stack import (
    NotStackable,
    StackBase,
    StackDep,
    fork_point,
    is_stacked_branch,
    stack_base,
    stacked_note,
    stacked_on,
    strip_stacked_note,
)
from forge.core.tasks import TRAILER_TASK, Size, TaskMetadata, TaskType
from forge.core.tiers import Tier
from support.scenarios import T0, claim_of

if TYPE_CHECKING:
    from conftest import GitWorld


def _meta(task_id: str, deps: Sequence[str] = ()) -> TaskMetadata:
    return TaskMetadata(
        id=task_id,
        spec="s.md",
        covers=(),
        depends_on=tuple(deps),
        zones=("api",),
        size=Size.S,
        tier=Tier.STANDARD,
        type=TaskType.IMPL,
        done_when=("x",),
    )


def _record(number: int, task_id: str, *, closed: bool = False) -> TaskRecord:
    issue = Issue(
        number=number,
        title=task_id,
        body="",
        state="closed" if closed else "open",
        state_reason=None,
        labels=(),
        assignees=(),
        milestone=None,
        author="lead",
        url="",
        created_at=T0,
        updated_at=T0,
        closed_at=None,
    )
    return TaskRecord(issue, _meta(task_id))


# Commits "a" < "b" < "c" on one line; "x" on another line.
_LINE = {("a", "b"), ("a", "c"), ("b", "c")}


def _is_ancestor(a: str, b: str) -> bool:
    return a == b or (a, b) in _LINE


RECORDS = {
    "M1-T01": _record(1, "M1-T01"),
    "M1-T02": _record(2, "M1-T02"),
    "M1-T03": _record(3, "M1-T03"),
    "M1-T04": _record(4, "M1-T04"),
    "M1-T05": _record(5, "M1-T05", closed=True),
}
HEADS = frozenset({"task/1", "task/2", "task/3", "task/4"})
TIPS = {1: "a", 2: "b", 3: "c", 4: "x"}


def _base(deps: Sequence[str], **kwargs: object) -> StackBase | NotStackable | None:
    args: dict[str, object] = {
        "records_by_id": RECORDS,
        "open_heads": HEADS,
        "tips": TIPS,
        "is_ancestor": _is_ancestor,
    }
    args.update(kwargs)
    return stack_base(_meta("M1-T09", deps), **args)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- stack_base


def test_no_open_dependency_is_not_stacked() -> None:
    assert _base(()) is None
    assert _base(["M1-T05"]) is None  # closed


def test_unknown_dependency_is_not_stackable() -> None:
    found = _base(["M1-T01", "M1-T77"])
    assert isinstance(found, NotStackable)
    assert found.detail == "dependency M1-T77 is unknown"


def test_dependency_without_open_pull_request_is_not_in_review() -> None:
    found = _base(["M1-T01", "M1-T02"], open_heads=frozenset({"task/1"}))
    assert isinstance(found, NotStackable)
    assert found.detail == "dependencies not in review: M1-T02 (#2)"
    assert found.deps == (StackDep(1, "M1-T01"), StackDep(2, "M1-T02"))


def test_dependency_branch_not_fetched_is_not_in_review() -> None:
    found = _base(["M1-T02"], tips={1: "a"})
    assert isinstance(found, NotStackable)
    assert "M1-T02 (#2)" in found.detail and "not in review" in found.detail


def test_linear_chain_picks_the_tip_that_contains_the_others() -> None:
    for deps in (["M1-T01", "M1-T02", "M1-T03"], ["M1-T03", "M1-T01", "M1-T02"]):
        found = _base(deps)
        assert isinstance(found, StackBase)
        assert (found.issue, found.task_id, found.tip, found.branch) == (3, "M1-T03", "c", "task/3")
        assert [d.issue for d in found.deps] == [1, 2, 3]
    # a closed dependency is left out of deps
    found = _base(["M1-T05", "M1-T01"])
    assert isinstance(found, StackBase)
    assert found.deps == (StackDep(1, "M1-T01"),) and found.tip == "a"


def test_diverged_tips_are_not_stackable() -> None:
    found = _base(["M1-T02", "M1-T04"])
    assert isinstance(found, NotStackable)
    assert "separate branches" in found.detail
    assert "M1-T02 (#2)" in found.detail and "M1-T04 (#4)" in found.detail
    assert [d.issue for d in found.deps] == [2, 4]


def test_stack_dep_data() -> None:
    assert StackDep(3, "M1-T03").to_data() == {"issue": 3, "id": "M1-T03"}
    base = StackBase(3, "M1-T03", "c", (StackDep(3, "M1-T03"),))
    assert base.to_data() == {"issue": 3, "id": "M1-T03", "branch": "task/3"}


# --------------------------------------------------------------------------- fork_point


def _event(git: Git, parent: str, trailers: dict[str, str], message: str) -> str:
    return git.commit_tree(git.tree_of(parent), [parent], message, trailers, date=T0)


def _work(git_world: GitWorld, git: Git, parent: str, path: str, task: str) -> str:
    git.run("checkout", "--quiet", "--detach", parent)
    git_world.commit_file(git, path, f"{path}\n", f"feat: {path}\n\n{TRAILER_TASK}: {task}")
    sha = git.rev_parse("HEAD")
    assert sha is not None
    return sha


def test_fork_point_of_a_plain_and_a_stacked_task(git_world: GitWorld) -> None:
    git = git_world.clone("alice")
    main = git_world.initial_sha
    # the dependency: claim on main, then work
    dep_claim = _event(git, main, claim_of("M1-T01", "bob"), "forge: claim M1-T01")
    dep_tip = _work(git_world, git, dep_claim, "src/api/a.py", "M1-T01")
    # main moves on after the dependency branched off
    git.run("checkout", "--quiet", "main")
    newer_main = git_world.commit_file(git, "docs/x.md", "x\n", "docs: x")
    # a plain task: its fork point is its merge-base with main
    assert fork_point(git, "main", dep_tip, "M1-T01") == main
    # without any commit of the task, the merge-base
    assert fork_point(git, "main", dep_tip, "M1-T99") == main
    # a stacked task: claimed on the dependency's tip, then work
    claim = _event(git, dep_tip, claim_of("M1-T02", "alice"), "forge: claim M1-T02")
    tip = _work(git_world, git, claim, "src/api/b.py", "M1-T02")
    assert fork_point(git, "main", tip, "M1-T02") == dep_tip
    assert fork_point(git, newer_main, tip, "M1-T02") == dep_tip
    # the dependency's own fork point is still main
    assert fork_point(git, "main", tip, "M1-T01") == main
    # stacked: the fork point is not on main; never for a task built on main
    assert is_stacked_branch(git, "main", tip, "M1-T02")
    assert not is_stacked_branch(git, "main", dep_tip, "M1-T01")
    assert not is_stacked_branch(git, "main", dep_tip, "M1-T99")
    # once the dependency is merged into main with a merge commit, it is not stacked any more
    git.run("checkout", "--quiet", "main")
    git.run("merge", "--quiet", "--no-ff", "-m", "merge M1-T01", dep_tip)
    assert not is_stacked_branch(git, "main", tip, "M1-T02")


# --------------------------------------------------------------------------- marker


def test_marker_round_trip() -> None:
    body = "Closes #7\n\n## Summary\nThe thing.\n"
    note = stacked_note(3, "M1-T03", 12)
    stacked = note + "\n" + body
    assert stacked_on(stacked) == 3
    assert "pull request #12" in note
    assert strip_stacked_note(stacked) == body
    assert stacked_on(strip_stacked_note(stacked)) is None
    assert "its pull request" in stacked_note(3, "M1-T03", None)


def test_marker_absent() -> None:
    assert stacked_on(None) is None
    assert stacked_on("") is None
    assert stacked_on("<!-- forge:stacked-on #0 -->") is None
    assert strip_stacked_note("plain body\n") == "plain body\n"
