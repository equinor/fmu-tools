"""Copy wells in an RMS project: RFT wells and branched wells.

The functions here are intended to be called from a Python job in RMS. The source wells
are assumed to be flat, i.e. a single wellbore without sidetrack wellbores. Copying
source wells that already have sidetracks is not tested.

- :func:`copy_rft_wells` makes copies of wells with a name prefix (e.g. ``RFT_``),
  based on an alias file.
- :func:`copy_branched_wells` makes one new well per main well in a branch file,
  where all branches are copied as wellbores into the new well.
"""

# The well copy logic in this module is adapted from roxar_api_utils
# (https://github.com/RoxarAPI/roxar_api_utils), which is distributed under the
# following licence:
#
# MIT License
#
# Copyright (C) Roxar Software Solutions AS
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

import numpy as np

from fmu.tools import ROXAR

if TYPE_CHECKING:
    from pathlib import Path

if ROXAR:
    try:
        import rmsapi
    except ModuleNotFoundError:
        import roxar as rmsapi
else:
    pass

# Largest difference in first MD (m) between a branch and its parent that is treated as
# rounding noise
_MD_SNAP_TOLERANCE = 1e-3

_TERM_PATTERN = re.compile(r"\"([^\"]*)\"|'([^']*)'|([^\s,]+)")


def _split_terms(line: str) -> list[str]:
    """Split on blanks or commas, respecting quotes. Anything after '#' is ignored."""
    line = line.split("#", 1)[0]
    return [a or b or c for a, b, c in _TERM_PATTERN.findall(line)]


def read_rft_well_names(alias_file: str | Path, prefix: str = "RFT_") -> list[str]:
    """Return unique names starting with prefix, from the first column in alias file.

    Args:
        alias_file: Alias file (first column is the RMS name, other columns are
            not used).
        prefix: Prefix identifying RFT wells in the first column.
    """
    names: list[str] = []
    with open(alias_file, encoding="utf-8") as stream:
        for line in stream:
            columns = _split_terms(line)
            if not columns or not columns[0].startswith(prefix):
                continue
            if columns[0] in names:
                print(f"Non unique alias file, multiple instances of: {columns[0]}")
                print(f"Please qc the alias file: {alias_file}")
                continue
            names.append(columns[0])
    return names


def parse_branch_file(branch_file: str | Path) -> dict[str, dict[str, str]]:
    """Read a branch file and return ``{main well: {branch: parent}}``.

    The file has the format::

        BRANCHES mainwell
            branch1    mainwell
            branch2    branch1
        /

    A third column with a branch tie (MD) is allowed, for compatibility with older
    files, but it is ignored. Blanks or commas separates values, names can be quoted,
    and ``#`` starts a comment.

    Args:
        branch_file: Path to the branch file.

    Raises:
        ValueError: If the file has invalid content, including repeated BRANCHES
            blocks for the same main well and repeated branch names in a block.
    """
    parents: dict[str, dict[str, str]] = {}
    mainwell: str | None = None

    with open(branch_file, encoding="utf-8") as stream:
        for line_no, line in enumerate(stream, start=1):
            terms = _split_terms(line)
            if not terms:
                continue

            if terms[0] == "BRANCHES":
                if len(terms) < 2:
                    raise ValueError(
                        f"Missing well name after BRANCHES, line {line_no}"
                    )
                mainwell = terms[1]
                if mainwell in parents:
                    raise ValueError(
                        f"Duplicate BRANCHES block for {mainwell}, line {line_no}"
                    )
                parents[mainwell] = {}
            elif terms[0].startswith("/"):
                mainwell = None
            elif mainwell is not None:
                if len(terms) < 2:
                    raise ValueError(
                        f"Expected branch and parent names, line {line_no}"
                    )
                if terms[0] in parents[mainwell]:
                    raise ValueError(
                        f"Duplicate branch {terms[0]} for {mainwell}, line {line_no}"
                    )
                parents[mainwell][terms[0]] = terms[1]
            else:
                raise ValueError(
                    f"Unexpected content outside BRANCHES block, line {line_no}"
                )

    return dict(sorted(parents.items()))


