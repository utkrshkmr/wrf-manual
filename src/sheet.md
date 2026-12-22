---
title: What the sheet needs
kicker: Before you start
lead: One fire per row. Four facts are required; a few more make the runs better. Extra columns are ignored, so a sheet made for another purpose usually works as it is.
---

## The columns

The header row can be anywhere in the first 30 rows; titles above it are fine. Column names are matched without regard to capitals, spaces or underscores, and any of the names listed is accepted.

### Required

| What | Column name (any of) | Example |
| --- | --- | --- |
| Fire name | `FIRE_NAME`, `Name`, `Fire`, `Incident_Name` | `Canyon` |
| Ignition latitude | `Ignition_Lat`, `Lat`, `Latitude` | `34.439636` |
| Ignition longitude | `Ignition_Lon`, `Lon`, `Longitude` | `-118.735548` |
| Ignition time | `Sim_Start_T0`, `Start_Local`, `Ignition_Local` (California local time) or `Ignition_UTC`, `Start_UTC` | `2025-08-07 13:25` |

### Recommended

| What | Column name (any of) | If it is missing |
| --- | --- | --- |
| End of the simulation | `Sim_End`, `End_Local` or `End_UTC`, `Sim_End_UTC` | 24 hours after ignition |
| Final size in acres | `GIS_ACRES`, `Acres`, `Final_Acres` | the smallest fire area (21.6 km square) is used |
| Year | `YEAR_`, `Year` | taken from the ignition date |
| An ID that is unique in the sheet | `OBJECTID`, `ID` | the row number is used when two fires share a name and year |
| The fire's extent: the box that contains everything it burnt | `Extent_MinLat`, `Extent_MaxLat`, `Extent_MinLon`, `Extent_MaxLon` | the area is estimated from the acres (see below) |

### Optional, per fire

| What | Column name (any of) | Meaning |
| --- | --- | --- |
| Hours to simulate after ignition | `Sim_Hours` | overrides the batch's limit for this fire |
| Fuel map | `Fuel_Layer`, `Fuel` | a layer's short name, such as `lf2023`; the list is in `/projects/academic/negarkhodoe/wrf/static/LAYERS.txt` |
| Leave this fire out | `Skip`, `Exclude` | `yes` or `x` |
| Distance of the ignition point outside the mapped perimeter, in metres | `distance_m` | over 200 m sets the fire aside for review |

## How the sheet is read

- **Times.** A local-time column is read as California time, with daylight saving handled for the date (13:25 in August is 20:25 UTC; 13:25 in January is 21:25 UTC). A UTC column, if present, is used instead. Both date-and-time cells and text such as `2025-08-07 13:25` work.
- **The simulated window.** It starts 2 hours before the ignition, on the hour, so the winds settle before the fire starts. It ends at the sheet's end time, rounded up to the hour, or at the batch's limit (72 hours after ignition unless you change `max_sim_hours`), whichever comes first. The plan says how many fires were cut short.
- **The fire's name on CCR** is the name in capitals with the year: `Canyon` in 2025 becomes `CANYON_2025`. When two rows give the same result (two `River` fires in 2021), the sheet's ID is added: `RIVER_2021_1683`.
- **The simulated area.** With an extent in the sheet, the fire area is that box plus 3 km on every side. Without one, the fire is given room to reach `2 × √(final area)` from the ignition point in every direction, plus 3 km. A fire of 5,000 acres gets about 24 km square. The estimate is generous for most fires and wasteful for the largest; an extent is better.
- **The fuel map** is the newest LANDFIRE release older than the fire's year, so the map shows the land before the fire, not its scar. A release is named for the last year of changes it includes: LF2023 is right for a 2024 fire.
- **Weather** is NOAA's HRRR analysis for each hour, downloaded by each fire's first job and removed once its inputs are made. **Terrain** and **model settings** are the same for every fire and come from the setup, not the sheet.

## When a row is blocked or set aside for review

`plan` puts every row in one of three groups. `ready` rows run. `review` rows can run but someone should look first. `blocked` rows cannot run until the sheet or a setting changes.

| The plan says | Group | What to do |
| --- | --- | --- |
| no ignition latitude/longitude · no ignition time | blocked | Fill in the cells |
| the end time is not after the ignition | blocked | Correct the times |
| ignition … is outside the area the fuel and terrain maps cover | blocked | Check the coordinates (a missing minus sign on the longitude is the usual cause). The maps cover California |
| fire area … is over the limit of 811 | blocked | The fire is too large for the estimate from acres. Add the four extent columns for that row, or give it a `Sim_Hours` and the extent it had reached by then. Raising `max_fire_cells` also works but such runs are very expensive |
| the terrain map is missing under N% of the fire area, over land | blocked | The area crosses the edge of the terrain map (near Oregon or Nevada). Give an extent that stays inside, or ask for a larger terrain map. Sea, and ground outside the fuel map, do not block a fire; the plan only notes them |
| needs about N h of run time even on N nodes | blocked | Shorten the window with `Sim_Hours` |
| no LANDFIRE release older than YEAR is installed | blocked | Ask for that release to be added, or name a layer in a `Fuel` column |
| marked skip in the sheet | blocked | Nothing; that is what the column is for |
| ignition point is N m outside the mapped perimeter | review | The lab's rule excludes ignition points more than 200 m outside the perimeter. Check the point; run it with `--only FIRE` if it is right |
| the fuel map covers only N% of the fire area | review | Much of the area is ocean or outside the map; no fuel there. Usually fine for coastal fires |
| the sheet's year differs from the ignition date | review | Correct whichever is wrong |

The plan also prints notes that block nothing: fires cut short, fires using an older fuel map than the ideal one, fires that need more than one job in a row.

## Worked example: the Tier A sheet

`TierA_first_pass.xlsx` has 75 fires from 2018 to 2025 and 36 columns. Planned on CCR as it stands, with no changes:

| | |
| --- | --- |
| Has everything required | all 75 rows: name, year, ID, acres, ignition point, local start and end |
| Ready | 59 |
| Review | 7: ignition point more than 200 m outside the perimeter (Border 32, Highland, Moc, River ×2, Tick, White) |
| Blocked | 9: seven too large for an area estimated from acres (Antelope, County, Ferguson, Gifford, Park, Ranch, York), two crossing the Oregon edge of the terrain map (Caldwell, Klamathon) |
| Two fires share a name and year | Bear 2024 (554 and 566) and River 2021 (1683 and 1689); the sheet's ID keeps them apart |
| What it does not have | the extent of each fire. Every area is estimated from acres, which is what blocks the seven largest |
| Cut short at 72 h | 26 of the 66 runnable fires burned for longer than 72 hours |
| Older fuel map | 25 fires from 2020 to 2022 use LF2016, because the releases between (LF2019, LF2020) are not installed |

At the default limit of 72 hours after ignition, the 66 runnable fires come to about 881,000 core-hours and 8.7 TB of output, as upper estimates before any test run; each fire's real job is sized from its own measured speed. A limit of 24 hours brings both down to roughly a third.
