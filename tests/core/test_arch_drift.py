"""Tests for forge.core.arch_drift (architecture drift) against real temporary repositories.

A "lead" clone writes ``docs/architecture/M2.md`` and code, pushes ``main`` and measures the
architecture drift of M2 against ``origin/main``. The working tree of that clone is the one
the loaders read.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from forge.core.arch_drift import (
    MAX_DRIFT_FILES,
    NOT_COMMITTED,
    ArchitectureDrift,
    ComponentDrift,
    architecture_drift,
    architecture_milestones,
    require_architecture_file,
    resolve_default_ref,
)
from forge.core.errors import ConfigError, PreconditionError
from forge.core.git import Git
from forge.core.lease import format_time
from forge.core.zones import parse_zones

if TYPE_CHECKING:
    from conftest import GitWorld

ZONES = parse_zones(
    {
        "zones": {
            "api": {"paths": ["src/api/**"]},
            "web": {"paths": ["src/web/**"]},
            "db": {"paths": ["src/db/**"]},
            "cli": {"paths": ["src/cli/**"]},
            "contracts": {"paths": ["contracts/**"], "contract": True},
            "api-schema": {"paths": ["src/api/schema/**"], "contract": True},
            "docs": {"paths": ["docs/**"]},
        }
    },
    ".forge/zones.yml",
)

BODY = """\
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

# api-server lists a contract zone and an unknown zone: only ``api`` is considered.
# db-layer is only in overview.md; ``nobody`` is unknown everywhere; cli-tool is in the
# overview but not referenced by M2, so it is never considered.
ARCH = (
    """\
---
milestone: M2
status: ready
specs: [specs/m2/feature.md]
components:
  - id: api-server
    zones: [api, contracts, ghost]
    summary: Serves the API
  - id: web-app
    zones: [web]
    summary: The web client
interfaces:
  - id: IF-api
    zone: contracts
    producer: api-server
    consumers: [web-app, db-layer, nobody]
    summary: The API
---
"""
    + BODY
)

OVERVIEW = """\
---
milestones: [M1]
components:
  - id: db-layer
    zones: [db]
    summary: Storage
  - id: cli-tool
    zones: [cli]
    summary: The CLI
interfaces: []
---
# System overview
"""

ARCH_FILE = "docs/architecture/M2.md"
OVERVIEW_FILE = "docs/architecture/overview.md"


class Lead:
    """A clone that commits on ``main`` and pushes it."""

    def __init__(self, git_world: GitWorld) -> None:
        self.world = git_world
        self.git = git_world.clone("lead")
        self.root = self.git.cwd

    def write(self, files: dict[str, str]) -> None:
        for rel, content in files.items():
            target = self.root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)

    def commit(
        self, files: dict[str, str], message: str = "feat: change", push: bool = True
    ) -> str:
        self.write(files)
        self.git.add(list(files))
        sha = self.git.commit(message)
        if push:
            self.world.push(self.git, "main")
        return sha

    def architecture(self, text: str = ARCH, overview: str = OVERVIEW) -> str:
        return self.commit({ARCH_FILE: text, OVERVIEW_FILE: overview}, "arch: M2")

    def default_sha(self) -> str:
        sha = self.git.rev_parse("origin/main")
        assert sha is not None
        return sha

    def drift(self, milestone: str = "M2") -> ArchitectureDrift:
        return architecture_drift(self.git, self.root, ZONES, milestone, self.default_sha())


@pytest.fixture
def lead(git_world: GitWorld) -> Lead:
    return Lead(git_world)


def by_id(drift: ArchitectureDrift) -> dict[str, ComponentDrift]:
    return {c.id: c for c in drift.components}


# --------------------------------------------------------------------------- baseline


def test_no_drift_right_after_commit(lead: Lead) -> None:
    sha = lead.architecture()
    drift = lead.drift()
    assert drift.problem is None
    assert drift.status == "ready"
    assert drift.file == ARCH_FILE
    assert drift.baseline_sha == sha
    assert drift.baseline_date is not None
    assert drift.commits == 0 and drift.components == ()
    assert drift.stale is False
    assert drift.to_data() == {
        "milestone": "M2",
        "file": ARCH_FILE,
        "status": "ready",
        "baseline": {"sha": sha, "date": format_time(drift.baseline_date)},
        "stale": False,
        "commits": 0,
        "components": [],
        "problem": None,
    }


