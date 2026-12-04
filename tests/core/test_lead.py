"""Tests for forge.core.lead: the Lead section of ``forge status``.

The builder is fed plain inputs; spec and architecture files are read from the working tree of
a real clone ("lead"), and architecture drift is measured on its real git history.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from forge.core.config import ForgeConfig, parse_config
from forge.core.git import Git
from forge.core.github import PullRequest
from forge.core.lead import (
    ARCH_PR_RE,
    KINDS,
    PROPOSALS_COMMAND,
    LeadInputs,
    LeadSection,
    MilestoneProgress,
    build_lead_section,
    is_lead_login,
)
from forge.core.plan import Roadmap, parse_roadmap
from forge.core.report import Proposal, TaskRef
from forge.core.team import Team, parse_team
from forge.core.validate import Fields
from forge.core.zones import parse_zones

if TYPE_CHECKING:
    from conftest import GitWorld

ZONES = parse_zones(
    {
        "zones": {
            "api": {"paths": ["src/api/**"]},
            "db": {"paths": ["src/db/**"]},
            "web": {"paths": ["src/web/**"]},
            "contracts": {"paths": ["contracts/**"], "contract": True},
        }
    },
    ".forge/zones.yml",
)

SPEC_READY = "---\nmilestone: M2\nstatus: ready\n---\n# Pay\n\n## Open questions\n- RESOLVED: x\n"
SPEC_DRAFT = "---\nmilestone: M2\nstatus: draft\n---\n# Cart\n"
SPEC_QUESTIONS = (
    "---\nmilestone: M2\nstatus: ready\n---\n# Pay\n\n## Open questions\n- Which currency?\n"
    "- Which provider?\n- RESOLVED: refunds\n"
)
SPEC_BROKEN = "no frontmatter here\n"

ARCH_BODY = """\
# M2 architecture

## Context
c
## Components
c
## Interfaces
i
## Data model
none
## Decisions
none
## Risks
none
## Open questions
"""


def arch(status: str = "ready", questions: Sequence[str] = ()) -> str:
    """``docs/architecture/M2.md`` with components api (zone api) and store (zone db)."""
    head = f"""\
---
milestone: M2
status: {status}
specs: [specs/m2/pay.md]
components:
  - id: api
    zones: [api, contracts]
    summary: The API
  - id: store
    zones: [db]
    summary: Storage
  - id: web
    zones: [web]
    summary: The web app
interfaces: []
---
"""
    return head + ARCH_BODY + "".join(f"- {q}\n" for q in questions)


ARCH_FILE = "docs/architecture/M2.md"


def make_team(*members: tuple[str, Sequence[str]]) -> Team:
    data = {"members": [{"github": login, "roles": list(roles)} for login, roles in members]}
    return parse_team(Fields(data, ".forge/team.yml"))


def make_roadmap(*entries: tuple[str, str | None, Sequence[str]]) -> Roadmap:
    """Roadmap entries as ``(id, lead, specs)``."""
    milestones: list[dict[str, Any]] = []
    for mid, lead, specs in entries:
        item: dict[str, Any] = {"id": mid, "title": f"Milestone {mid}", "specs": list(specs)}
        if lead is not None:
            item["lead"] = lead
        milestones.append(item)
    return parse_roadmap({"milestones": milestones}, Path("plans/roadmap.yml"))


def make_config(**planning: Any) -> ForgeConfig:
    data: dict[str, Any] = {
        "forge_version": ">=0.1",
        "project": {"name": "shop", "default_branch": "main"},
        "github": {"repo": "acme/shop"},
    }
    if planning:
        data["planning"] = planning
    return parse_config(Fields(data, "config.yml"))


def pull(number: int, title: str, *, draft: bool = False, state: str = "open") -> PullRequest:
    return PullRequest(
        number=number,
        title=title,
        body="",
        head=f"arch/{number}",
        head_sha="0" * 40,
        base="main",
        state=state,  # type: ignore[arg-type]
        merged=False,
        merged_at=None,
        mergeable=None,
        draft=draft,
        author="bob",
        labels=(),
        assignees=(),
        requested_reviewers=(),
        url=f"https://github.com/acme/shop/pull/{number}",
    )


def proposal(issue: int, title: str = "Idea", task: str | None = None) -> Proposal:
    return Proposal(issue, title, "bob", f"https://x/issues/{issue}", task, task is not None)


def conflict(issue: int, task_id: str) -> TaskRef:
    return TaskRef(issue, task_id, f"[{task_id}] t", "M1", "ready", ("db",), f"https://x/{issue}")


class Repo:
    """The lead's clone: files are read from its working tree, drift from its history."""

    def __init__(self, git_world: GitWorld) -> None:
        self.world = git_world
        self.git: Git = git_world.clone("lead")
        self.root = self.git.cwd

    def write(self, files: dict[str, str]) -> None:
        for rel, content in files.items():
            target = self.root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)

    def commit(self, files: dict[str, str], message: str = "feat: change") -> str:
        self.write(files)
        self.git.add(list(files))
        sha = self.git.commit(message)
        self.world.push(self.git, "main")
        return sha

    def default_sha(self) -> str:
        sha = self.git.rev_parse("HEAD")
        assert sha is not None
        return sha