def branch_levels(mainwell: str, parents: dict[str, str]) -> list[list[str]]:
    """Return branch names per level, starting with branches of the main well.

    Args:
        mainwell: Name of the main well.
        parents: Dictionary ``{branch: parent}`` for the main well.

    Raises:
        ValueError: If the main well is also a branch, or if a branch cannot be
            reached from the main well.
    """
    if mainwell in parents:
        raise ValueError(f"Main well {mainwell} cannot also be a branch")

    levels: list[list[str]] = []
    previous = [mainwell]
    remaining = dict(parents)

    while remaining:
        current = [name for name, parent in remaining.items() if parent in previous]
        if not current:
            raise ValueError(
                f"Branches not connected to main well {mainwell}: {sorted(remaining)}"
            )
        levels.append(current)
        for name in current:
            del remaining[name]
        previous = current

    return levels


def _survey_accessors(calculation_type: Any) -> tuple[str, str]:
    """Return names of the getter and setter for survey points of this type."""
    types = rmsapi.SurveyPointCalculationType
    if calculation_type == types.surveys:
        return "get_surveys", "set_surveys"
    if calculation_type == types.points:
        return "get_points", "set_points"
    if calculation_type == types.measured_depths_and_points:
        return "get_measured_depths_and_points", "set_measured_depths_and_points"
    return "get_survey_points", "set_survey_points"


def _from_md(series: Any, points: Any, md_min: float) -> Any:
    """Return points at or below md_min, starting with a point at md_min.

    Points above md_min are dropped. If points were dropped and none is exactly
    at md_min, one is interpolated and put first. A series that starts at or
    above md_min is returned unchanged.
    """
    mds = np.asarray(series.get_survey_points(), dtype=float)[:, 0]
    keep = mds >= md_min
    points = np.asarray(points)[keep]
    if keep.all() or len(points) == 0 or mds[keep][0] == md_min:
        return points

    first = np.asarray(series.interpolate_survey_point(md_min), dtype=float)
    types = rmsapi.SurveyPointCalculationType
    calculation_type = series.calculation_type
    if calculation_type == types.surveys:
        first = first[:3]
    elif calculation_type == types.points:
        first = first[3:6]
    elif calculation_type == types.measured_depths_and_points:
        first = np.concatenate(([first[0]], first[3:6]))
    return np.vstack([first, points])


def _snap_first_md(
    points: Any, calculation_type: Any, parent_traj: Any, label: str
) -> Any:
    """Return points with first MD set to the parent's first MD if just below it.

    RMS requires the first point of a sidetrack to be on the parent trajectory. Float
    rounding of the RKB can make the first MD of a trajectory differ from the first MD
    of the trajectory it branches from by a negligible amount. If the branch starts
    marginally before the parent (e.g. MD 0 vs 2e-11), RMS rejects it with "Tie-in
    point has no intersection on parent trajectory". Starting marginally after the
    parent is fine and left untouched.
    """
    if calculation_type == rmsapi.SurveyPointCalculationType.points:
        return points  # No MD column, RMS derives it

    parent_points = parent_traj.survey_point_series.get_survey_points()
    if len(parent_points) == 0:
        return points

    parent_md = float(parent_points[0][0])
    first_md = float(points[0][0])
    if 0 < parent_md - first_md <= _MD_SNAP_TOLERANCE:
        print(
            f"INFO: {label}: first MD {first_md!r} set to parent first MD "
            f"{parent_md!r} (difference {parent_md - first_md:.3g} m)"
        )
        points = np.array(points, dtype=float)
        points[0][0] = parent_md
    return points


def _copy_trajectories(
    dst_wellbore: Any,
    src_wellbore: Any,
    dst_parent_traj: Any = None,
    md_min: float | None = None,
) -> int:
    """Copy all trajectories (without logs) from src_wellbore to dst_wellbore.

    Trajectories without survey points are skipped. Returns the number copied.

    If dst_parent_traj is given, the trajectories are created as sidetracks of it.
    If md_min is given, points above that measured depth are dropped and the
    trajectory starts at md_min.
    """
    copied = 0
    for src_traj in src_wellbore.trajectories:
        parent_traj = dst_parent_traj

        if parent_traj is None and src_traj.parent_trajectory is not None:
            if src_wellbore.parent_wellbore is None:
                print(
                    "Copy trajectory: Parent source wellbore is None. ProjectAhead? "
                    f"traj: {src_traj.name} wellbore: {src_wellbore.name}"
                )
                continue
            try:
                parent_wellbore = dst_wellbore.well.all_wellbores[
                    src_wellbore.parent_wellbore.name
                ]
                parent_traj = parent_wellbore.trajectories[
                    src_traj.parent_trajectory.name
                ]
            except KeyError as err:
                raise KeyError(
                    f"Copy trajectory failed: {src_traj.name} "
                    f"Wellbore: {src_wellbore.name}"
                ) from err

        src_series = src_traj.survey_point_series
        getter, setter = _survey_accessors(src_series.calculation_type)
        points = getattr(src_series, getter)()
        if md_min is not None and len(points) > 0:
            points = _from_md(src_series, points, md_min)
        if len(points) == 0:
            print(
                f"Copy trajectory: Trajectory has no survey points: {src_traj.name} "
                f"Wellbore: {src_traj.wellbore.name}"
            )
            continue

        if parent_traj is not None:
            points = _snap_first_md(
                points,
                src_series.calculation_type,
                parent_traj,
                f"{dst_wellbore.name} / {src_traj.name}",
            )

        if parent_traj is None:
            dst_traj = dst_wellbore.trajectories.create(src_traj.name)
        else:
            dst_traj = dst_wellbore.trajectories.create_sidetrack(
                src_traj.name, parent_traj
            )
        dst_series = dst_traj.survey_point_series
        getattr(dst_series, setter)(points)
        dst_series.interpolation_type = src_series.interpolation_type
        copied += 1

    return copied


