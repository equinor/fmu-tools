"""
Initialize modules for use in RMS
"""

from .copy_rms_param_to_ertbox_grid import copy_rms_param
from .fluid_contacts_from_grid import create_fluid_contacts_from_grid
from .generate_bw_per_facies import create_bw_per_facies
from .generate_petro_jobs_for_field_update import (
    main as generate_petro_jobs,
)
from .import_localmodules import import_localmodule
from .update_petro_real import (
    export_initial_field_parameters,
    import_updated_field_parameters,
    update_petro_real as update_petro_parameters,
)
from .volumetrics import rmsvolumetrics_txt2df
from .wells_copy import copy_branched_wells, copy_rft_wells

__all__ = [
    "rmsvolumetrics_txt2df",
    "copy_branched_wells",
    "copy_rft_wells",
    "import_localmodule",
    "generate_petro_jobs",
    "create_bw_per_facies",
    "update_petro_parameters",
    "import_updated_field_parameters",
    "export_initial_field_parameters",
    "copy_rms_param",
    "create_fluid_contacts_from_grid",
]