@pytest.fixture
def repo(git_world: GitWorld) -> Repo:
    return Repo(git_world)


LEAD_TEAM = make_team(("anna", ["dev", "lead"]), ("bob", ["dev"]))


def inputs(repo: Repo, **overrides: Any) -> LeadInputs:
    base = LeadInputs(
        login="anna",
        team=LEAD_TEAM,
        roadmap=None,
        config=make_config(),
        progress={},
        milestones_with_tasks=set(),
        open_milestones=set(),
        pulls=(),
        proposals=(),
        conflicts=(),
        repo_root=repo.root,
        git=repo.git,
        zones=ZONES,
        default_sha=repo.default_sha(),
    )
    return replace(base, **overrides)


def build(repo: Repo, warnings: list[str] | None = None, **overrides: Any) -> LeadSection:
    section = build_lead_section(inputs(repo, **overrides), [] if warnings is None else warnings)
    assert section is not None
    return section


def kinds(section: LeadSection) -> list[str]:
    return [item.kind for item in section.items]


def item(section: LeadSection, kind: str) -> dict[str, Any]:
    (found,) = [i.to_data() for i in section.items if i.kind == kind]
    return found


# The chain M1 (15/20 = 75%) -> M2 (not planned yet).
CHAIN: dict[str, Any] = {
    "roadmap": make_roadmap(("M1", "anna", []), ("M2", "carol", ["specs/m2/pay.md"])),
    "progress": {"M1": MilestoneProgress(15, 20)},
    "milestones_with_tasks": {"M1"},
    "open_milestones": {"M1"},
}


# --------------------------------------------------------------------------- who is a lead


def test_team_lead_is_a_lead() -> None:
    assert is_lead_login("anna", LEAD_TEAM, None)
    assert not is_lead_login("bob", LEAD_TEAM, None)
    assert not is_lead_login("zed", LEAD_TEAM, None)


def test_roadmap_lead_is_a_lead_case_insensitively() -> None:
    roadmap = make_roadmap(("M1", None, []), ("M2", "Carol", []))
    assert is_lead_login("carol", None, roadmap)
    assert is_lead_login("CAROL", LEAD_TEAM, roadmap)
    assert is_lead_login("ANNA", LEAD_TEAM, None)
    assert not is_lead_login("bob", LEAD_TEAM, roadmap)


def test_no_team_and_no_roadmap_means_no_lead() -> None:
    assert not is_lead_login("anna", None, None)


def test_non_lead_gets_no_section(repo: Repo) -> None:
    assert build_lead_section(inputs(repo, login="bob", **CHAIN), []) is None
    assert build_lead_section(inputs(repo, team=None), []) is None


def test_roadmap_only_lead_gets_the_section(repo: Repo) -> None:
    section = build(repo, login="carol", team=None, **CHAIN)
    assert section.login == "carol"
    assert kinds(section) == ["spec_not_ready", "plan_next"]


def test_lead_with_nothing_waiting_has_no_items(repo: Repo) -> None:
    section = build(repo)
    assert section.items == ()
    assert section.to_data() == {"login": "anna", "threshold": 0.7, "items": []}


