---
title: What each check tests
kicker: How it works
lead: Five checks, called gates A to E, stand between a row of the sheet and a finished simulation. Each one runs by itself after the job it belongs to, and a fire goes no further than the first one that fails.
---

## Why gates

A WRF-Fire run can wait a day in the queue and then fail in its first minute: a fuel map from the wrong place, an ignition outside the fire area, an hour of weather missing. Each of those can be found in seconds or minutes, before the expensive job is submitted. So every job in a fire's [chain of three](how.html) is followed by its checks, and the next job is only submitted if they pass.

| Gate | Runs after | Question it answers |
| --- | --- | --- |
| A | W, weather and maps | Do the model inputs make sense on their own? |
| B | W, weather and maps | Do they match LANDFIRE and the elevation map, looked up independently? |
| C | P, start files | Do the start files say what the sheet says? |
| D | P, the two-minute test run | Does the model start cleanly, and how fast is it? |
| E | X, the simulation | How did it end, and did the fire start where and when the sheet says? |

Results for a fire are in one readable file, newest at the bottom:

```text
/projects/academic/negarkhodoe/wrf/batches/myfires/fires/CANYON_2025/gates/GATES.txt
```

## What each gate checks

Each check ends `PASS`, `WARN`, `FAIL` or `INFO`. A gate's result is its worst check. `FAIL` stops that fire before its next job is submitted; `WARN` is recorded and lets it go on. Every gate writes `gate_X.json` (with the facts it measured) and appends to a readable `GATES.txt` beside it.

### Gate A: the inputs make sense on their own

| Check | Fails when |
| --- | --- |
| A01–A05 files, domains, times | missing domains, uneven intervals, domains with different times, or a window that does not cover the record's start to end |
| A06–A09 geometry | grid changes between files, required fields missing, any NaN or Inf, a nest that breaks the parent-ratio rule |
| A10 rank cap | (info) `⌊nx/10⌋ × ⌊ny/10⌋` on the tightest domain; later steps refuse more ranks |
| A11–A13 fire fields | no domain with a fire mesh, `NFUEL_CAT` not filled; `ZSF` not filled is a warning |
| A14–A16 fuel codes | any code that is not Anderson 1–13 or one of the 40 Scott & Burgan codes plus 91–99; under 5% burnable warns; code 204 warns (it needs `nfuelcats = 54`) |
| A17–A18 terrain | `ZSF` outside −100 to 4,500 m; averaged to the atmosphere grid, more than 50 m from `HGT_M` on average warns |
| A19–A21 ignition | ignition outside the fire domain, closer than 2 km to its edge (a warning), or on an unburnable cell |

### Gate B: the inputs match the reference maps

Gate B finds the LANDFIRE pixel under every fire-mesh cell by exact NAD83 Albers geometry (no geogrid involved) and compares codes.

| Check | Result |
| --- | --- |
| B02 fuel agreement | `PASS` ≥ 98% of cells, `WARN` 90–98%, `FAIL` < 90% |
| B03–B04 | the commonest mismatches, and how many come in mirrored pairs (a→b and b→a): many mirrored pairs mean a small shift, few mean different data |
| B05–B06 | reference coverage, burnable share against the reference |
| B07 release scan | agreement with every release in `static/landfire/`: which LANDFIRE year the inputs were made from |
| B08 | reference fuel at the ignition point is burnable |
| B09 terrain | `ZSF` against the elevation layer; RMSE over 15 m warns |

The reference is the layer the plan chose for the fire. Every measured value goes into the JSON, so the thresholds can be tightened later without losing what was measured.

### Gate C: real.exe and the namelists

real.exe must print `SUCCESS`; `max_dom`, grid sizes, `dx`, the fire ratio and the vertical levels must match the inputs; the initial time must be the record's start and the boundaries must reach its end; the fire domain must have `ifire = 2`, `fire_fuel_read = -1` and fire terrain (`ZSF` with non-zero slopes in `wrfinput`); the ignition time and place must be the record's; code 204 needs `nfuelcats ≥ 54`; `fire_fmc_read = 0` needs a non-zero `FMC_G`.