def _copy_wellbores(dst_wellbore: Any, src_wellbore: Any) -> None:
    """Copy sub-wellbores (recursively) with trajectories, without logs."""
    for src_sub in src_wellbore.wellbores:
        dst_sub = dst_wellbore.wellbores.create(src_sub.name)
        _copy_trajectories(dst_sub, src_sub)
        _copy_wellbores(dst_sub, src_sub)


def _copy_well(dst_well: Any, src_well: Any) -> None:
    """Copy well head, RKB, trajectories and wellbores (no logs)."""
    dst_well.wellhead = src_well.wellhead
    dst_well.rkb = src_well.rkb
    _copy_trajectories(dst_well.wellbore, src_well.wellbore)
    _copy_wellbores(dst_well.wellbore, src_well.wellbore)


def copy_rft_wells(
    project: Any, alias_file: str | Path, prefix: str = "RFT_"
) -> list[str]:
    """Create copies of wells for RFT, named prefix + original name.

    The RFT wells are listed in the first column of the alias file, e.g.
    ``RFT_A1`` for the well ``A1``. Existing wells with these names are deleted
    first. Other wells starting with the prefix are left untouched, but reported.
    Logs are not copied.

    Args:
        project: The RMS project (``project`` in RMS Python jobs).
        alias_file: Alias file where RFT wells are listed in the first column.
        prefix: Prefix identifying the RFT wells.

    Returns:
        Names of the created RFT wells.

    Raises:
        ValueError: If prefix is empty, or if a new well name equals a source well.
    """
    if not prefix:
        raise ValueError("prefix must not be empty")
    rft_names = read_rft_well_names(alias_file, prefix)

    source_names = {name[len(prefix) :] for name in rft_names}
    collisions = source_names.intersection(rft_names)
    if collisions:
        raise ValueError(
            f"RFT destination names overlap source wells: {sorted(collisions)}"
        )

    for rft_name in rft_names:
        if rft_name in project.wells:
            del project.wells[rft_name]

    untouched = [
        well.name
        for well in project.wells
        if well.name.startswith(prefix) and well.name not in rft_names
    ]
    if untouched:
        print(f"INFO: {prefix} wells not in alias file (left untouched):")
        print("  " + ", ".join(untouched))

    created = []
    for rft_name in rft_names:
        src_name = rft_name[len(prefix) :]
        if src_name not in project.wells:
            print(f"Well not found: {src_name} (skipping {rft_name})")
            continue
        _copy_well(project.wells.create(rft_name), project.wells[src_name])
        print("RFT well created:", rft_name)
        created.append(rft_name)

    print(f"\nCreated {len(created)} RFT wells")
    return created


def _parent_trajectory(parent_wellbore: Any, trajectory_type: str | None) -> Any:
    """Return the trajectory in parent_wellbore that branches are attached to."""
    trajectories = {t.name: t for t in parent_wellbore.trajectories}
    if trajectory_type is not None:
        if trajectory_type not in trajectories:
            raise ValueError(
                f"Parent wellbore {parent_wellbore.name} has no trajectory "
                f"'{trajectory_type}'. Available: {sorted(trajectories)}"
            )
        return trajectories[trajectory_type]
    if len(trajectories) != 1:
        raise ValueError(
            f"Parent wellbore {parent_wellbore.name} has {len(trajectories)} "
            f"trajectories {sorted(trajectories)}. Set trajectory_type to choose one."
        )
    return next(iter(trajectories.values()))