# --------------------------------------------------------------------------- escalations


def test_escalations_is_one_item(repo: Repo) -> None:
    section = build(repo, conflicts=(conflict(12, "M1-T03"), conflict(15, "M1-T07")))
    assert item(section, "escalations") == {
        "kind": "escalations",
        "milestone": None,
        "owner": None,
        "summary": "2 task(s) blocked by a conflict: #12 M1-T03, #15 M1-T07; "
        "decide who resolves each",
        "command": None,
        "details": {
            "count": 2,
            "tasks": [
                {"issue": 12, "id": "M1-T03", "title": "[M1-T03] t", "url": "https://x/12"},
                {"issue": 15, "id": "M1-T07", "title": "[M1-T07] t", "url": "https://x/15"},
            ],
        },
    }


# --------------------------------------------------------------------------- release


def test_release_while_the_github_milestone_is_open(repo: Repo) -> None:
    roadmap = make_roadmap(("M1", "carol", []))
    progress = {
        "M1": MilestoneProgress(20, 20),
        "M2": MilestoneProgress(3, 3),
        "M3": MilestoneProgress(2, 3),
    }
    section = build(repo, roadmap=roadmap, progress=progress, open_milestones={"M1", "M3"})
    assert kinds(section) == ["release"]  # M2 is closed on GitHub, M3 is not done
    assert item(section, "release") == {
        "kind": "release",
        "milestone": "M1",
        "owner": "carol",
        "summary": "M1 has every task closed (20/20): release it",
        "command": "/forge-release M1",
        "details": {"done": 20, "total": 20},
    }


def test_release_without_roadmap_has_no_owner(repo: Repo) -> None:
    section = build(repo, progress={"M10": MilestoneProgress(1, 1)}, open_milestones={"M10"})
    assert item(section, "release")["owner"] is None


def test_last_roadmap_milestone_done_gives_release_only(repo: Repo) -> None:
    roadmap = make_roadmap(("M1", "anna", []), ("M2", "anna", []))
    section = build(
        repo,
        roadmap=roadmap,
        progress={"M1": MilestoneProgress(4, 4), "M2": MilestoneProgress(5, 5)},
        milestones_with_tasks={"M1", "M2"},
        open_milestones={"M2"},
    )
    assert kinds(section) == ["release"]
    assert item(section, "release")["milestone"] == "M2"


# --------------------------------------------------------------------------- architecture PR


def test_architecture_pr_items(repo: Repo) -> None:
    pulls = (
        pull(31, "arch: M2", draft=True),
        pull(30, "arch: M3 payments"),
        pull(32, "feat: arch: M4"),
        pull(33, "arch: M22x"),
        pull(34, "arch: M5", state="closed"),
    )
    section = build(repo, pulls=pulls, roadmap=make_roadmap(("M3", "dan", [])))
    assert kinds(section) == ["architecture_pr", "architecture_pr"]
    first, second = (i.to_data() for i in section.items)
    assert first == {
        "kind": "architecture_pr",
        "milestone": "M3",
        "owner": "dan",
        "summary": "PR #30 `arch: M3 payments` is open: review and merge it",
        "command": None,
        "details": {
            "pr": 30,
            "title": "arch: M3 payments",
            "url": "https://github.com/acme/shop/pull/30",
            "draft": False,
        },
    }
    assert second["summary"] == "PR #31 `arch: M2` is open (draft): review and merge it"
    assert second["details"]["draft"] is True and second["owner"] is None


def test_arch_pr_title_pattern() -> None:
    assert ARCH_PR_RE.match("arch: M2")
    assert ARCH_PR_RE.match("arch: M12 — payments")
    assert not ARCH_PR_RE.match("arch: M2a")
    assert not ARCH_PR_RE.match("docs: arch: M2")


# --------------------------------------------------------------------------- proposals


