---
title: Run a sheet of fires
kicker: Step 2
lead: A folder, a sheet and three commands: plan costs nothing and can be repeated as often as you like, submit starts the runs, and status shows where every fire is.
---

## Before you start

- You have done [Set up](start.html) once, and `wrf-batch check` ends with `ready`.
- Use a folder name of your own for your batch. Several people can run batches at the same time; each batch is separate.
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

Nothing is run. It finds the sheet in the folder and prints a summary, then a line for every fire with its row number, and the commands you can use next. The summary looks like this:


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
2. **Compute.** How much cluster time the fires should need, in core-hours (one processor core for one hour). It is an upper estimate. Check it is an amount you are willing to use before you submit many fires.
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

Give your email address every time you submit. The cluster sends that address a message when each job of these fires starts, ends or fails.

Start with two or three fires, to see everything work before spending on the rest:

```bash
wrf-batch submit myfires --email you@buffalo.edu --only CANYON_2025,LONG_2024
```

| Part | Meaning |
| --- | --- |
| `--email` | Where the notices for these fires go. Required every time |
| `--only` | Which fires to start (see below) |

It prints the fires it added, with their rows, sizes and costs, and the job number of each one it started.

### Choosing which fires to submit

You can submit part of a sheet now and more later, from the same folder. Fires already submitted are left alone, so it is safe to run `submit` again.

| To submit | Add | Example |
| --- | --- | --- |
| fires by name | `--only` and the names from the plan's FIRE column, with commas | `--only CANYON_2025,LONG_2024` |
| fires by row | `--rows` and the row numbers from the plan's ROW column (the row in your sheet) | `--rows 12,20-25` |
| every fire the plan marked ready | `--status ready` | |
| every fire the plan marked review | `--status review` | |
| ready and review together | `--status all` | |
| nothing, just show what would start | `--dry-run` | |

```bash
wrf-batch submit myfires --email you@buffalo.edu --rows 12,20-25
wrf-batch submit myfires --email you@buffalo.edu --status ready
wrf-batch submit myfires --email you@buffalo.edu --status ready --dry-run
```

- With no choice given, every `ready` fire is submitted.
- A `review` fire is only submitted if you name it, give its row, or ask for `--status review`.
- A `blocked` fire is never started. Fix its row in the sheet and plan again.
- `--rows` and `--only` can be used together with `--status`: then a fire must match both.

### Submit what is ready now, the rest later

You do not have to wait until every row of the sheet is right. A common way to work:

1. Submit every fire the plan marked `ready`. They start running, 20 at a time.

```bash
wrf-batch submit myfires --email you@buffalo.edu --status ready
```

2. While those run, look at the fires marked `review` and `blocked`. Correct the sheet where needed ([what each reason means](sheet.html#when-a-row-is-blocked-or-set-aside-for-review)), put the corrected sheet in the batch folder in place of the old one, and plan again. Planning again is safe while fires run: fires that have started keep going untouched, and only the other rows are planned afresh.

```bash
wrf-batch plan myfires
```

3. Submit the rest. They join the back of the queue, behind the fires already waiting, and start as earlier ones finish.

```bash
wrf-batch submit myfires --email you@buffalo.edu --status ready
wrf-batch submit myfires --email you@buffalo.edu --status review
```

The first line adds the fires that have become `ready` since last time; fires already submitted are skipped. The second adds the `review` fires you have decided are fine. To add only some of them, use `--only` or `--rows` instead.

### Keeping the weather files

Normally each fire's weather files are removed once its inputs are made, to save room. To keep them for some fires, name those fires when you submit, or say `all`:

```bash
wrf-batch submit myfires --email you@buffalo.edu --only CANYON_2025,LONG_2024 --save-weather CANYON_2025
wrf-batch submit myfires --email you@buffalo.edu --status ready --save-weather all
```

Kept files are made read-only, and every one is checked against its recorded checksum before the fire goes on. Weather takes about 0.4 GB per simulated hour, so `all` on a large sheet needs a lot of room.

### How many run at once

Up to 20 fires are in progress at the same time. The rest wait in the batch's queue, and each time a fire is done the next one starts by itself. Nothing else limits it: every fire you submit will run. To use a different number, add `--max-active`:

```bash
wrf-batch submit myfires --email you@buffalo.edu --status ready --max-active 5
```

### Which nodes a fire runs on

The cluster has three kinds of node. The fastest often has the longest queue, so a slower one that is free now can finish first. For every simulation the tool asks the cluster when each kind could start, adds how long this fire would run on it, and picks the one that finishes soonest.

Because waiting times change, it enters one copy per kind of node. The first copy to start runs, and it cancels the others, so a fire is never simulated twice. A slower kind that would finish later is held back, and only comes in if the predicted winner is late.

To see the comparison for every fire:

```bash
wrf-batch queue myfires
```

### Fewer emails

By default you get a message for everything: each of a fire's three jobs starting, ending or failing. To get less, add `--mail`:

| Add | You get |
| --- | --- |
| nothing | everything (the same as `--mail ALL`) |
| `--mail END,FAIL` | a message when a job ends or fails |
| `--mail FAIL` | a message only when a job fails |
| `--mail NONE` | no mail |

After `submit` you can log out. Each fire moves through its steps by itself.

## 4. Follow it

```bash
wrf-batch status myfires
```

```text
Batch myfires   2026-12-21 14:02   4,410 core-hours used or set aside so far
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
| download a fire's weather now and keep it | `wrf-batch weather myfires --save CANYON_2025` (or `--save all`); every file is checked |

## Stopping, and starting again

```bash
wrf-batch stop myfires CANYON_2025
wrf-batch stop myfires
wrf-batch retry myfires CANYON_2025
wrf-batch retry myfires --status failed
```

The first cancels one fire, the second the whole batch; output written so far is kept. `retry` starts a stopped or failed fire again at the step where it stopped. With `--status failed`, `--status stopped` or `--status all` it does that for every such fire. They take their turn like any others: 20 run at a time, smallest first.

## All the commands

| To | Type |
| --- | --- |
| check you are set up | `wrf-batch check` |
| check a sheet and see the cost | `wrf-batch plan NAME` (the sheet is in `batches/NAME/`) |
| start fires | `wrf-batch submit NAME --email YOU` |
| start only some | add `--only FIRE1,FIRE2`, `--rows 12,20-25` or `--status ready` |
| keep some fires' weather | add `--save-weather FIRE1,FIRE2` or `--save-weather all` |
| change how many run at once, or how much mail | add `--max-active 5`, `--mail END,FAIL` |
| see every fire that has been submitted | `wrf-batch status NAME` (add `--all` for the rest) |
| see all batches | `wrf-batch status` |
| start a stopped fire's step again | `wrf-batch retry NAME FIRE` or `wrf-batch retry NAME --status failed` |
| cancel one fire, or the whole batch | `wrf-batch stop NAME FIRE` or `wrf-batch stop NAME` |
| see which nodes each fire goes to, and why | `wrf-batch queue NAME` |
| see the settings | `wrf-batch settings NAME` |
