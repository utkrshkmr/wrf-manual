---
title: Run a sheet of fires
kicker: Step 2
lead: Four commands. The first two cost nothing and can be repeated as often as you like; the third starts the runs; the fourth shows where every fire is.
---

## Before you start

- You have done [Set up](start.html) once.
- Your sheet is an Excel file (`.xlsx`) or a `.csv` with one fire per row and a header row. It needs at least a name, the ignition latitude and longitude, and the ignition time. [What the sheet needs](sheet.html) lists every column.
- The sheet is on CCR. Copy it into your work folder, for example with CCR's OnDemand file browser:

```text
/projects/academic/negarkhodoe/wrf/people/<your username>/work/
```

No sheet yet? There is a small one with the four fires the lab has run before:

```text
/projects/academic/negarkhodoe/wrf/pipeline/current/examples/lab_fires.csv
```

## 1. Plan

```bash
wrf-batch plan /projects/academic/negarkhodoe/wrf/people/$USER/work/fires.xlsx --name myfires
```

`--name` is what you will call this batch from now on. Nothing is run. It prints a summary like this:

```text
Batch myfires: 75 fires in the sheet

  ready     61   can be submitted
  review     7   runnable, but someone should look first (submit them with --include-review)
  blocked    7   cannot run as the sheet stands

For the 68 runnable fires (upper estimates, before any test run):
  simulated time     3,297 h in all; longest 75 h
  compute            about 976,646 core-hours; largest single fire 65,263
  output             about 9.7 TB of history files
  weather            2,785 hourly files, about 1.11 TB; 2,785 of them not downloaded yet
  fuel maps          LF2016: 41, LF2022: 2, LF2023: 16, LF2024: 9
  cut short          28 fires run for 72 h after ignition instead of the sheet's longer window
  older fuel map     26 fires use a fuel map older than the release just before them

Blocked:
  PARK_2024      row 58   fire area 1729 x 1729 cells (173 x 173 km) is over the limit of 811: give the fire's extent in the sheet, ...
Review:
  TICK_2019      row 70   ignition point is 233 m outside the mapped perimeter (lab rule: 200 m)
```

Read three things in it:

1. **Blocked and review.** Each line says which row and why. [What the sheet needs](sheet.html#when-a-row-is-blocked-or-set-aside-for-review) says what to do about each reason. Fix the sheet and run `plan` again; it replaces the plan.
2. **Compute.** This is the most the batch should need, in core-hours. You will give a budget in step 3.
3. **Output and weather.** Check there is room for them.

The same summary is saved as `PLAN.txt`, and the full plan, one line per fire, as `plan.csv` (it opens in Excel):

```text
/projects/academic/negarkhodoe/wrf/batches/myfires/PLAN.txt
/projects/academic/negarkhodoe/wrf/batches/myfires/plan.csv
```

To simulate fewer hours per fire, which is the biggest lever on cost, plan with a different limit:

```bash
wrf-batch plan /projects/academic/negarkhodoe/wrf/people/$USER/work/fires.xlsx --name myfires --set max_sim_hours=24
```

All such knobs are on the [Settings](settings.html) page.

## 2. Get the weather

```bash
wrf-batch weather myfires
```

It downloads the hourly weather files (NOAA's HRRR archive) for every runnable fire. Files already there are skipped, so it can be stopped and started again. For a few fires it takes minutes. For a large sheet it takes hours, so start it inside `tmux`, which keeps it going if your connection drops:

```bash
tmux new -s weather
wrf-batch weather myfires
```

Leave it with `Ctrl-b` then `d`, and come back with `tmux attach -t weather`. To see how much is left without downloading:

```bash
wrf-batch weather myfires --check
```

A fire whose weather is not complete is not started; it waits and starts by itself once the files are there.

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

## All the commands

| To | Type |
| --- | --- |
| check a sheet and see the cost | `wrf-batch plan SHEET --name NAME` |
| download weather | `wrf-batch weather NAME` |
| start fires | `wrf-batch submit NAME --budget CORE_HOURS` |
| start only some | add `--only FIRE1,FIRE2` |
| see every fire | `wrf-batch status NAME` |
| see all batches | `wrf-batch status` |
| start a stopped fire's step again | `wrf-batch retry NAME FIRE` |
| cancel one fire, or the whole batch | `wrf-batch stop NAME FIRE` or `wrf-batch stop NAME` |
| see the settings | `wrf-batch settings NAME` |
