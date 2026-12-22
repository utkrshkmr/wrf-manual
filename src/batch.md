---
title: Run a sheet of fires
kicker: Step 2
lead: A folder, a sheet and three commands: plan costs nothing and can be repeated as often as you like, submit starts the runs, and status shows where every fire is.
---

## Before you start

- You have done [Set up](start.html) once.
- Your sheet is an Excel file (`.xlsx`) or a `.csv` with one fire per row and a header row. It needs at least a name, the ignition latitude and longitude, and the ignition time. [What the sheet needs](sheet.html) lists every column.

## 1. Make a folder for the batch and put the sheet in it

Every batch has its own folder, and the folder's name is the batch's name. Make a new one, with a name of letters, digits and underscores, and put the sheet in it (one sheet per folder; any file name):

```bash
mkdir /projects/academic/negarkhodoe/wrf/batches/myfires
```

Upload the sheet into that folder, for example with CCR's OnDemand file browser. Everything the batch makes (the plan, the status, each fire's output) goes into the same folder.

No sheet yet? There is a small one with the four fires the lab has run before:

```bash
mkdir /projects/academic/negarkhodoe/wrf/batches/labfires
cp /projects/academic/negarkhodoe/wrf/pipeline/current/examples/lab_fires.csv /projects/academic/negarkhodoe/wrf/batches/labfires/lab_fires.csv
```

## 2. Plan

```bash
wrf-batch plan myfires
```

Nothing is run. It finds the sheet in the folder and prints a summary like this:


```text
Batch myfires: 75 fires in the sheet

  ready     59   can be submitted
  review     7   runnable, but someone should look first (submit them with --include-review)
  blocked    9   cannot run as the sheet stands

For the 66 runnable fires (upper estimates, before any test run):
  simulated time     3,147 h in all; longest 75 h
  compute            about 881,238 core-hours; largest single fire 65,263
  output             about 8.7 TB of history files
  weather            2,683 hourly files, about 1.07 TB (each fire downloads its own when it starts and removes it after)
  fuel maps          LF2016: 39, LF2022: 2, LF2023: 16, LF2024: 9
  cut short          26 fires run for 72 h after ignition instead of the sheet's longer window
  older fuel map     25 fires use a fuel map older than the release just before them

Blocked:
  PARK_2024      row 58   fire area 1729 x 1729 cells (173 x 173 km) is over the limit of 811: give the fire's extent in the sheet, ...
Review:
  TICK_2019      row 70   ignition point is 233 m outside the mapped perimeter (lab rule: 200 m)
```

Read three things in it:

1. **Blocked and review.** Each line says which row and why. [What the sheet needs](sheet.html#when-a-row-is-blocked-or-set-aside-for-review) says what to do about each reason. Fix the sheet and run `plan` again; it replaces the plan.
2. **Compute.** This is the most the batch should need, in core-hours. You will give a budget in step 3.
3. **Output.** Check the project folder has room for it. `df -h /projects/academic/negarkhodoe` shows what is free. If it does not fit, simulate fewer hours, save pictures less often (`--set history_minutes=30`), or submit the fires a few at a time.

The same summary is saved as `PLAN.txt`, and the full plan, one line per fire, as `plan.csv` (it opens in Excel):

```text
/projects/academic/negarkhodoe/wrf/batches/myfires/PLAN.txt
/projects/academic/negarkhodoe/wrf/batches/myfires/plan.csv
```

To simulate fewer hours per fire, which is the biggest lever on cost, plan with a different limit:

```bash
wrf-batch plan myfires --set max_sim_hours=24
```

All such knobs are on the [Settings](settings.html) page.

## 3. Submit

Start with two or three fires, to see the whole chain work before spending on the rest:

```bash
wrf-batch submit myfires --budget 20000 --only CANYON_2025,LONG_2024
```

- `--budget` is the most core-hours this batch may use, in total. It is required. No simulation is submitted that would take the batch over it.
- `--only` takes fire names as they appear in the plan, separated by commas.

When those have finished, submit the rest, raising the budget to what you are willing to spend:

```bash
wrf-batch submit myfires --budget 400000
```

Fires marked `review` are left out unless you add `--include-review` or name them with `--only`. Fires marked `blocked` are never started.

To see what a `submit` would do without starting anything, add `--dry-run`.

After `submit` you can log out. Each fire moves through its steps by itself, at most 10 fires at a time, and the cluster emails you when a simulation ends or fails.

## 4. Follow it

```bash
wrf-batch status myfires
```

```text
Batch myfires   2026-12-21 14:02   budget 4,410 of 20,000 core-hours committed or used
  done: 1, running: 1

FIRE          STAGE                       STATE    JOB       REACHED      DONE GATES                CORE-H  NOTE
CANYON_2025   X simulation                running  26950112  08-08 06:15   41% A:P B:P C:P D:P E:-   2,204
LONG_2024     X simulation                done     26950098  07-17 00:00  100% A:P B:P C:P D:P E:P   2,145  finished
```

[Follow it and fix what stops](status.html) explains every column and every note.

## Where the results are

```text
/projects/academic/negarkhodoe/wrf/batches/myfires/
  PLAN.txt  plan.csv  STATUS.txt
  fires/CANYON_2025/
    run/wrfout_d02_*      the fire area (100 m, fire mesh 25 m), every 15 minutes
    run/wrfout_d01_*      the wider weather (900 m), hourly
    gates/GATES.txt       every check and its result
    fire.yaml             the fire's facts as the model was given them
    logs/                 what each job printed
```

## Weather: nothing to do

Each fire downloads its own hourly weather files (NOAA's HRRR archive) when its first job starts, and removes them once its model inputs have been made and have passed their checks. Weather is about 0.4 GB per simulated hour, so keeping it for a whole sheet takes more room than most projects have; this way only the fires being prepared hold any.

Every file is still recorded, with its size and checksum, as it arrives:

```text
/projects/academic/negarkhodoe/wrf/inputs/weather/hrrr/MANIFEST.sha256
```

If a fire stops with *weather could not be downloaded … from the node this job ran on*, the cluster node had no way out to the archive. Download that fire's weather from the login node and start it again:

```bash
wrf-batch weather myfires --only CANYON_2025
wrf-batch retry myfires CANYON_2025
```

| To | Type |
| --- | --- |
| see which weather files are here now | `wrf-batch weather myfires --check` |
| download beforehand, from the login node | `wrf-batch weather myfires` or add `--only FIRE1,FIRE2` |
| remove the batch's weather files | `wrf-batch weather myfires --remove` (add `--keep FIRE1,FIRE2` to spare some) |
| keep weather instead of removing it | plan with `--set keep_weather=1` |

## Stopping, and starting again

```bash
wrf-batch stop myfires CANYON_2025
wrf-batch stop myfires
wrf-batch retry myfires CANYON_2025
```

The first cancels one fire, the second the whole batch; output written so far is kept. `retry` starts a stopped or failed fire again at the step where it stopped.

## All the commands

| To | Type |
| --- | --- |
| check a sheet and see the cost | `wrf-batch plan NAME` (the sheet is in `batches/NAME/`) |
| start fires | `wrf-batch submit NAME --budget CORE_HOURS` |
| start only some | add `--only FIRE1,FIRE2` |
| see every fire that has been submitted | `wrf-batch status NAME` (add `--all` for the rest) |
| see all batches | `wrf-batch status` |
| start a stopped fire's step again | `wrf-batch retry NAME FIRE` |
| cancel one fire, or the whole batch | `wrf-batch stop NAME FIRE` or `wrf-batch stop NAME` |
| see the settings | `wrf-batch settings NAME` |
