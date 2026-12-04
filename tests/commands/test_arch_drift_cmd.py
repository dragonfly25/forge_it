"""End-to-end tests for `forge arch drift status` through the CLI.

The repository is a real clone of a bare remote; the architecture and the code are pushed to
``main``. GitHub access is replaced by a factory that fails, proving the command never
touches GitHub.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from typer.testing import CliRunner

from forge.cli import app
from forge.commands import _context
from forge.commands.arch import DRIFT_FOOTER, render_drift
from forge.core.config import ForgeConfig
from forge.core.git import Git
from forge.core.github import GitHubClient

if TYPE_CHECKING:
    from conftest import GitWorld

runner = CliRunner()

CONFIG = """\
forge_version: ">=0.2,<0.3"
project:
  name: shop
  default_branch: main
github:
  repo: acme/shop
"""

ZONES = """\
zones:
  api: {paths: ["src/api/**"]}
  web: {paths: ["src/web/**"]}
  shared: {paths: ["shared/**"], contract: true}
  docs: {paths: ["docs/**"]}
"""

BODY = """\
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


def arch(milestone: str) -> str:
    return (
        f"""\
---
milestone: {milestone}
status: draft
specs: [specs/{milestone.lower()}/feature.md]
components:
  - id: api-server
    zones: [api]
    summary: Serves the API
  - id: web-app
    zones: [web]
    summary: The web client
interfaces:
  - id: IF-api
    zone: shared
    producer: api-server
    consumers: [web-app]
    summary: The API
---
"""
        + BODY
    )


OVERVIEW = """\
---
milestones: []
components: []
interfaces: []
---
# System overview
"""


def _no_github(config: ForgeConfig) -> GitHubClient:
    raise AssertionError("arch drift status must not touch GitHub")


class Project:
    """The lead's clone: commits on main and pushes."""

    def __init__(self, git_world: GitWorld) -> None:
        self.world = git_world
        self.git = git_world.clone("lead")
        self.root = self.git.cwd

    def commit(self, files: dict[str, str], message: str = "feat: change") -> str:
        for rel, content in files.items():
            target = self.root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
        self.git.add(list(files))
        sha = self.git.commit(message)
        self.world.push(self.git, "main")
        return sha


@pytest.fixture
def project(git_world: GitWorld, monkeypatch: pytest.MonkeyPatch) -> Project:
    monkeypatch.setattr(_context, "github_factory", _no_github)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    proj = Project(git_world)
    proj.commit(
        {
            ".forge/config.yml": CONFIG,
            ".forge/zones.yml": ZONES,
            "docs/architecture/_template.md": "t\n",
        },
        "chore: forge init",
    )
    return proj


def with_architectures(project: Project, *milestones: str) -> None:
    files = {f"docs/architecture/{m}.md": arch(m) for m in milestones}
    files["docs/architecture/overview.md"] = OVERVIEW
    project.commit(files, "arch: " + ", ".join(milestones))


def invoke(root: Path, *args: str) -> Any:
    return runner.invoke(app, ["--repo", str(root), *args])


def envelope(root: Path, *args: str) -> tuple[int, dict[str, Any]]:
    result = invoke(root, "--json", "arch", "drift", "status", *args)
    return result.exit_code, json.loads(result.stdout)


# --------------------------------------------------------------------------- JSON


def test_no_architecture_files(project: Project) -> None:
    code, env = envelope(project.root)
    assert code == 0
    assert set(env) == {"ok", "code", "data", "messages"}
    assert env["ok"] is True and env["code"] == 0
    sha = project.git.rev_parse("origin/main")
    assert env["data"] == {"ref": "origin/main", "sha": sha, "milestones": [], "stale": []}
    assert [m["level"] for m in env["messages"]] == ["info"]
    assert "no architecture files" in env["messages"][0]["text"]