def test_proposals_is_one_item(repo: Repo) -> None:
    section = build(repo, proposals=(proposal(40, task="M1-T12"), proposal(41)))
    assert item(section, "proposals") == {
        "kind": "proposals",
        "milestone": None,
        "owner": None,
        "summary": "2 proposal(s) waiting: #40, #41",
        "command": PROPOSALS_COMMAND,
        "details": {
            "count": 2,
            "issues": [
                {"issue": 40, "title": "Idea", "task": "M1-T12", "url": "https://x/issues/40"},
                {"issue": 41, "title": "Idea", "task": None, "url": "https://x/issues/41"},
            ],
        },
    }
    assert PROPOSALS_COMMAND == "/forge-plan <milestone> --update"


# --------------------------------------------------------------------------- next milestone


def test_plan_next_item(repo: Repo) -> None:
    repo.write({"specs/m2/pay.md": SPEC_READY})
    section = build(repo, **CHAIN)
    assert kinds(section) == ["plan_next"]  # optional architecture: missing is fine
    assert item(section, "plan_next") == {
        "kind": "plan_next",
        "milestone": "M2",
        "owner": "carol",
        "summary": "M1 is 75% done (15/20): time to plan M2",
        "command": "/forge-plan M2",
        "details": {"after": "M1", "done": 15, "total": 20, "progress": 0.75},
    }


@pytest.mark.parametrize(
    ("done", "total", "threshold", "chain"),
    [
        (6, 10, None, False),  # 0.6 < 0.7
        (69, 100, None, False),  # just below the default
        (7, 10, None, True),  # exactly at the default
        (14, 20, None, True),
        (4, 10, 0.5, False),
        (5, 10, 0.5, True),  # exactly at a custom threshold
        (9, 10, 1.0, False),
        (10, 10, 1.0, True),
    ],
)
def test_threshold_boundary(
    repo: Repo, done: int, total: int, threshold: float | None, chain: bool
) -> None:
    repo.write({"specs/m2/pay.md": SPEC_READY})
    config = make_config() if threshold is None else make_config(next_milestone_threshold=threshold)
    section = build(
        repo, config=config, **{**CHAIN, "progress": {"M1": MilestoneProgress(done, total)}}
    )
    assert ("plan_next" in kinds(section)) is chain
    assert section.threshold == (0.7 if threshold is None else threshold)


def test_progress_percent_is_floored(repo: Repo) -> None:
    repo.write({"specs/m2/pay.md": SPEC_READY})
    section = build(repo, **{**CHAIN, "progress": {"M1": MilestoneProgress(199, 200)}})
    plan = item(section, "plan_next")
    assert plan["summary"] == "M1 is 99% done (199/200): time to plan M2"
    assert plan["details"]["progress"] == 0.99


def test_next_milestone_with_tasks_gives_no_chain(repo: Repo) -> None:
    section = build(repo, **{**CHAIN, "milestones_with_tasks": {"M1", "M2"}})
    assert section.items == ()


def test_no_roadmap_no_chain_but_other_items(repo: Repo) -> None:
    section = build(
        repo,
        progress={"M1": MilestoneProgress(3, 3)},
        open_milestones={"M1"},
        pulls=(pull(5, "arch: M2"),),
        proposals=(proposal(9),),
        conflicts=(conflict(4, "M1-T01"),),
    )
    assert kinds(section) == ["escalations", "release", "architecture_pr", "proposals"]


def test_milestone_without_counted_tasks_gives_no_chain(repo: Repo) -> None:
    section = build(repo, **{**CHAIN, "progress": {"M1": MilestoneProgress(0, 0)}})
    assert section.items == ()


# --------------------------------------------------------------------------- specs


