"""Run tests in RMS using rmsapi to test geogrid_to_ertbox_field_params.py

Creates a tmp RMS project in given version.


This requires a RMSAPI license, and to be ran in a "roxenvbash" environment

"""

import contextlib
import shutil
from os.path import isdir
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import xtgeo
from xtgeo.interfaces.rms import RmsApiUtils

with contextlib.suppress(ImportError):
    import rmsapi
    from rmsapi.jobs import Job

from fmu.tools.rms import copy_rms_param
from fmu.tools.rms.copy_rms_param_to_ertbox_grid import (
    assign_conformity,
    check_grid_conformity,
)
from fmu.tools.rms.zone_mapping import ZoneMapping

# ======================================================================================
# settings to create RMS project!


DEBUG_OFF = 0
DEBUG_ON = 1
DEBUG_VERBOSE = 2
DEBUG_VERY_VERBOSE = 3

DEBUG_LEVEL = DEBUG_VERY_VERBOSE

REMOVE_RMS_PROJECT_AFTER_TEST = False

TMPD = Path("TMP")
TMPD.mkdir(parents=True, exist_ok=True)


PROJNAME = "tmp_project_from_geo_to_ertbox.rmsxxx"
PRJ = str(TMPD / PROJNAME)
RESULTDIR = TMPD / "geo_to_ertbox"
RESULTDIR.mkdir(parents=True, exist_ok=True)
REFERENCE_DIR = Path("tests/rms/geo_to_ertbox")
GRID_MODEL_ERTBOX = "ERTBOX"
GRID_MODEL = "Geogrid"
PETROPARAMS_REFERENCE = ["P1", "P2"]
PETROPARAMS = ["P1_new", "P2_new"]
ERTBOX_PETRO_PARAMS_A = ["ZoneA_P1", "ZoneA_P2"]
ERTBOX_PETRO_PARAMS_B = ["ZoneB_P1", "ZoneB_P2"]
ZONE_PARAM_NAME = "Zone"
ZONE_PARAM_FILE = "Zone.roff"
ZONE_PARAM_FILE_2 = "Zone2.roff"

NX = 50
NY = 70
NZ_ZONEA = 10
NZ_ZONEB = 15
XINC = 50.0
YINC = 50.0
ZINC = 5.0
ORIGIN = (0.0, 0.0, 0.0)
ROTATION = 50.0
ZONEA = "ZoneA"
ZONEB = "ZoneB"

PROPORTIONAL_CODE = 0
TOPCONFORM_CODE = 1
BASECONFORM_CODE = 2
PROPORTIONAL = "Proportional"
TOPCONFORM = "TopConform"
BASECONFORM = "BaseConform"


ZONEA_NUMBER = 1
ZONEB_NUMBER = 2


GRID_MODEL_NAME = "Geogrid"
GRID_BUILDING_JOB_NAME = "Grid_building_job_name"
GEO_TO_ERTBOX_DICT = {
    "project": None,
    "debug_level": DEBUG_LEVEL,
    "Mode": "from_geo_to_ertbox",
    "GeoGridParameters": {
        1: PETROPARAMS_REFERENCE,
        2: PETROPARAMS_REFERENCE,
    },
    "ErtboxParameters": {
        1: ERTBOX_PETRO_PARAMS_A,
        2: ERTBOX_PETRO_PARAMS_B,
    },
    "Conformity": {
        1: BASECONFORM,
        2: TOPCONFORM,
    },
    "GridModelName": GRID_MODEL,
    "ZoneParam": ZONE_PARAM_NAME,
    "ERTBoxGridName": GRID_MODEL_ERTBOX,
    "ExtrapolationMethod": "repeat",
    "SaveActiveParam": True,
    "AddNoiseToInactive": True,
}

ERTBOX_TO_GEO_DICT = {
    "project": None,
    "debug_level": DEBUG_LEVEL,
    "Mode": "from_ertbox_to_geo",
    "GeoGridParameters": {
        1: PETROPARAMS,
        2: PETROPARAMS,
    },
    "ErtboxParameters": {
        1: ERTBOX_PETRO_PARAMS_A,
        2: ERTBOX_PETRO_PARAMS_B,
    },
    "Conformity": {
        1: BASECONFORM,
        2: TOPCONFORM,
    },
    "GridModelName": GRID_MODEL,
    "ZoneParam": ZONE_PARAM_NAME,
    "ERTBoxGridName": GRID_MODEL_ERTBOX,
}