def _copy_branched_well(
    project: Any,
    mainwell: str,
    parents: dict[str, str],
    prefix: str,
    trajectory_type: str | None,
) -> None:
    """Create the branched well for mainwell. Raise ValueError if a branch fails."""
    topwell = project.wells.create(prefix + mainwell)
    _copy_well(topwell, project.wells[mainwell])

    # Level by level, so that a parent wellbore exists before its branches
    for names in branch_levels(mainwell, parents):
        for name in names:
            if parents[name] == mainwell:
                parent_wellbore = topwell.wellbore
            else:
                parent_name = prefix + parents[name]
                try:
                    parent_wellbore = topwell.all_wellbores[parent_name]
                except KeyError as err:
                    raise ValueError(
                        f"Cannot find parent wellbore {parent_name}"
                    ) from err

            parent_traj = _parent_trajectory(parent_wellbore, trajectory_type)
            wellbore = parent_wellbore.wellbores.create(prefix + name)
            try:
                copied = _copy_trajectories(
                    wellbore, project.wells[name].wellbore, parent_traj, md_min=0.0
                )
            except ValueError as err:
                raise ValueError(
                    f"Cannot create wellbore {prefix + name} below "
                    f"{parent_wellbore.name}: {err}"
                ) from err
            if copied == 0:
                raise ValueError(
                    f"Cannot create wellbore {prefix + name}: "
                    "branch has no trajectory with survey points"
                )


def copy_branched_wells(
    project: Any,
    branch_file: str | Path,
    prefix: str = "MLW_",
    trajectory_type: str | None = None,
) -> list[str]:
    """Create branched wells from wells organised flat in the RMS project.

    For each main well in the branch file, a new well named prefix + main well is
    created, with wellbores prefix + branch for every branch. The full trajectory
    of each branch is copied as a sidetrack of the trajectory (of type
    ``trajectory_type``) in the parent wellbore. Logs are not copied.

    Example: well A, B and C exist in the project. The branch file states that B and
    C are branches to A. With prefix ``MLW_`` the new well ``MLW_A`` is created, with
    wellbores ``MLW_A``, ``MLW_B`` and ``MLW_C``.

    Existing wells with the new names are deleted first.

    Args:
        project: The RMS project (``project`` in RMS Python jobs).
        branch_file: Branch file, see :func:`parse_branch_file` for format.
        prefix: Prefix for the new wells and wellbores (default ``MLW_``).
        trajectory_type: Name of the trajectory in the parent wellbore that branches
            are attached to. May be omitted when the parent has a single trajectory.

    Returns:
        Names of the created wells.

    Raises:
        ValueError: If prefix is empty, if a new well name equals a source well, or
            if wells in the branch file are missing in the project, or if the
            branches of a main well are not connected to it.
        RuntimeError: If any branched well could not be created. All wells are
            attempted, and the message lists the error for each failed well.
    """
    if not prefix:
        raise ValueError("prefix must not be empty")
    branched = parse_branch_file(branch_file)

    source_names = set(branched)
    source_names.update(name for parents in branched.values() for name in parents)
    collisions = source_names.intersection(prefix + mainwell for mainwell in branched)
    if collisions:
        raise ValueError(
            f"Branched destination names overlap source wells: {sorted(collisions)}"
        )

    # Validate everything before deleting any existing destination wells
    problems: list[str] = []
    for mainwell, parents in branched.items():
        missing = [name for name in (mainwell, *parents) if name not in project.wells]
        if missing:
            problems.append(f"{mainwell}: missing wells {missing}")
            continue
        try:
            branch_levels(mainwell, parents)
        except ValueError as err:
            problems.append(f"{mainwell}: {err}")
    if problems:
        raise ValueError("Invalid branch file or project: " + "; ".join(problems))

    for mainwell in branched:
        if prefix + mainwell in project.wells:
            del project.wells[prefix + mainwell]

    created: list[str] = []
    errors: dict[str, str] = {}
    for mainwell, parents in branched.items():
        try:
            _copy_branched_well(project, mainwell, parents, prefix, trajectory_type)
        except (KeyError, ValueError) as err:
            errors[mainwell] = str(err)
            print(f"Error: Branched well {mainwell} failed: {err}")
            continue

        print("Branched well created:", prefix + mainwell)
        created.append(prefix + mainwell)

    print(f"\nCreated {len(created)} branched wells")
    if errors:
        details = "; ".join(f"{well}: {msg}" for well, msg in errors.items())
        raise RuntimeError(f"Failed to create branched wells: {details}")
    return created