def test_up_to_date_and_stale(project: Project) -> None:
    with_architectures(project, "M10", "M2")
    code, env = envelope(project.root)
    assert code == 0
    data = env["data"]
    assert [m["milestone"] for m in data["milestones"]] == ["M2", "M10"]
    assert data["stale"] == []
    assert all(m["stale"] is False and m["problem"] is None for m in data["milestones"])
    assert env["messages"] == []

    project.commit({"src/api/routes.py": "r\n"}, "feat: routes")
    project.commit({"src/api/models.py": "m\n", "src/web/app.ts": "a\n"}, "feat: both")
    project.commit({"shared/api.yaml": "openapi\n"}, "feat: contract")  # contract zone
    code, env = envelope(project.root)
    assert code == 0 and env["ok"] is True
    data = env["data"]
    assert data["sha"] == project.git.rev_parse("origin/main")
    assert data["stale"] == ["M2", "M10"]
    m2 = data["milestones"][0]
    assert set(m2) == {
        "milestone",
        "file",
        "status",
        "baseline",
        "stale",
        "commits",
        "components",
        "problem",
    }
    assert m2["file"] == "docs/architecture/M2.md"
    assert m2["status"] == "draft"
    assert set(m2["baseline"]) == {"sha", "date"}
    assert m2["baseline"]["date"].endswith("Z")
    assert m2["stale"] is True and m2["commits"] == 2
    assert m2["components"] == [
        {
            "id": "api-server",
            "zones": ["api"],
            "commits": 2,
            "files": ["src/api/models.py", "src/api/routes.py"],
            "files_total": 2,
        },
        {
            "id": "web-app",
            "zones": ["web"],
            "commits": 1,
            "files": ["src/web/app.ts"],
            "files_total": 1,
        },
    ]
    assert env["messages"] == []


def test_explicit_milestone(project: Project) -> None:
    with_architectures(project, "M2", "M3")
    project.commit({"src/web/app.ts": "a\n"}, "feat: web")
    project.commit({"docs/architecture/M3.md": arch("M3") + "\nUpdated.\n"}, "arch: M3 update")
    code, env = envelope(project.root, "M3")
    assert code == 0
    assert [m["milestone"] for m in env["data"]["milestones"]] == ["M3"]
    assert env["data"]["stale"] == []
    code, env = envelope(project.root, "M2")
    assert code == 0
    assert env["data"]["stale"] == ["M2"]


def test_missing_explicit_milestone_exit_1(project: Project) -> None:
    with_architectures(project, "M2")
    code, env = envelope(project.root, "M7")
    assert code == 1
    assert env["ok"] is False and env["code"] == 1
    assert env["data"] == {}
    [message] = env["messages"]
    assert message["level"] == "error"
    assert message["text"] == "docs/architecture/M7.md: architecture file not found"
    assert "/forge-architect M7" in message["hint"]


def test_invalid_milestone_exit_1(project: Project) -> None:
    code, env = envelope(project.root, "first")
    assert code == 1
    assert "invalid milestone 'first'" in env["messages"][0]["text"]


def test_problem_milestones_are_reported_not_failed(project: Project) -> None:
    with_architectures(project, "M2")
    # M3 exists in the working tree but was never committed on the default branch.
    (project.root / "docs/architecture/M3.md").write_text(arch("M3"))
    # M4 has an unreadable frontmatter.
    project.commit({"docs/architecture/M4.md": "no frontmatter\n"}, "arch: broken M4")
    code, env = envelope(project.root)
    assert code == 0
    by_name = {m["milestone"]: m for m in env["data"]["milestones"]}
    assert by_name["M3"]["problem"] == "not committed on the default branch yet"
    assert by_name["M3"]["status"] == "draft" and by_name["M3"]["baseline"] is None
    assert by_name["M4"]["status"] is None and by_name["M4"]["problem"]
    assert env["data"]["stale"] == []


def test_offline_falls_back_with_warning(project: Project, tmp_path: Path) -> None:
    with_architectures(project, "M2")
    project.commit({"src/api/a.py": "a\n"}, "feat: a")
    sha = project.git.rev_parse("origin/main")
    project.git.run("remote", "set-url", "origin", str(tmp_path / "gone.git"))
    code, env = envelope(project.root)
    assert code == 0 and env["ok"] is True
    assert env["data"]["sha"] == sha
    assert env["data"]["stale"] == ["M2"]
    warnings = [m for m in env["messages"] if m["level"] == "warning"]
    assert len(warnings) == 1
    assert "could not fetch origin/main" in warnings[0]["text"]


def test_offline_without_local_ref_exit_5(project: Project, tmp_path: Path) -> None:
    with_architectures(project, "M2")
    project.git.run("remote", "set-url", "origin", str(tmp_path / "gone.git"))
    project.git.run("update-ref", "-d", "refs/remotes/origin/main")
    code, env = envelope(project.root)
    assert code == 5
    assert env["ok"] is False
    errors = [m for m in env["messages"] if m["level"] == "error"]
    assert errors and "origin/main not found" in errors[0]["text"]
    assert errors[0]["hint"]


def test_fetches_the_default_branch(project: Project, git_world: GitWorld) -> None:
    with_architectures(project, "M2")
    other = git_world.clone("bob")
    pushed = git_world.commit_file(other, "src/web/x.ts", "x\n", "feat: x")
    git_world.push(other, "main")
    code, env = envelope(project.root)  # the lead never fetched
    assert code == 0
    assert env["data"]["sha"] == pushed
    assert env["data"]["stale"] == ["M2"]


