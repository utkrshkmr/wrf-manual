---
title: Settings
kicker: Step 2, optional
lead: Every fire in a batch is planned with the same settings. The defaults are the lab's; change one when the plan is not what you want. You rarely need more than the first one.
---

## Changing a setting

For one batch, add `--set` to `plan`, once per setting. The plan is made again with it, and the batch remembers it:

```bash
wrf-batch plan /projects/academic/negarkhodoe/wrf/people/$USER/work/fires.xlsx --name myfires --set max_sim_hours=24
wrf-batch plan /projects/academic/negarkhodoe/wrf/people/$USER/work/fires.xlsx --name myfires --set max_sim_hours=24 --set history_minutes=30
```

To see what a batch is using, and what every setting means:

```bash
wrf-batch settings myfires
```

Settings apply to fires that have not started. A fire that has started keeps the plan it started with.

## The ones you are most likely to change

| Setting | Default | Change it when |
| --- | --- | --- |
| `max_sim_hours` | 72 | You want every fire's first day only (`24`), or two days (`48`). This is the biggest lever on cost: 24 instead of 72 cuts the Tier A sheet from about 977,000 core-hours to 296,000 |
| `history_minutes` | 15 | Output is taking too much room: `30` halves it |
| `max_active` | 10 | You want fewer of your jobs in the queue at once, or more |
| `max_fire_cells` | 811 | A very large fire is blocked and you accept the cost of a larger area |
| `extent_factor` | 2.0 | Fires keep stopping at the edge of their area (raise it), or the areas are wastefully large (lower it). An extent in the sheet is better than either |
| `constraint`, `cores_per_node` | `SAPPHIRE-RAPIDS-IB`, 64 | You want another node type: `ICE-LAKE-IB` with 56, or `CASCADE-LAKE-IB` with 40. Set both, and `cost_a_us` to 169 or 207 |

One fire can also be given its own hours or fuel map in the sheet: see [the optional columns](sheet.html#optional-per-fire).

## Every setting
{{settings}}

## Lab-wide defaults

A setting that should hold for every batch goes in one file, as `key = value` lines:

```text
/projects/academic/negarkhodoe/wrf/batch.conf
```

Order, later wins: the built-in default, that file, the batch's own earlier settings, `--set`.

## The model settings

Physics, vertical levels and fire-model options are the same for every fire and come from one file, a `namelist.input` that the batch fills in with each fire's times, grid and ignition:

```text
/projects/academic/negarkhodoe/wrf/pipeline/current/templates/namelist.input
```

The fuel table, `namelist.fire`, is likewise the same for every fire: WRF's own `namelist.fire.sb40`, whose values equal the built-in ones but which also accepts fuel code 204. Dead fuel moisture is the single value in it, 8% (`fuelmc_g = 0.08`), for every fire; [Fuel moisture](moisture.html) describes the other ways to set it.

To run a batch with different physics, copy that file, edit the copy, and point the batch at it with `--set base_namelist=/full/path/to/your/namelist.input`. The lines the batch fills in itself (dates, run length, grid sizes, time step, ignition, output and restart intervals) are overwritten whatever the file says. What each option does is on [real.exe and namelist.input](real.html) and [The fire model](fire.html).
