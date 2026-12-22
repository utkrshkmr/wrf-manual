---
title: What happens to each fire
kicker: How it works
lead: After submit, each fire is a chain of three cluster jobs. A small job after each one reads the checks and either submits the next job or stops that fire with a reason. You do not need this page to run a batch; it is here for when you want to know what the cluster is doing.
---

## From a row to a plan

`wrf-batch plan` turns each row into a complete description of a run, without running anything:

| It decides | How |
| --- | --- |
| The window | From 2 hours before ignition, on the hour, to the sheet's end time or `max_sim_hours` after ignition, whichever is earlier |
| The fire area | 100 m cells (fire mesh 25 m). The sheet's extent plus 3 km, or an estimate from the final acres; never under 21.6 km square |
| The weather domain | 900 m cells around the fire area, 13.5 km wider on every side, and never under 86 km square |
| The fuel map | The newest LANDFIRE release older than the fire's year |
| The nodes | The fewest whole nodes expected to finish inside 60 hours, from the lab's measured cost of a model step on these nodes |
| Whether it can run | Coordinates inside the maps, terrain and fuel under the whole fire area, size and run time within limits |

The plan is saved as `plan.json` (what the jobs read), `plan.csv` (for you) and `PLAN.txt` (the summary).

## The three jobs

{{fig:batchflow|**One fire.** Each job is followed by a one-core job that reads the checks and decides what happens next.}}

| Job | Cores, time | What it does | Then checked by |
| --- | --- | --- | --- |
| **W** weather and maps | 1 core, a few hours | Downloads the fire's hourly weather, cuts the fuel map and terrain to the fire's grid (geogrid), then turns each hour of weather into model input (ungrib, metgrid), six hours at a time on the node's local disk | Gates A and B |
| **P** start files and test run | 1 node, under an hour | Builds the model's start files (real.exe), then runs two simulated minutes of the model | Gates C and D |
| **X** the simulation | 1 to 24 nodes, hours to days | Runs the model for the whole window | Gate E |

[What each check tests](gates.html) lists the checks one by one.

## How the simulation is sized

The plan's node count is an estimate. The real job is sized after the test run, which measures how many seconds one model step takes for this fire on this node. From that, the simulation gets the fewest nodes that should finish inside 60 hours, a time limit of one and a half times the expected run time plus an hour, and a cost in core-hours. That cost is what is checked against the batch's budget before the job is submitted.

## When one job is not enough

The cluster's limit for one job is 72 hours. The model saves its full state every 12 simulated hours. If a simulation job ends without finishing, the check job looks for a saved state newer than the one the job started from. If there is one, it submits another job that resumes from it, up to three jobs in a row. Only the two newest saved states are kept while a fire runs, because each is several gigabytes.

## The budget and the queue

- `submit --budget N` sets the most core-hours the batch may use. Every job is counted when it is submitted, at its full time limit, and corrected to what it really used when it ends.
- A simulation that would take the batch over the budget is not submitted. The fire is marked `held` until you raise the budget.
- At most `max_active` fires (10) are in progress at once. When one finishes or stops, the next in the queue starts. Cheaper fires go first.

## The folders

```text
/projects/academic/negarkhodoe/wrf/batches/myfires/
  sheet.xlsx                 the sheet as it was when planned
  plan.json  plan.csv  PLAN.txt  batch.conf
  STATUS.txt                 the status table, rewritten whenever something changes
  budget.json                the budget, the queue, and what each job was charged
  fires/CANYON_2025/
    fire.yaml                the fire's facts, read-only
    state.json               where the fire is, and its history
    wps/                     geogrid's files and logs
    inputs/                  the model inputs (met_em files), locked once checked, with a list of their checksums
    gates/                   gate_A.json ... gate_E.json and GATES.txt
    prep/                    real.exe's folder: the start files
    smoke/                   the two-minute test run
    run/                     the simulation: wrfout files, logs, saved states
    logs/                    each job's script and what it printed
```

Weather files are shared by all batches, so a fire in two batches is downloaded once:

```text
/projects/academic/negarkhodoe/wrf/inputs/weather/hrrr/
```

## What is kept and what is removed

- Nothing of yours is deleted. `retry` keeps the failed attempt's check results, inputs and logs beside the new ones, with the time in their names.
- A fire's downloaded weather files are removed once its inputs are made and checked (they can be downloaded again, and the checksum list keeps a line for each). `keep_weather = 1` keeps them.
- Two kinds of the model's own working files are removed, because they are large and only useful while a fire runs: saved states older than the two newest, and the output file of the two-minute test run. `keep_restarts = 0` and `keep_test_output = 1` keep them.

## The record of who ran what

Every `plan`, `weather`, `submit`, `retry` and `stop` is written to the shared ledger before it does anything, with your name, the full command as typed and the time, and again when it ends. Each job the batch submits adds its own lines: which fire, which step, the job number, the nodes and hours asked for, and how the fire ended. No command runs for someone without a profile, and none runs if the ledger cannot be written.

```text
/projects/academic/negarkhodoe/wrf/ledger/commands.jsonl
```

Each line carries a checksum of the line before it, so an edited or removed line shows. `wrf-ledger-verify` checks the whole file.

## If the check job itself is lost

The small job after each step can be lost with its node. `wrf-batch status` notices a fire whose jobs have both ended without it moving on, and moves it on there and then.

## What has been tested, and what has not

The whole chain is tested on a stand-in cluster (a fake Slurm, and fake WPS and WRF programs that write files in the real formats): planning, waiting for weather, the three jobs, every check failing in turn, a simulation that needs three jobs, a crash, a fire reaching its edge, the budget hold, stop, retry and the ledger. The test is in the code under `tests/` and takes a minute to run.

Not yet run on CCR itself with this batch code: the first real batch. Start with two or three fires, as [Run a sheet of fires](batch.html#3-submit) says. Two things in particular are unproven: weather files from before December 2020 (older versions of HRRR, which may lack fields the newer ones have) and fires near the state border, where the terrain map ends.