def test_no_config_exit_5(git_world: GitWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_context, "github_factory", _no_github)
    root = git_world.clone("carol").cwd
    code, env = envelope(root)
    assert code == 5
    assert "config.yml not found" in env["messages"][0]["text"]


def test_invalid_zones_exit_1(project: Project) -> None:
    (project.root / ".forge" / "zones.yml").write_text("zones: [not, a, mapping]\n")
    code, env = envelope(project.root)
    assert code == 1
    assert any("zones.yml" in m["text"] for m in env["messages"])


def test_missing_zones_exit_1(project: Project) -> None:
    (project.root / ".forge" / "zones.yml").unlink()
    code, env = envelope(project.root)
    assert code == 1
    assert any("zones.yml" in m["text"] for m in env["messages"])


def test_version_mismatch_warns(project: Project) -> None:
    text = CONFIG.replace('">=0.2,<0.3"', '">=99"')
    (project.root / ".forge" / "config.yml").write_text(text)
    code, env = envelope(project.root)
    assert code == 0
    assert any(m["level"] == "warning" and "forge_version" in m["text"] for m in env["messages"])


# --------------------------------------------------------------------------- text


def test_text_output(project: Project) -> None:
    with_architectures(project, "M2", "M3")
    files = {f"src/api/f{i}.py": f"{i}\n" for i in range(5)}
    project.commit(files, "feat: api")
    project.commit({"docs/architecture/M3.md": arch("M3") + "\nUpdated.\n"}, "arch: M3 update")
    result = invoke(project.root, "arch", "drift", "status")
    assert result.exit_code == 0, result.output
    out = result.stdout
    assert out.startswith("Architecture drift  against origin/main ")
    assert "M2  docs/architecture/M2.md  status draft  baseline " in out
    assert "  api-server  1 commit(s)  src/api/f0.py, src/api/f1.py, src/api/f2.py +2 more" in out
    assert "M3  docs/architecture/M3.md" in out
    assert "  up to date" in out
    # No milestone requested: one footer, no per-milestone hint.
    assert "->" not in out
    assert " ".join(out.split()).endswith(DRIFT_FOOTER)
    assert out.count("Commits are expected") == 1
    assert "/forge-architect M2" not in out and "/forge-architect M3" not in out


def test_text_output_requested_stale_draft(project: Project) -> None:
    with_architectures(project, "M2")
    project.commit({"src/api/a.py": "a\n"}, "feat: a")
    result = invoke(project.root, "arch", "drift", "status", "M2")
    assert result.exit_code == 0, result.output
    out = result.stdout
    assert out.rstrip().endswith("-> /forge-architect M2")
    assert "--update" not in out
    assert "Commits are expected" not in out


def test_text_output_requested_stale_ready(project: Project) -> None:
    project.commit(
        {
            "docs/architecture/M2.md": arch("M2").replace("status: draft", "status: ready"),
            "docs/architecture/overview.md": OVERVIEW,
        },
        "arch: M2",
    )
    project.commit({"src/web/w.ts": "w\n"}, "feat: w")
    result = invoke(project.root, "arch", "drift", "status", "M2")
    assert result.exit_code == 0, result.output
    out = result.stdout
    assert "status ready" in out
    assert out.rstrip().endswith("-> /forge-architect M2 --update")
    assert "Commits are expected" not in out


def test_text_output_requested_up_to_date(project: Project) -> None:
    with_architectures(project, "M2", "M3")
    project.commit({"src/api/a.py": "a\n"}, "feat: a")  # M2 is stale, M3 is not requested
    project.commit({"docs/architecture/M3.md": arch("M3") + "\nUpdated.\n"}, "arch: M3 update")
    result = invoke(project.root, "arch", "drift", "status", "M3")
    assert result.exit_code == 0, result.output
    out = result.stdout
    assert "  up to date" in out
    assert "->" not in out and "Commits are expected" not in out


def test_text_output_nothing_stale(project: Project) -> None:
    with_architectures(project, "M2")
    result = invoke(project.root, "arch", "drift", "status")
    assert result.exit_code == 0, result.output
    assert "  up to date" in result.stdout
    assert "->" not in result.stdout and "Commits are expected" not in result.stdout


