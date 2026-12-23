---
title: Follow it and fix what stops
kicker: While it runs
lead: One command shows every fire. A fire that stops says why in a sentence, and one command starts it again once the cause is fixed.
---

## The status table

```bash
wrf-batch status myfires
```

```text
Batch myfires   2026-12-21 14:02   4,360 core-hours used or set aside so far
  done: 1, failed: 1, running: 1, waiting: 1

FIRE            STAGE                        STATE    JOB       REACHED      DONE GATES                CORE-H  NOTE
LONG_2024       X simulation                 done     26950098  07-17 00:00  100% A:P B:P C:P D:P E:P   2,145  finished
CANYON_2025     X simulation                 running  26950112  08-08 06:15   41% A:P B:P C:P D:P E:-   2,204
CRANSTON_2018   W weather and maps           failed   26950120  -              -  A:P B:F C:- D:- E:-      11  weather and map files failed their checks: B02_fuel_agreement: ...
BRIDGE_2024     -                            waiting  -         -              -  -                         -  in the queue
```

| Column | Meaning |
| --- | --- |
| STAGE | `W` weather and maps, `P` start files and test run, `X` the simulation. `(job 2)` means the simulation is on its second job in a row |
| STATE | see the next table |
| JOB | the Slurm job number of the fire's current or last job |
| REACHED, DONE | the simulated date and time the model has got to, and how much of the window that is |
| GATES | the five checks: `P` passed, `W` passed with a warning, `F` failed, `-` not run yet |
| CORE-H | core-hours used or set aside for this fire so far |
| NOTE | why the fire is where it is |

Only fires you have submitted are listed; `wrf-batch status myfires --all` adds the rest.

The five checks, in the order a fire meets them:

| Gate | Runs after | What it confirms |
| --- | --- | --- |
| A | weather and maps | Every hour of weather is there; the fuel map and terrain are present and sensible; the ignition point is inside the fire area, on fuel that can burn |
| B | weather and maps | The fuel map and terrain that were built match LANDFIRE and the elevation map, looked up independently |
| C | start files | The model's start files carry the sheet's times and ignition point |
| D | the two-minute test run | The model starts cleanly; its speed is measured, and the simulation is sized from it |
| E | the simulation | How it ended, that the fire started where and when the sheet says, and that the output is complete |

A fire goes no further than the first check that fails, so nothing expensive is submitted on top of a bad input.

The same table is kept up to date in a file, which you can open without running anything:

```text
/projects/academic/negarkhodoe/wrf/batches/myfires/STATUS.txt
```

## States

| State | Meaning | Do you need to do anything? |
| --- | --- | --- |
| `ready`, `review`, `blocked` | In the plan, not submitted | `submit` it, or fix the sheet ([blocked and review](sheet.html#when-a-row-is-blocked-or-set-aside-for-review)) |
| `waiting` | Submitted, not started yet: 20 fires are already in progress. It starts by itself when one of them is done | No |
| `pending` (or `queued`, when the cluster has not answered yet) | Its job is in the cluster's queue | No |
| `running` | Its job is running | No |
| `failed` | A check failed or a job died. The note says which | Fix the cause, then `retry` |
| `stopped` | You stopped it | `retry` to start it again |
| `done` | The simulation ended and the final check passed. The note says whether it finished or stopped early because the fire reached the edge of its area | No |

## A fire that waits a long time

```bash
wrf-batch queue myfires
```

It shows, for each simulation, when each kind of node is expected to start it, how long it would run there and when it would be done. A fire has one copy waiting per kind of node; the first to start runs and the others are cancelled. You may get a "cancelled" email for those copies. That is normal.

## Starting a fire again

```bash
wrf-batch retry myfires CRANSTON_2018
```

It starts the step that stopped, not the whole fire, and a simulation continues from its last saved state. Results and logs of the earlier attempt are kept beside the new ones. To make a fire's weather and map files again from nothing, add `--rebuild`. To run a fire again from the very beginning, plan it in a new batch.

## Notes you may see, and what to do

| Note | What happened | What to do |
| --- | --- | --- |
| weather could not be downloaded for N hours from the node this job ran on | The cluster node could not reach NOAA's archive, or the archive lacks those hours | `wrf-batch weather myfires --only FIRE` on the login node, then `wrf-batch retry myfires FIRE` |
| weather and map files failed their checks: A… | The inputs are wrong on their own: missing hours, no fuel under the fire, ignition on water or bare ground | Read the check's sentence. An ignition on an unburnable cell usually means the coordinates are slightly off |
| weather and map files failed their checks: B02_fuel_agreement | The fuel map that was built does not match LANDFIRE | A setup problem, not yours: tell whoever maintains the setup |
| start files failed their checks: C… | The model's start files do not match the sheet's times or ignition point | A setup problem: report it with the fire's `gates/GATES.txt` |
| the test run failed: D… | The model crashed in its first two simulated minutes | Report it with `gates/GATES.txt` and `smoke/rsl.error.0000` |
| not started: not enough disk space | The fire's output would not fit in the project folder beside the fires already simulating | Free space (move finished fires' output elsewhere), then `wrf-batch retry myfires --status failed` |
| the simulation crashed | The model stopped with an error part-way | `gates/GATES.txt` has the last time reached. A smaller `time_step_s` often gets a crashed fire through; ask before changing it |
| the job ended (TIMEOUT) without finishing and without a newer restart file | The job ran out of time before saving a state to resume from | `retry`; if it repeats, the fire is far slower than measured: report it |
| reached … after 3 jobs, the most allowed | Three 72-hour jobs were not enough | `retry` gives it one more job from where it stopped. For the future, shorten such fires with `Sim_Hours` |
| the job ended (…) before the checks ran | The job died early: node failure, cancelled, out of memory | `retry` |
| stopped early: the fire reached the edge of its area | The fire grew to the edge of its simulated area, and WRF stops there | The output up to then is good. For the rest, give the fire a larger extent in the sheet and run it in a new batch |

Every fire's folder has the full story:

```text
/projects/academic/negarkhodoe/wrf/batches/myfires/fires/CRANSTON_2018/gates/GATES.txt
/projects/academic/negarkhodoe/wrf/batches/myfires/fires/CRANSTON_2018/logs/
```

To start every failed fire again in one go (`--status stopped` for stopped ones, `--status all` for both). They take their turn, 20 at a time:

```bash
wrf-batch retry myfires --status failed
```

## Stopping

```bash
wrf-batch stop myfires CANYON_2025
wrf-batch stop myfires
```

The first cancels one fire's jobs. The second cancels every fire in the batch and empties its queue. Output written so far is kept, and `retry` continues a stopped simulation from its last saved state.

## Changing the sheet after some fires have run

Replace the sheet in the batch's folder and run `plan` again. Fires that have already started keep their plan and their results; rows that are new or changed are planned afresh. Then `submit` again: only fires not yet in the queue are added.

## Emails

Notices go to the address you gave with `--email` when you submitted the fire. By default you get one whenever a job of the fire starts, ends or fails. For fewer, submit with `--mail END,FAIL`, `--mail FAIL` or `--mail NONE`.