def test_commits_counted_per_component(lead: Lead) -> None:
    lead.architecture()
    lead.commit({"src/api/a.py": "a\n"}, "feat: a")
    lead.commit({"src/api/b.py": "b\n", "README.md": "readme\n"}, "feat: b")
    lead.commit({"src/web/x.ts": "x\n"}, "feat: x")
    lead.commit({"src/cli/main.py": "c\n"}, "feat: cli")  # not a component of M2
    drift = lead.drift()
    assert drift.stale is True
    assert drift.commits == 3
    assert [c.id for c in drift.components] == ["api-server", "web-app"]
    comps = by_id(drift)
    assert comps["api-server"] == ComponentDrift(
        id="api-server",
        zones=("api",),
        commits=2,
        files=("src/api/a.py", "src/api/b.py"),
        files_total=2,
    )
    assert comps["web-app"].commits == 1
    assert comps["web-app"].files == ("src/web/x.ts",)
    assert comps["web-app"].zones == ("web",)
    data = drift.to_data()
    assert data["stale"] is True and data["commits"] == 3
    assert data["components"][0] == {
        "id": "api-server",
        "zones": ["api"],
        "commits": 2,
        "files": ["src/api/a.py", "src/api/b.py"],
        "files_total": 2,
    }


def test_commit_touching_two_components_counts_once(lead: Lead) -> None:
    lead.architecture()
    lead.commit({"src/api/a.py": "a\n", "src/web/b.ts": "b\n"}, "feat: both")
    drift = lead.drift()
    assert drift.commits == 1
    comps = by_id(drift)
    assert comps["api-server"].commits == 1
    assert comps["web-app"].commits == 1


def test_same_file_twice_is_one_file(lead: Lead) -> None:
    lead.architecture()
    lead.commit({"src/api/a.py": "1\n"}, "feat: a1")
    lead.commit({"src/api/a.py": "2\n"}, "feat: a2")
    comp = by_id(lead.drift())["api-server"]
    assert comp.commits == 2
    assert comp.files == ("src/api/a.py",) and comp.files_total == 1


def test_contract_zones_are_not_architecture_drift(lead: Lead) -> None:
    lead.architecture()
    # api-server lists ``contracts``, and src/api/schema/ also matches ``api``: both ignored.
    lead.commit({"contracts/api.yaml": "openapi\n"}, "feat: contract")
    lead.commit({"src/api/schema/user.json": "{}\n"}, "feat: schema")
    drift = lead.drift()
    assert drift.commits == 0 and drift.components == () and not drift.stale
    # A commit mixing a contract file and a code file counts for the code file only.
    lead.commit({"contracts/b.yaml": "b\n", "src/api/c.py": "c\n"}, "feat: mixed")
    comp = by_id(lead.drift())["api-server"]
    assert comp.commits == 1 and comp.files == ("src/api/c.py",)


def test_interface_consumer_resolved_through_overview(lead: Lead) -> None:
    lead.architecture()
    lead.commit({"src/db/schema.sql": "create\n"}, "feat: db")
    drift = lead.drift()
    assert drift.commits == 1
    assert [c.id for c in drift.components] == ["db-layer"]
    assert drift.components[0].zones == ("db",)


def test_interface_producer_resolved_through_overview(lead: Lead) -> None:
    text = ARCH.replace("producer: api-server", "producer: cli-tool")
    lead.architecture(text)
    lead.commit({"src/cli/main.py": "c\n"}, "feat: cli")
    assert [c.id for c in lead.drift().components] == ["cli-tool"]


def test_commits_before_baseline_ignored(lead: Lead) -> None:
    lead.commit({"src/api/old.py": "old\n", "src/web/old.ts": "old\n"}, "feat: old")
    lead.architecture()
    drift = lead.drift()
    assert drift.commits == 0 and not drift.stale


def test_editing_architecture_resets_baseline(lead: Lead) -> None:
    lead.architecture()
    lead.commit({"src/api/a.py": "a\n"}, "feat: a")
    assert lead.drift().stale
    second = lead.commit({ARCH_FILE: ARCH + "\nUpdated.\n"}, "arch: update M2")
    drift = lead.drift()
    assert drift.baseline_sha == second
    assert drift.commits == 0 and not drift.stale
    # Editing only overview.md does not move the baseline.
    lead.commit({OVERVIEW_FILE: OVERVIEW + "\nMore.\n", "src/web/w.ts": "w\n"}, "docs: ov")
    drift = lead.drift()
    assert drift.baseline_sha == second
    assert [c.id for c in drift.components] == ["web-app"]