GEO_TO_ERTBOX_DICT_2 = {
    "project": None,
    "debug_level": DEBUG_LEVEL,
    "Mode": "from_geo_to_ertbox",
    "GeoGridParameters": {
        5: PETROPARAMS_REFERENCE,
        2: PETROPARAMS_REFERENCE,
    },
    "ErtboxParameters": {
        5: ERTBOX_PETRO_PARAMS_A,
        2: ERTBOX_PETRO_PARAMS_B,
    },
    "Conformity": {
        5: BASECONFORM,
        2: TOPCONFORM,
    },
    "GridModelName": GRID_MODEL,
    "ZoneParam": ZONE_PARAM_NAME,
    "ERTBoxGridName": GRID_MODEL_ERTBOX,
    "ExtrapolationMethod": "repeat",
    "SaveActiveParam": True,
    "AddNoiseToInactive": True,
}

ERTBOX_TO_GEO_DICT_2 = {
    "project": None,
    "debug_level": DEBUG_LEVEL,
    "Mode": "from_ertbox_to_geo",
    "GeoGridParameters": {
        5: PETROPARAMS,
        2: PETROPARAMS,
    },
    "ErtboxParameters": {
        5: ERTBOX_PETRO_PARAMS_A,
        2: ERTBOX_PETRO_PARAMS_B,
    },
    "Conformity": {
        5: BASECONFORM,
        2: TOPCONFORM,
    },
    "GridModelName": GRID_MODEL,
    "ZoneParam": ZONE_PARAM_NAME,
    "ERTBoxGridName": GRID_MODEL_ERTBOX,
}


class GridJob:
    def __init__(
        self,
        zone_numbers: list[int],
        zone_names: list[str],
        conform_mode_list: list[int],
        use_bottom_surface_list: list[bool],
        use_top_surface_list: list[bool],
        use_sampled_horizons_list: list[bool],
    ) -> None:
        self.conformal_mode_list = conform_mode_list
        self.zone_names = zone_names
        self.zone_numbers = zone_numbers
        self.use_bottom_surface_list = use_bottom_surface_list
        self.use_top_surface_list = use_top_surface_list
        self.use_sampled_horizons_list = use_sampled_horizons_list

    def get_arguments(self) -> dict:
        return {
            "ConformalMode": self.conformal_mode_list,
            "ZoneNames": self.zone_names,
            "UseBottomSurface": self.use_bottom_surface_list,
            "UseTopSurface": self.use_top_surface_list,
            "SampledHorizons": self.use_sampled_horizons_list,
        }


class ZoneMappingMock(ZoneMapping):
    def __init__(
        self,
        number_of_grid_zones: int,
        zone_dict: dict[int, dict],
    ) -> None:
        self.number_of_grid_zones = number_of_grid_zones
        self.zone_dict = zone_dict

    def get_zone_name_for_zone_number(self, zone_number: int) -> str:
        return self.zone_dict[zone_number]["zone_name"]

    def get_zone_index_for_zone_number(self, zone_number: int) -> int:
        return self.zone_dict[zone_number]["zone_index"]

    def get_start_end_layer_for_zone_number(self, zone_number: int) -> tuple[int, int]:
        return self.zone_dict[zone_number]["start"], self.zone_dict[zone_number]["end"]

    def number_of_layers_for_zone_number(self, zone_number: int) -> int:
        return self.zone_dict[zone_number]["nlayers"]

    def get_number_of_zones_in_grid(self) -> int:
        return self.number_of_grid_zones


