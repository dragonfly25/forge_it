"""Architecture drift: has the code under a milestone architecture changed since it was written?

While milestone M1 is developed, the architecture already written for a later milestone
(``docs/architecture/M2.md``, ADR 0019) can go out of date: the code of the components it
relies on keeps changing. This module computes a deterministic, read-only signal for that.
It never judges whether the design is still right (only an agent can, through
``/forge-architect <M> --update``); it says "these components of ``<M>.md`` had commits on the
default branch since ``<M>.md`` last changed, so re-check it".

"Architecture drift" is not the task *zone drift* of ADR 0010 (:func:`forge.core.report.
zone_drift`, used by the radar), which counts default-branch commits touching a task's
zones. The two computations are siblings; names, help and messages always say
"architecture drift".

Rules (for one milestone ``<M>``):

* **Components** are those declared in ``<M>.md`` plus every ``producer`` and ``consumers``
  of an interface declared in ``<M>.md``, resolved against ``<M>.md`` first and then
  ``overview.md``. Unknown ids are skipped (``forge arch validate`` reports them).
* A **path counts** for a component when it matches one of the component's zones and no
  contract zone: interface files in contract zones are protected by plan validation and sync
  escalation, so they are deliberately not architecture drift. Zone names not defined in
  ``.forge/zones.yml`` are ignored.
* The **baseline** is the commit through which the last change to ``<M>.md`` entered the
  default branch: the most recent commit on the default branch's *first-parent* line that
  changed ``<M>.md`` compared with its first parent (``git log -1 --first-parent``). With
  squash or rebase merges that is the commit that edited the file; with merge commits it is
  the merge commit of the architecture pull request, not the edit on its branch, so commits
  that landed on the default branch while that pull request was open are not drift.
* The commits examined are ``<baseline>..<default>``: every commit reachable from the
  default branch but not from the baseline, including the commits that later merge commits
  bring in; merge commits themselves are excluded (with squash merges, one commit is one
  pull request).

The architecture files are read from the working tree, like the rest of Forge. Content
problems never raise: they become :attr:`ArchitectureDrift.problem`.

This module does not import typer or rich and never touches GitHub.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from forge.core.architecture import (
    ARCHITECTURE_DIR,
    Architecture,
    Overview,
    architecture_path,
    load_architecture,
    load_overview,
    resolve_component,
)
from forge.core.errors import ConfigError, PreconditionError
from forge.core.git import Git, GitError
from forge.core.graph import natural_key
from forge.core.lease import format_time
from forge.core.spec import MILESTONE_RE
from forge.core.zones import ZonesConfig

MAX_DRIFT_FILES = 10
"""At most this many changed files are listed per component (``files_total`` has the count)."""

NOT_COMMITTED = "not committed on the default branch yet"
"""The :attr:`ArchitectureDrift.problem` of a file with no commit on the default branch."""


# --------------------------------------------------------------------------- data


@dataclass(frozen=True)
class ComponentDrift:
    """Architecture drift of one component since the baseline.

    ``zones`` are the component's zones that were considered (defined in ``zones.yml`` and not
    contract zones), in declaration order. ``commits`` counts the commits that changed at
    least one of its files; ``files`` are the sorted distinct changed paths, at most
    :data:`MAX_DRIFT_FILES`, and ``files_total`` is their full count.
    """

    id: str
    zones: tuple[str, ...]
    commits: int
    files: tuple[str, ...]
    files_total: int

    def to_data(self) -> dict[str, Any]:
        """JSON form."""
        return {
            "id": self.id,
            "zones": list(self.zones),
            "commits": self.commits,
            "files": list(self.files),
            "files_total": self.files_total,
        }


@dataclass(frozen=True)
class ArchitectureDrift:
    """Architecture drift of ``docs/architecture/<milestone>.md``.

    ``status`` is the frontmatter status, ``None`` when the file could not be read.
    ``baseline_sha`` and ``baseline_date`` describe the commit through which the last change
    to the file entered the default branch (on its first-parent line: the merge commit with
    merge-commit workflows). ``commits`` counts the distinct commits that touched at least one
    component; ``components`` lists only components with commits, sorted by id. ``problem``
    says why architecture drift could not be computed (then nothing is stale).
    """

    milestone: str
    file: str
    status: str | None
    baseline_sha: str | None
    baseline_date: datetime | None
    commits: int
    components: tuple[ComponentDrift, ...]
    problem: str | None

    @property
    def stale(self) -> bool:
        """True when a component had commits since the baseline (never with a problem)."""
        return self.problem is None and self.commits > 0

    def to_data(self) -> dict[str, Any]:
        """JSON form (one entry of ``forge arch drift status`` ``data.milestones``)."""
        baseline: dict[str, Any] | None = None
        if self.baseline_sha is not None:
            baseline = {
                "sha": self.baseline_sha,
                "date": None if self.baseline_date is None else format_time(self.baseline_date),
            }
        return {
            "milestone": self.milestone,
            "file": self.file,
            "status": self.status,
            "baseline": baseline,
            "stale": self.stale,
            "commits": self.commits,
            "components": [c.to_data() for c in self.components],
            "problem": self.problem,
        }


@dataclass(frozen=True)
class DefaultRef:
    """The default-branch commit architecture drift is measured against.

    ``ref`` is the remote-tracking name (``origin/main``); ``fetched`` is False when the fetch
    failed and the local remote-tracking ref was used instead.
    """

    ref: str
    sha: str
    fetched: bool


# --------------------------------------------------------------------------- milestones


def architecture_milestones(repo_root: Path) -> list[str]:
    """Milestones with a ``docs/architecture/M<n>.md`` file in the working tree, natural order.

    ``overview.md``, ``_template.md`` and any other file whose stem is not ``M<n>`` are
    ignored, as are directories.
    """
    directory = repo_root / ARCHITECTURE_DIR
    if not directory.is_dir():
        return []
    names = [
        entry.stem
        for entry in directory.iterdir()
        if entry.suffix == ".md" and MILESTONE_RE.fullmatch(entry.stem) and entry.is_file()
    ]
    return sorted(names, key=natural_key)


def require_architecture_file(repo_root: Path, milestone: str) -> None:
    """Raise :class:`ConfigError` (exit 1) when ``milestone`` is not ``M<n>`` or its file is
    missing, with the messages of :func:`~forge.core.architecture.load_architecture`."""
    rel = architecture_path(milestone).as_posix()
    if MILESTONE_RE.fullmatch(milestone) is None:
        raise ConfigError(rel, None, f"invalid milestone {milestone!r}", "use the form `M1`")
    if not (repo_root / rel).is_file():
        raise ConfigError(
            rel,
            None,
            "architecture file not found",
            f"run `/forge-architect {milestone}` or copy "
            f"{ARCHITECTURE_DIR.as_posix()}/_template.md",
        )


# --------------------------------------------------------------------------- default branch


def resolve_default_ref(
    git: Git, default_branch: str, warnings: list[str], *, remote: str = "origin"
) -> DefaultRef:
    """Fetch ``default_branch`` from ``remote`` and return its remote-tracking commit.

    Only ``refs/heads/<default_branch>`` is fetched (explicit refspec, so single-branch clones
    work too). When the fetch fails (offline, remote unreachable) a warning is appended and
    the local ``<remote>/<default_branch>`` is used. When that ref does not exist either,
    raises :class:`PreconditionError` (exit 5). A shallow clone adds a warning: its history
    may lack the baseline commits.
    """
    name = f"{remote}/{default_branch}"
    refspec = f"+refs/heads/{default_branch}:refs/remotes/{remote}/{default_branch}"
    fetched = True
    try:
        git.fetch(remote, prune=False, refspecs=[refspec])
    except GitError as exc:
        fetched = False
        lines = exc.stderr.strip().splitlines()
        detail = lines[-1] if lines else str(exc)
        warnings.append(
            f"could not fetch {name} ({detail}); architecture drift uses the local {name}, "
            "which may be out of date"
        )
    sha = git.rev_parse(f"refs/remotes/{remote}/{default_branch}")
    if sha is None:
        raise PreconditionError(
            f"{name} not found: architecture drift needs the default branch",
            hint=f"run `git fetch {remote} {default_branch}` when the remote is reachable, "
            "or check project.default_branch in .forge/config.yml",
        )
    if git.is_shallow():
        warnings.append(
            "the repository is a shallow clone; architecture drift may miss commits "
            "(run `git fetch --unshallow`)"
        )
    return DefaultRef(ref=name, sha=sha, fetched=fetched)


# --------------------------------------------------------------------------- computation


def _component_ids(architecture: Architecture) -> list[str]:
    """Declared components, then interface producers and consumers; first occurrence wins."""
    ids: list[str] = [c.id for c in architecture.components]
    for interface in architecture.interfaces:
        ids.append(interface.producer)
        ids.extend(interface.consumers)
    return list(dict.fromkeys(ids))


def _considered_zones(
    architecture: Architecture, overview: Overview | None, zones: ZonesConfig
) -> dict[str, tuple[str, ...]]:
    """Component id -> the zones that count for it (known, not contract zones)."""
    contract = zones.contract_zones()
    result: dict[str, tuple[str, ...]] = {}
    for component_id in _component_ids(architecture):
        component = resolve_component(architecture, overview, component_id)
        if component is None:
            continue
        result[component_id] = tuple(
            dict.fromkeys(z for z in component.zones if z in zones.zones and z not in contract)
        )
    return result


def _matching_components(
    path: str, zones: ZonesConfig, contract: set[str], targets: dict[str, tuple[str, ...]]
) -> list[str]:
    names = set(zones.zones_for_path(path))
    if not names or names & contract:
        return []
    return [cid for cid, considered in targets.items() if names.intersection(considered)]


def _drift_of(
    milestone: str,
    file: str,
    status: str | None,
    *,
    problem: str | None = None,
    baseline_sha: str | None = None,
    baseline_date: datetime | None = None,
    commits: int = 0,
    components: Iterable[ComponentDrift] = (),
) -> ArchitectureDrift:
    return ArchitectureDrift(
        milestone=milestone,
        file=file,
        status=status,
        baseline_sha=baseline_sha,
        baseline_date=baseline_date,
        commits=commits,
        components=tuple(components),
        problem=problem,
    )


def architecture_drift(
    git: Git, repo_root: Path, zones: ZonesConfig, milestone: str, default_sha: str
) -> ArchitectureDrift:
    """Compute the architecture drift of ``docs/architecture/<milestone>.md`` (read-only).

    ``default_sha`` is the default-branch commit to compare with (already fetched). The
    baseline is found on the first-parent line of ``default_sha`` (see the module docstring)
    and the commits examined are ``<baseline>..<default_sha>``, merge commits excluded. Content
    problems never raise: an unreadable ``<milestone>.md`` or ``overview.md`` gives a
    :attr:`~ArchitectureDrift.problem` (``status`` is ``None`` when ``<milestone>.md`` itself
    could not be read), and so does a file never committed on the default branch
    (:data:`NOT_COMMITTED`). Git failures raise :class:`~forge.core.git.GitError`.
    """
    file = architecture_path(milestone).as_posix()
    try:
        architecture = load_architecture(repo_root, milestone)
    except ConfigError as exc:
        return _drift_of(milestone, file, None, problem=exc.message)
    status: str = architecture.status
    try:
        overview = load_overview(repo_root)
    except ConfigError as exc:
        return _drift_of(milestone, file, status, problem=exc.message)

    baseline = git.last_commit_for_path(default_sha, file, first_parent=True)
    if baseline is None:
        return _drift_of(milestone, file, status, problem=NOT_COMMITTED)

    targets = _considered_zones(architecture, overview, zones)
    contract = zones.contract_zones()
    commit_counts: dict[str, int] = dict.fromkeys(targets, 0)
    changed: dict[str, set[str]] = {cid: set() for cid in targets}
    total = 0
    if any(targets.values()):
        for item in git.commits_with_files(f"{baseline.sha}..{default_sha}"):
            touched: set[str] = set()
            for path in item.files:
                for cid in _matching_components(path, zones, contract, targets):
                    touched.add(cid)
                    changed[cid].add(path)
            if touched:
                total += 1
                for cid in touched:
                    commit_counts[cid] += 1

    components = []
    for cid in sorted(targets):
        if commit_counts[cid] == 0:
            continue
        files = sorted(changed[cid])
        components.append(
            ComponentDrift(
                id=cid,
                zones=targets[cid],
                commits=commit_counts[cid],
                files=tuple(files[:MAX_DRIFT_FILES]),
                files_total=len(files),
            )
        )
    return _drift_of(
        milestone,
        file,
        status,
        baseline_sha=baseline.sha,
        baseline_date=baseline.date,
        commits=total,
        components=components,
    )