def test_files_capped(lead: Lead) -> None:
    lead.architecture()
    files = {f"src/api/f{i:02d}.py": f"{i}\n" for i in range(MAX_DRIFT_FILES + 2)}
    lead.commit(files, "feat: many")
    comp = by_id(lead.drift())["api-server"]
    assert comp.commits == 1
    assert comp.files_total == MAX_DRIFT_FILES + 2
    assert comp.files == tuple(sorted(files)[:MAX_DRIFT_FILES])


def test_merge_commits_excluded(lead: Lead) -> None:
    base = lead.architecture()
    git = lead.git
    git.checkout("side", create_from=base)
    lead.commit({"src/api/side.py": "s\n"}, "feat: side", push=False)
    git.checkout("main")
    lead.commit({"src/web/main.ts": "m\n"}, "feat: main", push=False)
    git.run("merge", "--no-ff", "--no-edit", "side")
    lead.world.push(git, "main")
    drift = lead.drift()
    assert drift.commits == 2  # the two edits, not the merge commit
    comps = by_id(drift)
    assert comps["api-server"].commits == 1 and comps["web-app"].commits == 1


def _merge_architecture_branch(lead: Lead, *, sync_main_first: bool) -> tuple[str, str]:
    """Merge-commit workflow: ``arch`` branches from main, main moves on, ``arch`` is merged.

    Two commits land on main in a component zone while the ``arch`` branch is open. With
    ``sync_main_first`` the ``arch`` branch merges main into itself before being merged.
    Returns ``(edit_sha, merge_sha)``.
    """
    git = lead.git
    fork = lead.commit({OVERVIEW_FILE: OVERVIEW}, "docs: overview")
    git.checkout("arch", create_from=fork)
    edit = lead.commit({ARCH_FILE: ARCH}, "arch: M2", push=False)
    git.checkout("main")
    lead.commit({"src/api/a.py": "a\n"}, "feat: a")
    lead.commit({"src/web/w.ts": "w\n"}, "feat: w")
    if sync_main_first:
        git.checkout("arch")
        git.run("merge", "--no-ff", "--no-edit", "main")
        git.checkout("main")
    git.run("merge", "--no-ff", "--no-edit", "arch")
    lead.world.push(git, "main")
    merge = git.rev_parse("HEAD")
    assert merge is not None
    return edit, merge


@pytest.mark.parametrize("sync_main_first", [False, True])
def test_merge_commit_workflow_resets_baseline(lead: Lead, sync_main_first: bool) -> None:
    _edit, merge = _merge_architecture_branch(lead, sync_main_first=sync_main_first)
    drift = lead.drift()
    assert drift.problem is None
    assert drift.baseline_sha == merge
    assert drift.commits == 0 and drift.components == ()
    assert drift.stale is False


def test_merge_commit_workflow_counts_later_merged_commits(lead: Lead) -> None:
    _edit, merge = _merge_architecture_branch(lead, sync_main_first=False)
    git = lead.git
    git.checkout("task", create_from=merge)
    lead.commit({"src/api/later.py": "l\n"}, "feat: later", push=False)
    git.checkout("main")
    git.run("merge", "--no-ff", "--no-edit", "task")
    lead.world.push(git, "main")
    drift = lead.drift()
    assert drift.baseline_sha == merge
    assert drift.stale is True
    assert drift.commits == 1
    comp = by_id(drift)["api-server"]
    assert comp.commits == 1 and comp.files == ("src/api/later.py",)


