# wrfgate: batch runs of WRF-Fire on UB CCR, with checks

`wrf-batch` reads a sheet with one fire per row, plans every fire, and runs each as a chain of Slurm jobs
(weather and maps, start files and a test run, the simulation) with gates A to E between them, a queue of
20 fires at a time, and a status table. Manual: https://utkrshkmr.github.io/wrf-manual/docs/batch.html

    bash install.sh                      install this copy as a read-only release under $WRF_ROOT/pipeline
    wrf-batch plan SHEET --name NAME     check the sheet, write the plan (runs nothing)
    wrf-batch weather NAME               download the HRRR files the plan needs
    wrf-batch submit NAME --email YOU    start the fires
    wrf-batch status NAME                where every fire is
    bash tests/run_tests.sh              end-to-end test on a fake cluster (needs numpy and netCDF4)

`bin/legacy/` holds the earlier one-fire-at-a-time commands; they are kept but not on the path.