def test_render_drift_hints() -> None:
    def entry(name: str, status: str, stale: bool) -> dict[str, Any]:
        return {
            "milestone": name,
            "file": f"docs/architecture/{name}.md",
            "status": status,
            "baseline": {"sha": "b" * 40, "date": "2026-01-01T00:00:00Z"},
            "stale": stale,
            "commits": 1 if stale else 0,
            "components": [],
            "problem": None,
        }

    both = {
        "ref": "origin/main",
        "sha": "a" * 40,
        "milestones": [entry("M1", "ready", True), entry("M2", "draft", True)],
        "stale": ["M1", "M2"],
    }
    text = render_drift(both, width=300)
    assert text.rstrip().endswith(DRIFT_FOOTER)
    assert "->" not in text
    ready = {**both, "milestones": [entry("M1", "ready", True)], "stale": ["M1"]}
    assert (
        render_drift(ready, requested="M1", width=300)
        .rstrip()
        .endswith("-> /forge-architect M1 --update")
    )
    draft = {**both, "milestones": [entry("M2", "draft", True)], "stale": ["M2"]}
    text = render_drift(draft, requested="M2", width=300)
    assert text.rstrip().endswith("-> /forge-architect M2")
    assert DRIFT_FOOTER not in text
    fresh = {**both, "milestones": [entry("M2", "ready", False)], "stale": []}
    for requested in (None, "M2"):
        text = render_drift(fresh, requested=requested, width=300)
        assert "->" not in text and DRIFT_FOOTER not in text


def test_trunk_default_branch(git_world: GitWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_context, "github_factory", _no_github)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    lead = git_world.clone("lead")
    lead.checkout("trunk", create_from="main")
    files = {
        ".forge/config.yml": CONFIG.replace("default_branch: main", "default_branch: trunk"),
        ".forge/zones.yml": ZONES,
        "docs/architecture/M2.md": arch("M2"),
        "docs/architecture/overview.md": OVERVIEW,
    }
    for rel, content in files.items():
        target = lead.cwd / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
    lead.add(list(files))
    baseline = lead.commit("arch: M2")
    git_world.push(lead, "trunk")
    code, env = envelope(lead.cwd)
    assert code == 0, env
    assert env["data"]["ref"] == "origin/trunk"
    assert env["data"]["sha"] == baseline
    assert env["data"]["stale"] == []
    assert env["data"]["milestones"][0]["baseline"]["sha"] == baseline

    # Commits on main are not on the default branch: no drift.
    other = git_world.clone("bob")
    git_world.commit_file(other, "src/api/main_only.py", "m\n", "feat: on main")
    git_world.push(other, "main")
    code, env = envelope(lead.cwd)
    assert code == 0 and env["data"]["stale"] == []

    # A commit pushed to trunk by someone else is drift.
    other.run("fetch", "--quiet", "origin", "trunk")
    other.checkout("trunk", create_from="origin/trunk")
    pushed = git_world.commit_file(other, "src/web/w.ts", "w\n", "feat: web")
    git_world.push(other, "trunk")
    code, env = envelope(lead.cwd)
    assert code == 0
    assert env["data"]["ref"] == "origin/trunk" and env["data"]["sha"] == pushed
    assert env["data"]["stale"] == ["M2"]
    [m2] = env["data"]["milestones"]
    assert [c["id"] for c in m2["components"]] == ["web-app"]
    assert m2["commits"] == 1


def test_text_output_without_architecture(project: Project) -> None:
    result = invoke(project.root, "arch", "drift", "status")
    assert result.exit_code == 0
    assert "no architecture files" in result.stdout
    assert "no architecture files in docs/architecture/" in result.stderr


def test_render_drift_problem_and_no_markup() -> None:
    data = {
        "ref": "origin/main",
        "sha": "a" * 40,
        "milestones": [
            {
                "milestone": "M4",
                "file": "docs/architecture/M4.md",
                "status": None,
                "baseline": None,
                "stale": False,
                "commits": 0,
                "components": [],
                "problem": "docs/architecture/M4.md: [bold]bad[/bold] frontmatter",
            }
        ],
        "stale": [],
    }
    text = render_drift(data, width=200)
    assert "Architecture drift  against origin/main aaaaaaa" in text
    assert "M4  docs/architecture/M4.md\n" in text
    assert "[bold]bad[/bold]" in text
    assert "->" not in text


def test_command_is_read_only(project: Project) -> None:
    with_architectures(project, "M2")
    before = Git(project.root).run("status", "--porcelain").stdout
    head = project.git.rev_parse("HEAD")
    code, _ = envelope(project.root)
    assert code == 0
    assert Git(project.root).run("status", "--porcelain").stdout == before
    assert project.git.rev_parse("HEAD") == head
