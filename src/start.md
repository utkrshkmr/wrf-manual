---
title: Set up (once)
kicker: Step 1
lead: Three lines in your CCR terminal, once. After that every sheet of fires is run with the same three commands.
toc: no
---

## What you need

- A CCR account in the lab's group (`grp-negarkhodoe`). If you can open `/projects/academic/negarkhodoe`, you have it.
- A terminal on CCR: log in with `ssh` as you normally do, or open a shell from CCR's OnDemand web portal.

## Set up

Copy these three lines into the terminal, with your own name and email in the last one, and press Enter:

```bash
echo 'source /projects/academic/negarkhodoe/wrf/pipeline/current/setup.sh' >> ~/.bashrc
source /projects/academic/negarkhodoe/wrf/pipeline/current/setup.sh
wrf-me --name "Your Name" --email you@buffalo.edu
```

- The first line makes the commands available every time you log in. The second makes them available now.
- The third saves your name and email. Everything you start is recorded under your name, and the cluster emails you when each fire's simulation ends or fails.

## Check it worked

```bash
wrf-batch status
```

You should see a list of batches, or the line `no batches yet`.

| If you see | Do this |
| --- | --- |
| `command not found` | Run the second line again, or log out and back in |
| `no profile for …` | Run the `wrf-me` line again |
| `Permission denied` | Your account is not in the lab's group yet: ask the lab |

## Emails

By default you get an email when a fire's simulation ends or fails (not for the short preparation jobs). To change that:

```bash
wrf-me --mail ALL
wrf-me --mail NONE
wrf-me --mail END,FAIL
```

## Next

- [Run a sheet of fires](batch.html).
- Not sure your sheet has what is needed? See [What the sheet needs](sheet.html).
- Prefer to be guided? The [AI chat helper](skill.html) walks you through it, one command at a time.
