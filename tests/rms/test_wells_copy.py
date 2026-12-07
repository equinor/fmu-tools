"""Test copying of RFT and branched wells (parts that do not need RMS)."""

from types import SimpleNamespace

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


def test_branch_levels():
    parents = {"C": "B", "B": "A", "D": "A", "E": "C"}

    assert branch_levels("A", parents) == [["B", "D"], ["C"], ["E"]]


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

    with pytest.raises(RuntimeError, match="Failed to create"):
        copy_branched_wells(project, branch_file, prefix="MLW_")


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
        return True

    monkeypatch.setattr(wells_copy, "_copy_branched_well", fake_copy)

    with pytest.raises(RuntimeError, match=r"\['W1'\]"):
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
