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
- The third saves your name. Everything you start is recorded under it. (You also give an email address each time you submit fires; notices go there.)

## Check it worked

```bash
wrf-batch check
```

It looks at everything you need (your profile, the shared folders, the maps, the programs) and prints one line for each, with a tick or a cross. The last line should say `ready`.

| If you see | Do this |
| --- | --- |
| `command not found` | Run the second line again, or log out and back in |
| `no profile for …` | Run the `wrf-me` line again |
| `Permission denied`, or a cross on a line about folders, the ledger or weather | The shared folders are not open to you yet. Send the output to whoever maintains the setup |

## Emails

Each time you submit fires you give an address with `--email`. The cluster writes to it when each job of a fire starts, ends or fails. [Run a sheet of fires](batch.html#3-submit) shows how to get fewer messages.

## Next

- [Run a sheet of fires](batch.html).
- Not sure your sheet has what is needed? See [What the sheet needs](sheet.html).
- Prefer to be guided? The [AI chat helper](skill.html) walks you through it, one command at a time.
