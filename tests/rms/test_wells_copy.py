"""Test copying of RFT and branched wells (parts that do not need RMS)."""

from types import SimpleNamespace

import numpy as np
import pytest

from fmu.tools.rms import wells_copy
from fmu.tools.rms.wells_copy import (
    branch_levels,
    copy_branched_wells,
    copy_rft_wells,
    parse_branch_file,
    read_rft_well_names,
)

ALIAS = """\
RSS_RENAMEDATA RMS12
SETNAMES rms   eclipse
55_A-1          A1
RFT_55_A-1      RFT_A1

RFT_55_A-2      RFT_A2
RFT_55_A-1      RFT_A1_again
"""

BRANCHES = """\
# comment
BRANCHES W1
  W1_T2    W1      3411.90   # tie
  "W1 T3"  W1_T2   3500
/

BRANCHES W0
  W0_T2,W0
/
"""


class _Wells(dict):
    """Minimal stand-in for project.wells."""

    def create(self, name):
        self[name] = SimpleNamespace(name=name)
        return self[name]

    def __iter__(self):
        return iter(self.values())

    def __contains__(self, name):
        return dict.__contains__(self, name)


def test_read_rft_well_names(tmp_path):
    alias_file = tmp_path / "alias.txt"
    alias_file.write_text(ALIAS)

    assert read_rft_well_names(alias_file) == ["RFT_55_A-1", "RFT_55_A-2"]


def test_read_rft_well_names_quoted_and_comments(tmp_path):
    alias_file = tmp_path / "alias.txt"
    alias_file.write_text(
        '"RFT_W1 T1" RFT_W1_T1\n# RFT_COMMENTED x\nRFT_W2 W2  # trailing\nOTHER y\n'
    )

    assert read_rft_well_names(alias_file) == ["RFT_W1 T1", "RFT_W2"]


def test_parse_branch_file(tmp_path):
    branch_file = tmp_path / "branches.txt"
    branch_file.write_text(BRANCHES)

    assert parse_branch_file(branch_file) == {
        "W0": {"W0_T2": "W0"},
        "W1": {"W1_T2": "W1", "W1 T3": "W1_T2"},
    }


@pytest.mark.parametrize(
    "content, message",
    [
        ("BRANCHES\n/\n", "Missing well name"),
        ("BRANCHES W\n  B\n/\n", "Expected branch and parent"),
        ("BRANCH W1\n  B W1\n/\n", "outside BRANCHES block, line 1"),
        (
            "BRANCHES A\n  B A\n/\nBRANCHES A\n  C A\n/\n",
            "Duplicate BRANCHES block for A, line 4",
        ),
        ("BRANCHES A\n  B A\n  B A\n/\n", "Duplicate branch B for A, line 3"),
    ],
)
def test_parse_branch_file_errors(tmp_path, content, message):
    branch_file = tmp_path / "branches.txt"
    branch_file.write_text(content)

    with pytest.raises(ValueError, match=message):
        parse_branch_file(branch_file)


def _fake_rmsapi(monkeypatch):
    types = SimpleNamespace(surveys=1, points=2, measured_depths_and_points=3)
    monkeypatch.setattr(
        wells_copy,
        "rmsapi",
        SimpleNamespace(SurveyPointCalculationType=types),
        raising=False,
    )
    return types


def test_from_md_replaces_slightly_negative_first_point(monkeypatch):
    types = _fake_rmsapi(monkeypatch)

    class Series:
        calculation_type = types.points

        def get_survey_points(self):
            return [[-1e-6] + [0] * 5, [10.0] + [0] * 5, [20.0] + [0] * 5]

        def interpolate_survey_point(self, md):
            return [md, 0, 0, 9.0, 9.0, 9.0]

    points = [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0], [7.0, 8.0, 9.0]]
    result = wells_copy._from_md(Series(), points, 0.0)

    assert result.tolist() == [[9.0, 9.0, 9.0], [4.0, 5.0, 6.0], [7.0, 8.0, 9.0]]


def test_from_md_keeps_points_when_first_is_at_md_min(monkeypatch):
    types = _fake_rmsapi(monkeypatch)

    class Series:
        calculation_type = types.points

        def get_survey_points(self):
            return [[0.0] + [0] * 5, [10.0] + [0] * 5]

    points = [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]]

    assert wells_copy._from_md(Series(), points, 0.0).tolist() == points


