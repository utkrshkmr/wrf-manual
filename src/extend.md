---
title: Research inputs: where each change goes
kicker: Advanced · research inputs
lead: Most research questions come down to one of a few kinds of change: the fuel map, how a fuel burns, its moisture, how the fire starts, the terrain under it, or how it talks to the atmosphere. Each has its own page; this one is the map.
---

## The menu

| You want to change | Edit | Where | Kind of change |
| --- | --- | --- | --- |
| [The fuel map (another release, a fuel break, a treated area)](fuelmap.html) | `NFUEL_CAT` | geogrid layer, or `wrfinput_d02` after `real.exe` | Map |
| [How a fuel type burns](fuelprops.html) | a column in `&fuel_categories` | `namelist.fire` | Table |
| [Fuel moisture](moisture.html) | `FMC_G`, `FMC_GC`, `fuelmc_*`, the moisture model | [Fuel moisture](moisture.html) | Map, table or model |
| [Where and when the fire starts](ignitions.html) | `fire_ignition_*` (up to 5 lines) | `&fire` | Namelist |
| [Start from an observed perimeter](ignitions.html#start-from-an-observed-perimeter) | `LFN_HIST`, `fire_is_real_perim` | `wrfinput_d02` + `&fire` | Map |
| [Fine terrain under the fire](terrain.html) | `ZSF` (fire terrain layer) | geogrid layer + `&fire` | Map |
| [Strength of the slope effect](terrain.html#the-slope-effect) | `fire_slope_factor` | `&fire` | Namelist |
| [Which wind drives the spread](coupling.html#which-wind-drives-the-spread) | `fire_wind_height`, `fire_lsm_zcoupling` | `&fire` | Namelist |
| [Fire–atmosphere feedback](coupling.html) | `fire_atm_feedback`, `fire_ext_grnd`, `fire_sfc_flx` | `&fire` | Namelist |
| [A prescribed heat source](coupling.html#a-prescribed-heat-source) | `fire_const_time`, `fire_const_grnhfx`, `fire_const_grnqfx` | `&fire` | Namelist |
| Spotting | `fs_*` | `&fire` | Namelist |
| Weather (another product, a perturbed field) | GRIB or intermediate files | [Phase 3](ungrib.html) | Data |
| Extra output fields | `iofields_filename` | `&time_control` | Output |

## How a change becomes a run

Every change ends up in one of two places, and that decides how a [batch](batch.html) picks it up:

- **A change to the model settings** (`&fire` options in `namelist.input`, columns of `namelist.fire`): copy the template, edit the copy, and plan a batch with `--set base_namelist=/full/path/namelist.input` or `--set namelist_fire=/full/path/namelist.fire`. Every fire in that batch runs with it, and gates C and D check each fire before its simulation is submitted. See [Settings](settings.html#the-model-settings).
- **A different fuel map**: add it as a named layer beside the LANDFIRE releases (`wrf-static --wire` gives it a name), and put that name in the sheet's `Fuel` column for the fires that should use it. Gates A and B check the inputs built from it.
- **A change written into one fire's input files** (a moisture map in `wrfinput_d02`, a perimeter, an edited fuel map for one run): the batch does not do this yet. It builds every fire's inputs itself and does not take edited files. The earlier one-fire-at-a-time commands, which do, are kept in the code under `bin/legacy/`.

A baseline and a variant are two batches with different names, so their results never mix, and each batch's `batch.conf` records the settings it ran with.

## Output for analysis

`iofields_filename = 'fire_out.txt', 'fire_out.txt'` in `&time_control`, with a file such as:

```text
+:h:0:FIRE_AREA,TIGN_G,ROS,FGRNHFX,FGRNQFX,FMC_G,FLAME_LENGTH,ROS_FRONT,UF,VF,LFN
```

adds those fields to the history output of each domain. `-:h:0:` removes fields, which helps when the fire domain's output is large.