def test_spec_not_ready_lists_every_problem(repo: Repo) -> None:
    roadmap = make_roadmap(
        ("M1", None, []),
        (
            "M2",
            "carol",
            [
                "specs/m2/pay.md",
                "specs/m2/cart.md",
                "specs/m2/ok.md",
                "specs/m2/gone.md",
                "specs/m2/broken.md",
            ],
        ),
    )
    repo.write(
        {
            "specs/m2/pay.md": SPEC_QUESTIONS,
            "specs/m2/cart.md": SPEC_DRAFT,
            "specs/m2/ok.md": SPEC_READY,
            "specs/m2/broken.md": SPEC_BROKEN,
        }
    )
    section = build(repo, **{**CHAIN, "roadmap": roadmap})
    assert kinds(section) == ["spec_not_ready", "plan_next"]
    spec = item(section, "spec_not_ready")
    assert spec["summary"] == (
        "M2 specs are not ready: specs/m2/pay.md (2 open questions), specs/m2/cart.md (draft), "
        "specs/m2/gone.md (missing), specs/m2/broken.md (cannot be read)"
    )
    assert (spec["milestone"], spec["owner"], spec["command"]) == ("M2", "carol", None)
    entries = spec["details"]["specs"]
    assert entries[:3] == [
        {"path": "specs/m2/pay.md", "status": "ready", "open_questions": 2, "missing": False},
        {"path": "specs/m2/cart.md", "status": "draft", "open_questions": 0, "missing": False},
        {"path": "specs/m2/gone.md", "status": None, "open_questions": 0, "missing": True},
    ]
    broken = entries[3]
    assert (broken["path"], broken["status"], broken["missing"]) == (
        "specs/m2/broken.md",
        None,
        False,
    )
    assert "frontmatter" in broken["problem"]


def test_one_open_question_is_singular(repo: Repo) -> None:
    repo.write({"specs/m2/pay.md": SPEC_QUESTIONS.replace("- Which provider?\n", "")})
    spec = item(build(repo, **CHAIN), "spec_not_ready")
    assert spec["summary"] == "M2 specs are not ready: specs/m2/pay.md (1 open question)"


def test_all_specs_ready_gives_no_spec_item(repo: Repo) -> None:
    repo.write({"specs/m2/pay.md": SPEC_READY})
    assert "spec_not_ready" not in kinds(build(repo, **CHAIN))


# --------------------------------------------------------------------------- architecture


def test_missing_architecture_is_a_chore_only_when_required(repo: Repo) -> None:
    repo.write({"specs/m2/pay.md": SPEC_READY})
    assert kinds(build(repo, **CHAIN)) == ["plan_next"]
    section = build(repo, config=make_config(architecture="required"), **CHAIN)
    assert kinds(section) == ["architecture_missing", "plan_next"]
    assert item(section, "architecture_missing") == {
        "kind": "architecture_missing",
        "milestone": "M2",
        "owner": "carol",
        "summary": "M2 has no architecture yet",
        "command": "/forge-architect M2",
        "details": {"file": ARCH_FILE},
    }


def test_invalid_architecture(repo: Repo) -> None:
    repo.write({"specs/m2/pay.md": SPEC_READY, ARCH_FILE: "---\nstatus: [\n---\n"})
    data = item(build(repo, **CHAIN), "architecture_invalid")
    assert data["command"] == "forge arch validate M2"
    assert data["details"]["file"] == ARCH_FILE
    problem = data["details"]["problem"]
    assert problem and data["summary"] == f"{ARCH_FILE} cannot be read: {problem}"


def test_draft_architecture(repo: Repo) -> None:
    repo.write({"specs/m2/pay.md": SPEC_READY, ARCH_FILE: arch("draft")})
    data = item(build(repo, **CHAIN), "architecture_draft")
    assert data["summary"] == "M2 architecture is still a draft"
    assert data["command"] == "/forge-architect M2"
    assert data["details"] == {"file": ARCH_FILE, "open_questions": 0}

    repo.write({ARCH_FILE: arch("draft", ["Which DB?", "Which cache?", "RESOLVED: x"])})
    data = item(build(repo, **CHAIN), "architecture_draft")
    assert data["summary"] == "M2 architecture is still a draft (2 open questions)"
    assert data["details"]["open_questions"] == 2


def test_ready_architecture_up_to_date_gives_no_item(repo: Repo) -> None:
    repo.commit({"specs/m2/pay.md": SPEC_READY, ARCH_FILE: arch()}, "arch: M2")
    repo.commit({"README.md": "other\n", "contracts/api.yml": "x\n"}, "docs: outside components")
    warnings: list[str] = []
    section = build(repo, warnings, **CHAIN)
    assert kinds(section) == ["plan_next"]
    assert warnings == []