def test_merge_commit_workflow_counts_branch_forked_before_baseline(lead: Lead) -> None:
    # A task branch forked before the architecture merge and merged after it: its commits
    # entered the default branch after the baseline, so they are drift.
    fork = lead.commit({OVERVIEW_FILE: OVERVIEW}, "docs: overview")
    git = lead.git
    git.checkout("task", create_from=fork)
    lead.commit({"src/web/early.ts": "e\n"}, "feat: early", push=False)
    git.checkout("arch", create_from=fork)
    lead.commit({ARCH_FILE: ARCH}, "arch: M2", push=False)
    git.checkout("main")
    git.run("merge", "--no-ff", "--no-edit", "arch")
    lead.world.push(git, "main")
    assert not lead.drift().stale
    git.run("merge", "--no-ff", "--no-edit", "task")
    lead.world.push(git, "main")
    drift = lead.drift()
    assert drift.commits == 1
    assert [c.id for c in drift.components] == ["web-app"]


def test_crlf_architecture_file(lead: Lead) -> None:
    crlf = ARCH.replace("\n", "\r\n")
    target = lead.root / ARCH_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(crlf.encode())
    (lead.root / OVERVIEW_FILE).write_bytes(OVERVIEW.replace("\n", "\r\n").encode())
    lead.git.add([ARCH_FILE, OVERVIEW_FILE])
    sha = lead.git.commit("arch: M2 (CRLF)")
    lead.world.push(lead.git, "main")
    assert target.read_bytes().count(b"\r\n") > 0  # still CRLF in the working tree
    drift = lead.drift()
    assert drift.problem is None and drift.status == "ready"
    assert drift.baseline_sha == sha and not drift.stale
    lead.commit({"src/api/a.py": "a\n", "src/db/s.sql": "s\n"}, "feat: a")
    drift = lead.drift()
    assert drift.stale is True and drift.commits == 1
    assert [c.id for c in drift.components] == ["api-server", "db-layer"]


def test_components_without_considered_zones(lead: Lead) -> None:
    text = (
        ARCH.replace("zones: [api, contracts, ghost]", "zones: [contracts, ghost]")
        .replace("zones: [web]", "zones: []")
        .replace("consumers: [web-app, db-layer, nobody]", "consumers: [web-app]")
    )
    lead.architecture(text)
    lead.commit({"src/api/a.py": "a\n", "contracts/x.yaml": "x\n"}, "feat: a")
    drift = lead.drift()
    assert drift.problem is None and drift.commits == 0 and not drift.stale


# --------------------------------------------------------------------------- problems


def test_unreadable_architecture_is_a_problem(lead: Lead) -> None:
    lead.architecture("---\nmilestone: M2\nstatus: [\n---\n" + BODY)
    drift = lead.drift()
    assert drift.status is None
    assert drift.problem is not None and ARCH_FILE in drift.problem
    assert drift.baseline_sha is None and drift.components == ()
    assert drift.stale is False
    assert drift.to_data()["baseline"] is None


def test_invalid_overview_is_a_problem(lead: Lead) -> None:
    lead.architecture(overview="---\nmilestones: M1\nbogus: 1\n---\n")
    lead.commit({"src/api/a.py": "a\n"}, "feat: a")
    drift = lead.drift()
    assert drift.status == "ready"
    assert drift.problem is not None and OVERVIEW_FILE in drift.problem
    assert drift.stale is False and drift.commits == 0


def test_missing_file_is_a_problem(lead: Lead) -> None:
    drift = lead.drift("M7")
    assert drift.file == "docs/architecture/M7.md"
    assert drift.status is None
    assert drift.problem is not None and "not found" in drift.problem
    assert not drift.stale


def test_uncommitted_file_is_a_problem(lead: Lead) -> None:
    lead.write({ARCH_FILE: ARCH, OVERVIEW_FILE: OVERVIEW})  # untracked
    lead.commit({"src/api/a.py": "a\n"}, "feat: a")
    drift = lead.drift()
    assert drift.status == "ready"
    assert drift.problem == NOT_COMMITTED
    assert drift.baseline_sha is None and not drift.stale
    # Committed locally but not on the default branch yet: same answer.
    lead.commit({ARCH_FILE: ARCH, OVERVIEW_FILE: OVERVIEW}, "arch: M2", push=False)
    assert lead.drift().problem == NOT_COMMITTED


# --------------------------------------------------------------------------- milestones


def test_architecture_milestones(tmp_path: Path) -> None:
    assert architecture_milestones(tmp_path) == []
    directory = tmp_path / "docs" / "architecture"
    directory.mkdir(parents=True)
    assert architecture_milestones(tmp_path) == []
    for name in ("M10.md", "M2.md", "M1.md", "overview.md", "_template.md", "M3.txt", "m4.md"):
        (directory / name).write_text("x\n")
    (directory / "M5.md").mkdir()  # a directory, not a file
    (directory / "M2-notes.md").write_text("x\n")
    assert architecture_milestones(tmp_path) == ["M1", "M2", "M10"]


