---
title: Run a sheet of wildfires on CCR
kicker: WRF-Fire on UB CCR
lead: Give it a spreadsheet with one fire per row. It checks every row, tells you what the whole set will cost, and then runs each fire by itself on the cluster, with a check after every step. No programming, and nothing to babysit.
toc: no
---

<div class="cards" markdown="0">
<a class="card" href="start.html"><span class="k">Step 1 · once</span><h3>Set up</h3><p>Three lines in your CCR terminal.</p></a>
<a class="card" href="batch.html"><span class="k">Step 2</span><h3>Run a sheet of fires</h3><p>Four commands: plan, weather, submit, status.</p></a>
<a class="card" href="sheet.html"><span class="k">Before you start</span><h3>What the sheet needs</h3><p>The columns, and what to do about rows that cannot run.</p></a>
<a class="card" href="status.html"><span class="k">While it runs</span><h3>Follow it and fix what stops</h3><p>The status table, and what each note means.</p></a>
<a class="card" href="settings.html"><span class="k">Optional</span><h3>Settings</h3><p>How long to simulate, how large an area, which nodes.</p></a>
<a class="card" href="skill.html"><span class="k">Help</span><h3>AI chat helper</h3><p>Paste one block into any AI chat and it guides you, one command at a time.</p></a>
</div>

## The whole thing: a folder, a sheet, four commands

```bash
mkdir /projects/academic/negarkhodoe/wrf/batches/myfires
wrf-batch plan myfires
wrf-batch weather myfires
wrf-batch submit myfires --budget 20000 --only CANYON_2025,LONG_2024
wrf-batch status myfires
```

| Command | What it does | Does it use cluster time? |
| --- | --- | --- |
| `plan` | Reads the sheet you put in the batch's folder, checks every row, sizes each fire's area and run, and prints what can run, what cannot and why, and the total cost | No |
| `weather` | Downloads the weather files the plan needs and locks them | No (it runs where you type it) |
| `submit` | Starts the fires. Each one then moves through its steps by itself | Yes, up to the budget you give |
| `status` | One line per fire: where it is, how far the simulation has got, which checks passed, why it stopped | No |

{{fig:batchflow|**What happens to each fire after `submit`.** Three jobs in a row, each followed by a check. The details are on [What happens to each fire](how.html).}}

## What you get

For each fire that finishes, a folder with the model output and a record of every check:

```text
/projects/academic/negarkhodoe/wrf/batches/myfires/fires/CANYON_2025/
  run/wrfout_d02_*        the fire area, every 15 minutes: fire perimeter, heat, winds
  run/wrfout_d01_*        the wider weather, hourly
  gates/GATES.txt         every check and its result, in plain text
  fire.yaml               the fire's facts as the model was given them
```

## More

- [What happens to each fire](how.html) and [what each check tests](gates.html), for those who want the details.
- The [research inputs](extend.html) you can change (fuel moisture, fuel maps, ignitions, terrain, coupling) and [how WRF-Fire works](env.html), program by program.

The site and its code are at [github.com/utkrshkmr/wrf-manual](https://github.com/utkrshkmr/wrf-manual).
