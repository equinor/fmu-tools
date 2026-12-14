rms.copy_rft_wells and rms.copy_branched_wells
==============================================

Functions to be run in an RMS Python job, for copying wells in the RMS project.
Logs are not copied. The source wells are assumed to be flat, i.e. a single wellbore
without sidetrack wellbores. Copying source wells that already have sidetracks is not
tested.

``copy_rft_wells`` makes copies of wells named with a prefix (default ``RFT_``). The
wells to create are listed in the first column of an alias file, e.g. ``RFT_A1`` for
the well ``A1``. The alias file can be the same RMS renaming table that is used for the
name translator, so one file defines both. Existing wells with these names are deleted
first. Other wells with the prefix are not touched, but reported.

.. note::

    The renaming table can be exported from the well mappings in FMU Settings
    (**Export simulator names**). The default location is
    ``rms/input/well_modelling/well_info/rms_simulator.renaming_table``.

.. code-block:: python

    from fmu.tools.rms import copy_rft_wells

    copy_rft_wells(project, "../input/well_modelling/well_info/rms_eclipse.renaming_table")

Example of an alias file in the RMS renaming table style. Only lines with a first column
starting with the prefix are used. Here ``RFT_55_33-A-2`` and ``RFT_55_33-A-3`` are
created as copies of the wells ``55_33-A-2`` and ``55_33-A-3``. The second column is
not used.

.. code-block:: text

    SETNAMES rms   eclipse
    55_33-A-1          A1
    55_33-A-2          A2
    55_33-A-3          A3
    RFT_55_33-A-2      R_A2
    RFT_55_33-A-3      R_A3

``copy_branched_wells`` creates branched wells from wells that are organised flat in
the RMS project. For each main well in the branch file, a new well (prefix + main well
name) is created, with one wellbore (prefix + branch name) per branch. The default
prefix is ``MLW_``. The full
trajectory of each branch is copied as a sidetrack of a trajectory in the parent
wellbore (RMS requires sidetracks to have a parent trajectory). If the parent has a
single trajectory it is used automatically. Otherwise, choose one with
``trajectory_type``.

.. code-block:: python

    from fmu.tools.rms import copy_branched_wells

    copy_branched_wells(
        project,
        "../input/well_modelling/well_info/pred_mlw_well_configuration.txt",
        trajectory_type="Planned",  # only needed with several trajectories
    )

Branch file format
------------------

.. code-block:: text

    BRANCHES mainwell
      branch1    mainwell
      branch2    branch1
    /

Values are separated by blanks or commas, names can be quoted, and ``#`` starts a
comment. The parent is the main well or another branch of it. A third column with a
branch tie (MD) is allowed, for compatibility with older files, but it is ignored.

Example: the wells ``WELLA_Y1``, ``WELLA_Y2``, ``WELLA_Y3`` and ``WELLA_Y4`` exist as
separate wells in the project, and the branch file is:

.. code-block:: text

    BRANCHES WELLA_Y1
      WELLA_Y2   WELLA_Y1
      WELLA_Y3   WELLA_Y1
      WELLA_Y4   WELLA_Y3
    /

With prefix ``MLW_``, the well ``MLW_WELLA_Y1`` is created with the wellbores
``MLW_WELLA_Y1``, ``MLW_WELLA_Y2``, ``MLW_WELLA_Y3`` and ``MLW_WELLA_Y4``, where
``MLW_WELLA_Y4`` is a branch of ``MLW_WELLA_Y3``.

Each branch is copied in full, starting from its first survey point, and attached to its
parent trajectory. Due to floating point rounding of the RKB, a branch may start
marginally before the first MD of its parent (for example MD 0 versus 2e-11), which RMS
rejects with "Tie-in point has no intersection on parent trajectory". If the difference
is at most 1 mm, the first MD of the branch is set to that of the parent and an ``INFO``
line is printed. Larger differences are not adjusted and result in an error.