def test_require_architecture_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="invalid milestone") as bad:
        require_architecture_file(tmp_path, "first")
    assert bad.value.hint == "use the form `M1`"
    with pytest.raises(ConfigError, match="architecture file not found") as missing:
        require_architecture_file(tmp_path, "M3")
    assert missing.value.file == "docs/architecture/M3.md"
    assert "/forge-architect M3" in (missing.value.hint or "")
    (tmp_path / "docs" / "architecture").mkdir(parents=True)
    (tmp_path / "docs" / "architecture" / "M3.md").write_text("x\n")
    require_architecture_file(tmp_path, "M3")


# --------------------------------------------------------------------------- default ref


def test_resolve_default_ref_fetches(git_world: GitWorld) -> None:
    alice = git_world.clone("alice")
    bob = git_world.clone("bob")
    pushed = git_world.commit_file(bob, "src/api/a.py", "a\n", "feat: a")
    git_world.push(bob, "main")
    assert alice.rev_parse("origin/main") == git_world.initial_sha
    warnings: list[str] = []
    ref = resolve_default_ref(alice, "main", warnings)
    assert (ref.ref, ref.sha, ref.fetched) == ("origin/main", pushed, True)
    assert warnings == []


def test_resolve_default_ref_non_main_default_branch(git_world: GitWorld) -> None:
    bob = git_world.clone("bob")
    bob.checkout("trunk", create_from="main")
    pushed = git_world.commit_file(bob, "src/api/a.py", "a\n", "feat: a")
    git_world.push(bob, "trunk")
    git_world.commit_file(bob, "src/web/w.ts", "w\n", "feat: not pushed")
    alice = git_world.clone("alice")
    alice.run("update-ref", "-d", "refs/remotes/origin/trunk")  # only the fetch can bring it
    warnings: list[str] = []
    ref = resolve_default_ref(alice, "trunk", warnings)
    assert (ref.ref, ref.sha, ref.fetched) == ("origin/trunk", pushed, True)
    assert warnings == []


def test_resolve_default_ref_offline_falls_back(git_world: GitWorld, tmp_path: Path) -> None:
    alice = git_world.clone("alice")
    alice.run("remote", "set-url", "origin", str(tmp_path / "gone.git"))
    warnings: list[str] = []
    ref = resolve_default_ref(alice, "main", warnings)
    assert (ref.sha, ref.fetched) == (git_world.initial_sha, False)
    assert len(warnings) == 1
    assert "could not fetch origin/main" in warnings[0]
    assert "architecture drift" in warnings[0]


def test_resolve_default_ref_missing_raises(git_world: GitWorld, tmp_path: Path) -> None:
    alice = git_world.clone("alice")
    alice.run("remote", "set-url", "origin", str(tmp_path / "gone.git"))
    warnings: list[str] = []
    with pytest.raises(PreconditionError, match="origin/trunk not found"):
        resolve_default_ref(alice, "trunk", warnings)
    assert len(warnings) == 1


def test_resolve_default_ref_unknown_branch_on_reachable_remote(git_world: GitWorld) -> None:
    alice = git_world.clone("alice")
    warnings: list[str] = []
    with pytest.raises(PreconditionError):
        resolve_default_ref(alice, "trunk", warnings)
    assert warnings and "could not fetch origin/trunk" in warnings[0]


def test_resolve_default_ref_warns_on_shallow_clone(git_world: GitWorld, tmp_path: Path) -> None:
    seed = git_world.clone("seed2")
    git_world.commit_file(seed, "x.txt", "x\n", "feat: x")
    git_world.push(seed, "main")
    path = tmp_path / "shallow"
    remote = git_world.remote.resolve().as_uri()  # --depth needs a URL, not a local path
    Git(tmp_path).run("clone", "--quiet", "--depth", "1", remote, str(path))
    warnings: list[str] = []
    ref = resolve_default_ref(Git(path), "main", warnings)
    assert ref.fetched is True
    assert any("shallow clone" in w for w in warnings)