@pytest.mark.skipunlessroxar
@pytest.mark.parametrize(
    "rms_grid_building_jobs, rms_zone_numbers, rms_zone_names,"
    "nzones, zone_mapping_dict,"
    "rms_conform_mode_list, rms_use_top_surface_list,"
    "rms_use_bottom_surface_list, rms_use_sampled_horizons_list,"
    "specified_grid_layout_list,specified_zone_numbers, debug_level",
    [
        # The variables starting with rms is variables read from grid buidling job
        # The variables starting with specified is related to
        # user specified conformities
        (
            # Here the conformity from the grid job is one of the implemented types
            # and can be used. No need for usr specified conformities in this case.
            ["Grid_building_job_1"],
            [ZONEA_NUMBER, ZONEB_NUMBER],
            [ZONEA, ZONEB],
            2,
            {
                1: {
                    "zone_name": ZONEA,
                    "zone_index": 0,
                    "start": 0,
                    "end": NZ_ZONEA - 1,
                    "nlayers": NZ_ZONEA,
                },
                2: {
                    "zone_name": ZONEB,
                    "zone_index": 1,
                    "start": NZ_ZONEA,
                    "end": NZ_ZONEB + NZ_ZONEA - 1,
                    "nlayers": NZ_ZONEB,
                },
            },
            [BASECONFORM_CODE, TOPCONFORM_CODE, PROPORTIONAL_CODE],
            [False, False, False],  # Surface option not used for Top
            [False, False, False],  # Surface option not use for Base
            [False, False, False],  # Use 'Honor' for all horizons
            [BASECONFORM, TOPCONFORM, PROPORTIONAL],
            [ZONEA_NUMBER, ZONEB_NUMBER],
            DEBUG_ON,
        ),
        (
            # Here the option 'Sample' is used for zone borders.
            # This means the grid conformity is not implemented and the
            # user must specify conformities in this case.
            ["Grid_building_job_2"],
            [ZONEA_NUMBER, ZONEB_NUMBER],
            [ZONEA, ZONEB],
            2,
            {
                1: {
                    "zone_name": ZONEB,
                    "zone_index": 1,
                    "start": NZ_ZONEA,
                    "end": NZ_ZONEB + NZ_ZONEA - 1,
                    "nlayers": NZ_ZONEB,
                },
                2: {
                    "zone_name": ZONEA,
                    "zone_index": 0,
                    "start": 0,
                    "end": NZ_ZONEA - 1,
                    "nlayers": NZ_ZONEA,
                },
            },
            [BASECONFORM_CODE, TOPCONFORM_CODE, PROPORTIONAL_CODE],
            [False, False, False],  # Surface option not used for Top
            [False, False, False],  # Surface option not use for Base
            [
                False,
                True,
            ],  # Use 'Honor' for first zone boundary and 'Sample' for the next
            [BASECONFORM, TOPCONFORM, PROPORTIONAL],
            [ZONEA_NUMBER, ZONEB_NUMBER],
            DEBUG_ON,
        ),
        (
            # Here the conformity defined in grid job uses 'Surface'
            # option for two zones and therefore no conformity
            # is implemented for this case for zone 1 and 3
            # Will need a user specification of conformity for this.
            ["Grid_building_job_3"],
            [ZONEA_NUMBER, ZONEB_NUMBER],
            [ZONEA, ZONEB],
            2,
            {
                1: {
                    "zone_name": ZONEB,
                    "zone_index": 1,
                    "start": NZ_ZONEA,
                    "end": NZ_ZONEB + NZ_ZONEA - 1,
                    "nlayers": NZ_ZONEB,
                },
                2: {
                    "zone_name": ZONEA,
                    "zone_index": 0,
                    "start": 0,
                    "end": NZ_ZONEA - 1,
                    "nlayers": NZ_ZONEA,
                },
            },
            [TOPCONFORM_CODE, TOPCONFORM_CODE],
            [
                True,
                False,
                False,
            ],  # Surface option used for top zone 1, not for zone 2,3
            [
                False,
                False,
                True,
            ],  # Surface option used for base zone 3, not for zone 1,2
            [False, False, False],  # Use 'Honor' for all horizons
            [TOPCONFORM, TOPCONFORM],
            [ZONEA_NUMBER, ZONEB_NUMBER],
            DEBUG_ON,
        ),
        (
            # No grid building job exist. Must have user specified conformities
            [],
            [ZONEA_NUMBER, ZONEB_NUMBER],
            [ZONEA, ZONEB],
            2,
            {
                1: {
                    "zone_name": ZONEA,
                    "zone_index": 0,
                    "start": 0,
                    "end": NZ_ZONEA - 1,
                    "nlayers": NZ_ZONEA,
                },
                2: {
                    "zone_name": ZONEB,
                    "zone_index": 1,
                    "start": NZ_ZONEA,
                    "end": NZ_ZONEB + NZ_ZONEA - 1,
                    "nlayers": NZ_ZONEB,
                },
            },
            [BASECONFORM_CODE, TOPCONFORM_CODE, PROPORTIONAL_CODE],
            [False, False, False],  # Surface option not used for Top
            [False, False, False],  # Surface option not use for Base
            [False, False, False],  # Use 'Honor' for all horizons
            [BASECONFORM, TOPCONFORM, PROPORTIONAL],
            [ZONEA_NUMBER, ZONEB_NUMBER],
            DEBUG_ON,
        ),
        (
            # Multiple grid building jobs. No unique job.
            # Must have user specified conformities
            ["Grid_building_job1", "Grid_building_job2"],
            [ZONEA_NUMBER, ZONEB_NUMBER],
            [ZONEA, ZONEB],
            2,
            {
                1: {
                    "zone_name": ZONEA,
                    "zone_index": 0,
                    "start": 0,
                    "end": NZ_ZONEA - 1,
                    "nlayers": NZ_ZONEA,
                },
                2: {
                    "zone_name": ZONEB,
                    "zone_index": 1,
                    "start": NZ_ZONEA,
                    "end": NZ_ZONEB + NZ_ZONEA - 1,
                    "nlayers": NZ_ZONEB,
                },
            },
            [BASECONFORM_CODE, TOPCONFORM_CODE, PROPORTIONAL_CODE],
            [False, False, False],  # Surface option not used for Top
            [False, False, False],  # Surface option not used for Base
            [False, False, False],  # Use 'Honor' for all horizons
            [BASECONFORM, TOPCONFORM, PROPORTIONAL],
            [ZONEA_NUMBER, ZONEB_NUMBER],
            DEBUG_ON,
        ),
    ],
)
def test_check_grid_layout(
    mocker: Any,
    rms_grid_building_jobs: list[str],
    rms_zone_numbers: list[int],
    rms_zone_names: list[str],
    nzones: int,
    zone_mapping_dict: dict[int, dict],
    rms_conform_mode_list: list[int],
    rms_use_top_surface_list: list[bool],
    rms_use_bottom_surface_list: list[bool],
    rms_use_sampled_horizons_list: list[bool],
    specified_grid_layout_list: list[str],
    specified_zone_numbers: list[int],
    debug_level: int,
) -> None:
    # Create a mock version of rmsapi functions in rmsapi.jobs.Job object
    mocker.patch.object(Job, "get_job_names", return_value=rms_grid_building_jobs)
    mocker.patch.object(
        Job,
        "get_job",
        return_value=GridJob(
            rms_zone_numbers,
            rms_zone_names,
            rms_conform_mode_list,
            rms_use_bottom_surface_list,
            rms_use_top_surface_list,
            rms_use_sampled_horizons_list,
        ),
    )
    mocker.patch.object(
        ZoneMapping,
        "__init__",
        return_values=ZoneMappingMock(nzones, zone_mapping_dict),
    )
    zone_mapping = ZoneMappingMock(nzones, zone_mapping_dict)
    # For each zone check grid layout with RMS grid building job
    # (here the mock of the rmsapi functions)

    geogrid_param_dict = {}
    for zone_number in specified_zone_numbers:
        geogrid_param_dict[zone_number] = "petrovar"

    params = {
        "GridModelName": GRID_MODEL_NAME,
        "Conformity_required": False,
        "GeoGridParameters": geogrid_param_dict,
    }

    if not check_grid_conformity(
        GRID_MODEL_NAME, specified_zone_numbers, zone_mapping, debug_level=debug_level
    ):
        # Grid conformity is not possible to get directly from the grid
        # Assign a user specified conformity to each zone
        if debug_level >= DEBUG_ON:
            print(
                "\nCannot get grid conformity from the grid job: "
                f"{rms_grid_building_jobs}, must rely on user specified conformity"
            )
        conformity_dict = {}
        for indx, zone_number in enumerate(specified_zone_numbers):
            conformity_dict[zone_number] = specified_grid_layout_list[indx]

        params["Conformity_required"] = True
        params["Conformity"] = conformity_dict
    else:
        if debug_level >= DEBUG_ON:
            print(
                f"\nCan get grid conformity from the grid job: {rms_grid_building_jobs}"
            )

    conformity_dict = assign_conformity(params, zone_mapping)
    if conformity_dict:
        for indx, zone_number in enumerate(specified_zone_numbers):
            grid_layout = specified_grid_layout_list[indx]
            conformity = conformity_dict[zone_number]
            if conformity != "Undefined":
                assert conformity == grid_layout