def test_ready_architecture_with_drift(repo: Repo) -> None:
    repo.commit({"specs/m2/pay.md": SPEC_READY, ARCH_FILE: arch()}, "arch: M2")
    repo.commit({"src/api/a.py": "a\n"}, "feat: a")
    repo.commit({"src/api/b.py": "b\n", "src/db/s.sql": "s\n"}, "feat: b")
    repo.commit({"src/db/t.sql": "t\n"}, "feat: t")
    repo.commit({"src/other/x.py": "x\n"}, "feat: outside")
    section = build(repo, **CHAIN)
    assert kinds(section) == ["architecture_drift", "plan_next"]
    assert item(section, "architecture_drift") == {
        "kind": "architecture_drift",
        "milestone": "M2",
        "owner": "carol",
        "summary": "M2 architecture may be outdated: api, store changed in 3 commit(s) "
        "since it was written",
        "command": "/forge-architect M2 --update",
        "details": {
            "file": ARCH_FILE,
            "commits": 3,
            "components": [{"id": "api", "commits": 2}, {"id": "store", "commits": 2}],
        },
    }


def test_drift_without_zones_is_a_warning(repo: Repo) -> None:
    repo.commit({"specs/m2/pay.md": SPEC_READY, ARCH_FILE: arch()}, "arch: M2")
    repo.commit({"src/api/a.py": "a\n"}, "feat: a")
    warnings: list[str] = []
    section = build(repo, warnings, zones=None, **CHAIN)
    assert kinds(section) == ["plan_next"]
    assert warnings == ["architecture drift of M2 not computed: no valid .forge/zones.yml"]


def test_drift_of_an_uncommitted_architecture_is_a_warning(repo: Repo) -> None:
    repo.write({"specs/m2/pay.md": SPEC_READY, ARCH_FILE: arch()})
    warnings: list[str] = []
    section = build(repo, warnings, **CHAIN)
    assert kinds(section) == ["plan_next"]
    assert warnings == [
        "architecture drift of M2 not computed: not committed on the default branch yet"
    ]


def test_open_architecture_pr_suppresses_the_architecture_items(repo: Repo) -> None:
    repo.write({"specs/m2/pay.md": SPEC_DRAFT})
    config = make_config(architecture="required")
    section = build(repo, config=config, pulls=(pull(31, "arch: M2", draft=True),), **CHAIN)
    assert kinds(section) == ["architecture_pr", "spec_not_ready", "plan_next"]
    assert item(section, "architecture_pr")["owner"] == "carol"
    # a PR for another milestone does not
    other = build(repo, config=config, pulls=(pull(32, "arch: M3"),), **CHAIN)
    assert kinds(other) == [
        "architecture_pr",
        "spec_not_ready",
        "architecture_missing",
        "plan_next",
    ]


# --------------------------------------------------------------------------- order


def test_item_order_and_owners(repo: Repo) -> None:
    roadmap = make_roadmap(
        ("M1", "anna", []),
        ("M2", "carol", ["specs/m2/pay.md"]),
        ("M3", None, ["specs/m3/x.md"]),
        ("M4", "dan", []),
    )
    repo.write({"specs/m2/pay.md": SPEC_DRAFT})
    section = build(
        repo,
        config=make_config(architecture="required"),
        roadmap=roadmap,
        progress={"M1": MilestoneProgress(10, 10), "M3": MilestoneProgress(8, 10)},
        milestones_with_tasks={"M1", "M3"},
        open_milestones={"M1", "M3"},
        pulls=(pull(50, "arch: M4"),),
        proposals=(proposal(60),),
        conflicts=(conflict(70, "M1-T02"),),
    )
    got = [(i.kind, i.milestone, i.owner) for i in section.items]
    assert got == [
        ("escalations", None, None),
        ("release", "M1", "anna"),
        ("architecture_pr", "M4", "dan"),
        ("proposals", None, None),
        ("spec_not_ready", "M2", "carol"),
        ("architecture_missing", "M2", "carol"),
        ("plan_next", "M2", "carol"),
        # M4: no spec listed, its architecture PR is open
        ("plan_next", "M4", "dan"),
    ]
    assert all(i.kind in KINDS for i in section.items)