def test_from_md_keeps_trajectory_starting_deeper_than_md_min(monkeypatch):
    types = _fake_rmsapi(monkeypatch)

    class Series:
        calculation_type = types.points

        def get_survey_points(self):
            return [[2000.0] + [0] * 5, [2010.0] + [0] * 5]

        def interpolate_survey_point(self, md):
            raise AssertionError("must not interpolate")

    points = [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]]

    assert wells_copy._from_md(Series(), points, 0.0).tolist() == points


class _Series:
    """Survey point series holding (md, incl, azi, x, y, z) rows."""

    def __init__(self, calculation_type, rows=None, interpolation_type="linear"):
        self.calculation_type = calculation_type
        self.interpolation_type = interpolation_type
        self._rows = np.asarray(rows if rows is not None else [], dtype=float).reshape(
            -1, 6
        )
        self.set_calls = []

    def get_survey_points(self):
        return self._rows

    def get_points(self):
        return self._rows[:, 3:6]

    def get_surveys(self):
        return self._rows[:, :3]

    def get_measured_depths_and_points(self):
        return self._rows[:, [0, 3, 4, 5]]

    def _record(self, name, points):
        self.set_calls.append((name, np.asarray(points).tolist()))

    def set_survey_points(self, points):
        self._record("set_survey_points", points)

    def set_points(self, points):
        self._record("set_points", points)

    def set_surveys(self, points):
        self._record("set_surveys", points)

    def set_measured_depths_and_points(self, points):
        self._record("set_measured_depths_and_points", points)


class _Trajectory:
    def __init__(self, name, series, wellbore, parent_trajectory=None):
        self.name = name
        self.survey_point_series = series
        self.wellbore = wellbore
        self.parent_trajectory = parent_trajectory


class _Trajectories(dict):
    def __init__(self, wellbore):
        super().__init__()
        self._wellbore = wellbore

    def __iter__(self):
        return iter(self.values())

    def create(self, name):
        self[name] = _Trajectory(name, _Series(None), self._wellbore)
        return self[name]

    def create_sidetrack(self, name, parent):
        self.create(name).parent_trajectory = parent
        return self[name]


class _Wellbores(dict):
    def __init__(self, wellbore):
        super().__init__()
        self._wellbore = wellbore

    def __iter__(self):
        return iter(self.values())

    def create(self, name):
        self[name] = _Wellbore(name, self._wellbore.well, self._wellbore)
        return self[name]


class _Wellbore:
    def __init__(self, name, well, parent_wellbore=None):
        self.name = name
        self.well = well
        self.parent_wellbore = parent_wellbore
        self.trajectories = _Trajectories(self)
        self.wellbores = _Wellbores(self)


class _Well:
    def __init__(self, name):
        self.name = name
        self.wellhead = (1.0, 2.0)
        self.rkb = 30.0
        self.wellbore = _Wellbore(name, self)

    @property
    def all_wellbores(self):
        result = {}
        pending = [self.wellbore]
        while pending:
            wellbore = pending.pop()
            result[wellbore.name] = wellbore
            pending.extend(wellbore.wellbores)
        return result


class _RmsWells(_Wells):
    def create(self, name):
        self[name] = _Well(name)
        return self[name]


ROWS = [
    [0.0, 0.0, 0.0, 100.0, 200.0, 0.0],
    [10.0, 5.0, 90.0, 101.0, 202.0, 10.0],
    [20.0, 6.0, 91.0, 102.0, 204.0, 20.0],
]


def _add_source_trajectory(wellbore, name, series, parent_trajectory=None):
    wellbore.trajectories[name] = _Trajectory(name, series, wellbore, parent_trajectory)
    return wellbore.trajectories[name]


@pytest.mark.parametrize(
    "kind, setter",
    [
        ("survey_points", "set_survey_points"),
        ("surveys", "set_surveys"),
        ("points", "set_points"),
        ("measured_depths_and_points", "set_measured_depths_and_points"),
    ],
)
def test_copy_well_uses_matching_getter_setter(monkeypatch, kind, setter):
    types = _fake_rmsapi(monkeypatch)
    src = _Well("A")
    series = _Series(getattr(types, kind, 0), ROWS, interpolation_type="cubic")
    _add_source_trajectory(src.wellbore, "Drilled", series)

    dst = _Well("RFT_A")
    wells_copy._copy_well(dst, src)

    dst_series = dst.wellbore.trajectories["Drilled"].survey_point_series
    expected = getattr(series, setter.replace("set_", "get_"))().tolist()
    assert dst_series.set_calls == [(setter, expected)]
    assert dst_series.interpolation_type == "cubic"
    assert (dst.wellhead, dst.rkb) == (src.wellhead, src.rkb)