def create_grids(project: Any) -> None:
    nx = NX
    ny = NY
    nz_zoneA = NZ_ZONEA
    nz_zoneB = NZ_ZONEB
    nz = nz_zoneA + nz_zoneB
    dimension = (nx, ny, nz)
    dimension_ertbox = (nx, ny, max(nz_zoneA, nz_zoneB))
    increment = (XINC, YINC, ZINC)
    origin = ORIGIN
    rotation = ROTATION

    subgrid_dict = {
        ZONEA: nz_zoneA,
        ZONEB: nz_zoneB,
    }
    geogrid = xtgeo.create_box_grid(
        dimension,
        origin=origin,
        increment=increment,
        rotation=rotation,
        flip=-1,
    )
    actnum = geogrid.get_actnum()
    # Zone A and Zone B
    actnum.values[:10, :20, :] = 0

    # Zone A Base conform eroded from above
    actnum.values[10:30, 30:70, :6] = 0
    actnum.values[15:35, 5:25, :4] = 0

    # Zone B Top Conform eroded from below
    actnum.values[25:35, 10:25, 11:] = 0
    actnum.values[5:30, 5:25, 20:] = 0
    geogrid.set_actnum(actnum)
    geogrid.set_subgrids(subgrid_dict)
    geogrid.to_rms(project, GRID_MODEL)

    ertboxgrid = xtgeo.create_box_grid(
        dimension_ertbox,
        origin=origin,
        increment=increment,
        rotation=rotation,
        flip=-1,
    )
    ertboxgrid.to_rms(project, GRID_MODEL_ERTBOX)