### Gate D: wrf.exe starts cleanly

wrf.exe must print `SUCCESS COMPLETE WRF` after two simulated minutes, and no rank's `rsl.error` may mention CFL, NaN, a segmentation fault or a fatal error. It also measures seconds per coarse step, which is what the simulation job is sized from. The fire has not ignited in the first two minutes, so this rate is a floor; the time limit carries a margin of one half for that.

### Gate E: how the run ended

The ending is classed as **finished**, **domain edge** (the fire reached the fire domain's boundary, which WRF reports as a stop), **crash** or **killed / still running**. Then: history files for every domain, finite values, the first ignited cell within 10 minutes and 1 km of the record, the burnt area at the last output, whether the burnt area reaches within 8 cells of the edge, and whether the output reaches the record's end.

## The shared data

Every fuel and terrain layer lives in one place, and each has a short name that WPS uses to select it:

```text
/projects/academic/negarkhodoe/wrf/static/
  landfire/<LF2016|LF2022|LF2023|LF2024|LF2025>/<FBFM40|FBFM13>/   our conversions of the LANDFIRE downloads
  landfire_ncar/<LFyyyy>/FBFM40/                                     the NCAR copies, to reproduce inputs made with them
  elevation/CA_1s/                                                   1 arc-second California elevation
  WPS_GEOG/                                                          UCAR's standard geography
  LAYERS.txt                                                         every layer with its name
/projects/academic/negarkhodoe/wrf/tables/fire/GEOGRID.TBL           selects each layer by its name
```

Names: `lf2024` is LANDFIRE 2024 FBFM40, `lf2016_fbfm13` LANDFIRE 2016 FBFM13, `ncar_lf2024` the NCAR copy of 2024, `ca_1s` the elevation. The plan picks the fuel layer for each fire (or takes it from the sheet's `Fuel` column) and writes its name into that fire's `namelist.wps`; gate B then compares the inputs against the same layer, so the map WPS used and the map it is checked against are always the same file.

Whoever maintains the folder uses `wrf-static`: with no option it lists every layer; `--plan` shows what `--wire` would do; `--wire` puts each layer in its place (leaving a link at any old path, deleting nothing), rebuilds the table's fuel and terrain entries with every name (the previous table is kept in `tables/fire_previous/`) and writes `LAYERS.txt`; `--check` runs geogrid once per name on a small domain and checks that the fuel it wrote equals the layer read directly. A new LANDFIRE release is added by converting it into `landfire/<LFyyyy>/<product>/` and running `--wire` and `--check` again.


## The code

| File | Role |
| --- | --- |
| `bin/wrf-batch` | the command |
| `lib/wrfgate/sheet.py` | reading `.xlsx` and `.csv` sheets |
| `lib/wrfgate/plan.py` | turning rows into planned runs; every setting and its default |
| `lib/wrfgate/batch.py` | the jobs, the check jobs between them, the budget, the queue, the status table |
| `lib/wrfgate/hrrr.py` | which weather files a window needs, and downloading them |
| `lib/wrfgate/gate_a.py` … `gate_e.py` | the five gates; each also runs on its own with `python3 -m wrfgate.gate_X --help` |
| `lib/wrfgate/geo.py`, `metem.py` | exact map projection, reading the LANDFIRE and elevation layers, reading model inputs |
| `lib/wrfgate/common.py`, `ledger.py` | records, namelists, the ledger |
| `lib/wrfgate/static.py`, `bin/wrf-static` | placing and naming the shared fuel and terrain layers |
| `templates/namelist.input` | the model settings every fire starts from |
| `tests/run_tests.sh` | the end-to-end test on a stand-in cluster |
| `bin/legacy/` | the earlier one-fire-at-a-time commands, kept but no longer on the path |

All of it is in the site's repository under [`tools/wrfgate/`](https://github.com/utkrshkmr/wrf-manual/tree/main/tools/wrfgate).