def test_copy_well_sidetracked_source_is_not_supported(monkeypatch):
    types = _fake_rmsapi(monkeypatch)
    src = _Well("A")
    main = _add_source_trajectory(src.wellbore, "T", _Series(types.points, ROWS))
    sub = src.wellbore.wellbores.create("A_T2")
    _add_source_trajectory(sub, "T", _Series(types.points, ROWS), main)

    # The new top wellbore is named differently from the source parent wellbore
    with pytest.raises(KeyError, match="Copy trajectory failed"):
        wells_copy._copy_well(_Well("RFT_A"), src)


def test_copy_branched_well_two_level_parents(monkeypatch):
    types = _fake_rmsapi(monkeypatch)
    project = SimpleNamespace(wells=_RmsWells())
    for name in ["W1", "W2", "W3"]:
        _add_source_trajectory(
            project.wells.create(name).wellbore,
            "Planned",
            _Series(types.points, ROWS),
        )

    wells_copy._copy_branched_well(
        project, "W1", {"W2": "W1", "W3": "W2"}, "MLW_", "Planned"
    )

    wellbores = project.wells["MLW_W1"].all_wellbores
    assert sorted(wellbores) == ["MLW_W1", "MLW_W2", "MLW_W3"]
    traj = {name: wb.trajectories["Planned"] for name, wb in wellbores.items()}
    assert traj["MLW_W1"].parent_trajectory is None
    assert traj["MLW_W2"].parent_trajectory is traj["MLW_W1"]
    assert traj["MLW_W3"].parent_trajectory is traj["MLW_W2"]
    assert wellbores["MLW_W3"].parent_wellbore is wellbores["MLW_W2"]
    set_points = traj["MLW_W3"].survey_point_series.set_calls
    assert [name for name, _ in set_points] == ["set_points"]


def test_copy_branched_well_fails_when_branch_has_no_survey_points(monkeypatch):
    types = _fake_rmsapi(monkeypatch)
    project = SimpleNamespace(wells=_RmsWells())
    _add_source_trajectory(
        project.wells.create("W1").wellbore, "Planned", _Series(types.points, ROWS)
    )
    _add_source_trajectory(
        project.wells.create("W2").wellbore, "Planned", _Series(types.points, [])
    )

    with pytest.raises(ValueError, match="no trajectory with survey points"):
        wells_copy._copy_branched_well(project, "W1", {"W2": "W1"}, "MLW_", "Planned")


def test_copy_branched_well_fails_when_parent_lacks_trajectory_type(monkeypatch):
    types = _fake_rmsapi(monkeypatch)
    project = SimpleNamespace(wells=_RmsWells())
    for name in ["W1", "W2"]:
        _add_source_trajectory(
            project.wells.create(name).wellbore, "Planned", _Series(types.points, ROWS)
        )

    with pytest.raises(ValueError, match="has no trajectory 'Drilled trajectory'"):
        wells_copy._copy_branched_well(
            project, "W1", {"W2": "W1"}, "MLW_", "Drilled trajectory"
        )


def test_copy_branched_well_uses_single_parent_trajectory_by_default(monkeypatch):
    types = _fake_rmsapi(monkeypatch)
    project = SimpleNamespace(wells=_RmsWells())
    for name in ["W1", "W2"]:
        _add_source_trajectory(
            project.wells.create(name).wellbore, "Planned", _Series(types.points, ROWS)
        )

    wells_copy._copy_branched_well(project, "W1", {"W2": "W1"}, "MLW_", None)

    wellbores = project.wells["MLW_W1"].all_wellbores
    assert (
        wellbores["MLW_W2"].trajectories["Planned"].parent_trajectory
        is wellbores["MLW_W1"].trajectories["Planned"]
    )