def compare_results_with_reference(project: Any, test=1) -> None:
    # Compare with reference
    for i in range(len(PETROPARAMS_REFERENCE)):
        petro_name_reference = PETROPARAMS_REFERENCE[i]
        petro_name = PETROPARAMS[i]
        values1 = project.grid_models[GRID_MODEL].properties[petro_name].get_values()
        if test == 1:
            values2 = (
                project.grid_models[GRID_MODEL]
                .properties[petro_name_reference]
                .get_values()
            )
        else:
            values2 = (
                project.grid_models[GRID_MODEL]
                .properties[petro_name_reference]
                .get_values()
            )
        assert np.allclose(values1, values2)


def import_petro_params(project: Any, file_name_for_zone_param: str) -> None:
    for i in range(len(PETROPARAMS_REFERENCE)):
        petro_name_reference = PETROPARAMS_REFERENCE[i]
        filename = Path(REFERENCE_DIR) / Path(petro_name_reference + ".roff")
        petro_reference = xtgeo.gridproperty_from_file(filename, fformat="roff")
        petro_reference.to_rms(project, GRID_MODEL, petro_name_reference)

    zone_param = xtgeo.gridproperty_from_file(file_name_for_zone_param, fformat="roff")
    zone_param.to_rms(project, GRID_MODEL, "Zone")


@pytest.mark.skipunlessroxar
def test_copy_between_geo_and_ertbox_grids() -> None:
    """Create a tmp RMS project for testing, populate with basic data."""
    prj1 = str(PRJ)

    print("\n******** Setup RMS project!\n")
    if isdir(prj1):
        print("Remove existing project! (1)")
        shutil.rmtree(prj1)

    project = rmsapi.Project.create()
    project.seed = 12345
    rms_utils = RmsApiUtils(project)
    print("rmsapi version is", rms_utils.rmsapiversion)
    print("RMS version is", rms_utils.rmsversion(rms_utils.rmsapiversion))
    assert "1." in rms_utils.rmsapiversion
    # Create both geogrid and ertbox grid
    create_grids(project)

    # Load zone and petro params from file into geogrid
    file_name_zone_param = Path(REFERENCE_DIR) / Path(ZONE_PARAM_FILE)
    import_petro_params(project, str(file_name_zone_param))

    # Test 1 with zone numbering is 1 and 2 in zone parameter
    # Copy to ertbox
    GEO_TO_ERTBOX_DICT["project"] = project
    copy_rms_param(GEO_TO_ERTBOX_DICT)

    # Copy back from ertbox
    ERTBOX_TO_GEO_DICT["project"] = project
    copy_rms_param(ERTBOX_TO_GEO_DICT)

    # Verify that original is equal to the new params
    compare_results_with_reference(project, test=1)

    # Test 2 with zone numbering is 2 and 3 in zone parameter
    file_name_zone_param = Path(REFERENCE_DIR) / Path(ZONE_PARAM_FILE_2)
    import_petro_params(project, str(file_name_zone_param))
    # Copy to ertbox
    GEO_TO_ERTBOX_DICT_2["project"] = project
    copy_rms_param(GEO_TO_ERTBOX_DICT_2)

    # Copy back from ertbox
    ERTBOX_TO_GEO_DICT_2["project"] = project
    copy_rms_param(ERTBOX_TO_GEO_DICT_2)

    # Verify that original is equal to the new params
    compare_results_with_reference(project, test=2)

    project.save_as(prj1)
    project.close()

    if REMOVE_RMS_PROJECT_AFTER_TEST:
        print("\n******* Teardown RMS project!\n")
        if isdir(PRJ):
            print("Remove existing project!")
            shutil.rmtree(PRJ)
        if isdir(RESULTDIR):
            print("Remove temporary files")
            shutil.rmtree(RESULTDIR)