def test_copy_branched_well_requires_trajectory_type_when_ambiguous(monkeypatch):
    types = _fake_rmsapi(monkeypatch)
    project = SimpleNamespace(wells=_RmsWells())
    main = project.wells.create("W1").wellbore
    _add_source_trajectory(main, "Planned", _Series(types.points, ROWS))
    _add_source_trajectory(main, "Drilled", _Series(types.points, ROWS))
    _add_source_trajectory(
        project.wells.create("W2").wellbore, "Planned", _Series(types.points, ROWS)
    )

    with pytest.raises(ValueError, match="Set trajectory_type"):
        wells_copy._copy_branched_well(project, "W1", {"W2": "W1"}, "MLW_", None)


def _sidetrack_set_calls(monkeypatch, parent_rows, calculation_type_name="surveys"):
    types = _fake_rmsapi(monkeypatch)
    calculation_type = getattr(types, calculation_type_name)
    src = _Wellbore("B", None)
    _add_source_trajectory(src, "T", _Series(calculation_type, ROWS))
    dst = _Wellbore("MLW_B", None)
    parent = _Trajectory("T", _Series(calculation_type, parent_rows), None)

    wells_copy._copy_trajectories(dst, src, parent, md_min=0.0)

    return dst.trajectories["T"].survey_point_series.set_calls


def test_copy_trajectories_snaps_first_md_to_parent(monkeypatch):
    parent_rows = [[2.1e-11, 0, 0, 100.0, 200.0, 0.0], [10.0, 5, 90, 1, 2, 10.0]]

    ((name, points),) = _sidetrack_set_calls(monkeypatch, parent_rows)

    assert name == "set_surveys"
    assert points[0][0] == 2.1e-11
    assert [row[0] for row in points[1:]] == [10.0, 20.0]


def test_copy_trajectories_does_not_snap_branch_starting_after_parent(monkeypatch):
    parent_rows = [[-1.5e-6, 0, 0, 100.0, 200.0, 0.0], [10.0, 5, 90, 1, 2, 10.0]]

    ((_, points),) = _sidetrack_set_calls(monkeypatch, parent_rows)

    assert points[0][0] == 0.0


def test_copy_trajectories_does_not_snap_larger_md_difference(monkeypatch):
    parent_rows = [[0.5, 0, 0, 100.0, 200.0, 0.0], [10.0, 5, 90, 1, 2, 10.0]]

    ((_, points),) = _sidetrack_set_calls(monkeypatch, parent_rows)

    assert points[0][0] == 0.0


def test_copy_trajectories_ignores_snapping_for_points_without_md(monkeypatch):
    parent_rows = [[2.1e-11, 0, 0, 100.0, 200.0, 0.0]]

    ((name, points),) = _sidetrack_set_calls(monkeypatch, parent_rows, "points")

    assert name == "set_points"
    assert points == [row[3:6] for row in ROWS]


def test_copy_branched_well_names_failing_branch(monkeypatch):
    types = _fake_rmsapi(monkeypatch)
    project = SimpleNamespace(wells=_RmsWells())
    for name in ["W1", "W2"]:
        _add_source_trajectory(
            project.wells.create(name).wellbore, "Planned", _Series(types.points, ROWS)
        )

    original = wells_copy._copy_trajectories

    def fail_for_sidetracks(dst, src, dst_parent_traj=None, md_min=None):
        if dst_parent_traj is not None:
            raise ValueError("Tie-in point has no intersection on parent trajectory")
        return original(dst, src, dst_parent_traj, md_min)

    monkeypatch.setattr(wells_copy, "_copy_trajectories", fail_for_sidetracks)

    with pytest.raises(ValueError, match="MLW_W2 below MLW_W1: Tie-in point"):
        wells_copy._copy_branched_well(project, "W1", {"W2": "W1"}, "MLW_", "Planned")


def test_branch_levels():
    parents = {"C": "B", "B": "A", "D": "A", "E": "C"}

    assert branch_levels("A", parents) == [["B", "D"], ["C"], ["E"]]


def test_branch_levels_mainwell_as_branch():
    with pytest.raises(ValueError, match="cannot also be a branch"):
        branch_levels("A", {"B": "A", "A": "B"})


def test_branch_levels_not_connected():
    with pytest.raises(ValueError, match="not connected"):
        branch_levels("A", {"B": "X"})


def test_copy_rft_wells(tmp_path, monkeypatch, capsys):
    alias_file = tmp_path / "alias.txt"
    alias_file.write_text(ALIAS)

    copied = []
    monkeypatch.setattr(
        wells_copy, "_copy_well", lambda dst, src: copied.append((dst.name, src.name))
    )
    project = SimpleNamespace(wells=_Wells())
    for name in ["55_A-1", "RFT_55_A-1", "RFT_OLD"]:
        project.wells.create(name)

    created = copy_rft_wells(project, alias_file)

    assert created == ["RFT_55_A-1"]
    assert copied == [("RFT_55_A-1", "55_A-1")]
    assert "RFT_OLD" in project.wells  # not in alias file, so not deleted
    assert "RFT_OLD" in capsys.readouterr().out


def test_copy_branched_wells_missing_well_raises(tmp_path):
    branch_file = tmp_path / "branches.txt"
    branch_file.write_text(BRANCHES)
    project = SimpleNamespace(wells=_Wells())

    with pytest.raises(ValueError, match="missing wells"):
        copy_branched_wells(project, branch_file, prefix="MLW_")


def test_copy_branched_wells_missing_well_checked_before_deleting(tmp_path):
    branch_file = tmp_path / "branches.txt"
    branch_file.write_text("BRANCHES W1\n B1 W1\n/\n")
    project = SimpleNamespace(wells=_Wells())
    for name in ["W1", "MLW_W1"]:
        project.wells.create(name)

    with pytest.raises(ValueError, match=r"W1: missing wells \['B1'\]"):
        copy_branched_wells(project, branch_file, prefix="MLW_")

    assert "MLW_W1" in project.wells


def test_copy_branched_wells_invalid_graph_checked_before_deleting(tmp_path):
    branch_file = tmp_path / "branches.txt"
    branch_file.write_text("BRANCHES W1\n B1 X\n/\n")
    project = SimpleNamespace(wells=_Wells())
    for name in ["W1", "B1", "X", "MLW_W1"]:
        project.wells.create(name)

    with pytest.raises(ValueError, match="not connected"):
        copy_branched_wells(project, branch_file, prefix="MLW_")

    assert "MLW_W1" in project.wells


def test_copy_branched_wells_continues_after_exception(tmp_path, monkeypatch):
    branch_file = tmp_path / "branches.txt"
    branch_file.write_text("BRANCHES W1\n B1 W1\n/\nBRANCHES W2\n B2 W2\n/\n")
    project = SimpleNamespace(wells=_Wells())
    for name in ["W1", "B1", "W2", "B2"]:
        project.wells.create(name)

    attempted = []

    def fake_copy(project, mainwell, parents, prefix, trajectory_type):
        attempted.append(mainwell)
        if mainwell == "W1":
            raise KeyError("no parent trajectory")

    monkeypatch.setattr(wells_copy, "_copy_branched_well", fake_copy)

    with pytest.raises(RuntimeError, match="W1: 'no parent trajectory'"):
        copy_branched_wells(project, branch_file, prefix="MLW_")

    assert attempted == ["W1", "W2"]


def test_rft_destination_overlapping_source_is_rejected(tmp_path):
    alias_file = tmp_path / "alias.txt"
    alias_file.write_text("AA1 x\nAAA1 y\n")
    project = SimpleNamespace(wells=_Wells())
    for name in ["A1", "AA1"]:
        project.wells.create(name)

    with pytest.raises(ValueError, match="overlap source wells"):
        copy_rft_wells(project, alias_file, prefix="A")

    assert "AA1" in project.wells


def test_branched_destination_overlapping_source_is_rejected(tmp_path):
    branch_file = tmp_path / "branches.txt"
    branch_file.write_text("BRANCHES W1\n AW1 W1\n/\n")
    project = SimpleNamespace(wells=_Wells())
    for name in ["W1", "AW1"]:
        project.wells.create(name)

    with pytest.raises(ValueError, match="overlap source wells"):
        copy_branched_wells(project, branch_file, prefix="A")

    assert "AW1" in project.wells


@pytest.mark.parametrize("function", [copy_rft_wells, copy_branched_wells])
def test_empty_prefix_is_rejected(tmp_path, function):
    input_file = tmp_path / "input.txt"
    input_file.write_text(BRANCHES)
    project = SimpleNamespace(wells=_Wells())
    project.wells.create("W1")

    with pytest.raises(ValueError, match="prefix must not be empty"):
        function(project, input_file, prefix="")

    assert "W1" in project.wells
