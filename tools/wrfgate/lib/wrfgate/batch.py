"""wrf-batch: run a whole sheet of fires as Slurm jobs, with every gate, and no step done by hand.

  plan SHEET [--name N] [--conf FILE] [--set k=v]   read the sheet, check every fire, write the plan (nothing is run)
  weather NAME [--only IDS]                         download the weather files the plan needs (login node)
  submit NAME --email YOU [--only IDS] [--rows N,N-M] [--status ready|review|all] [--include-review] [--max-active N] [--dry-run]
  status NAME                                       where every fire is
  retry NAME ID                                     start a failed fire's current stage again
  stop NAME [ID]                                    cancel the jobs of one fire, or of the whole batch

Each fire moves through three stages, each a Slurm job followed by a small job that checks it and submits the next:
  W  weather and map files (WPS, one core)     -> gates A and B
  P  start files and a short test run (1 node) -> gates C and D, which also measures the speed
  X  the simulation (whole nodes, resumed from restart files if it needs more than one job) -> gate E
A fire stops at the first gate that fails; the others carry on."""
import argparse
import csv
import datetime as _dt
import fcntl
import glob
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from .common import ROOT, RELEASE, ledger_append, read_record, write_record, get_namelist, set_namelist, split_assignments, sha256_file, now
from . import sheet, hrrr, nodes
from . import plan as planner

HOME = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ACTIVE = {"PENDING", "RUNNING", "CONFIGURING", "COMPLETING", "REQUEUED", "SUSPENDED", "RESIZING"}
STAGES = {"W": "weather and maps", "P": "start files and test run", "X": "simulation"}
T = "%Y-%m-%d %H:%M"


# ---------------------------------------------------------------- small helpers
def say(*a):
    print(*a, flush=True)


# ---------------------------------------------------------------- how things look on the terminal
TTY = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
UTF = "utf" in (getattr(sys.stdout, "encoding", "") or "").lower()
SYM = {"ok": "✓" if UTF else "+", "bad": "✗" if UTF else "x", "warn": "!", "dot": "•" if UTF else "-", "arrow": "→" if UTF else "->", "bar": "━" if UTF else "="}
COL = {"ready": "32", "done": "32", "running": "36", "pending": "36", "queued": "36", "waiting": "33", "review": "33", "held": "33",
       "stopped": "33", "blocked": "31", "failed": "31"}


def c(s, code):
    return f"\033[{code}m{s}\033[0m" if TTY else s


def title(text):
    say()
    say(c(f"{SYM['bar'] * 2} {text} {SYM['bar'] * max(3, 76 - len(text))}", "1;36"))


def good(s):
    say(c(f"  {SYM['ok']} ", "32") + s)


def warn(s):
    say(c(f"  {SYM['warn']} ", "33") + s)


def bad(s):
    say(c(f"  {SYM['bad']} ", "31") + s)


def info(s):
    say(f"  {SYM['dot']} {s}")


def nxt(*lines):
    say()
    say(c("Next", "1"))
    for ln in lines:
        say(f"  {SYM['arrow']} {ln}")


def pretty(text):
    """Colour a plain report for the terminal: state words and section headings. The files keep the plain text."""
    if not TTY:
        return text
    out = []
    for ln in text.split("\n"):
        if ln and not ln.startswith(" ") and (ln.endswith(":") or ln.startswith(("Batch ", "FIRE ", "ROW "))):
            ln = c(ln, "1")
        ln = re.sub(r"(?<![\w-])(" + "|".join(COL) + r")(?![\w-])", lambda m: c(m.group(1), COL[m.group(1)]), ln)
        ln = re.sub(r"\b([A-E]):P\b", lambda m: m.group(1) + ":" + c("P", "32"), ln)
        ln = re.sub(r"\b([A-E]):F\b", lambda m: m.group(1) + ":" + c("F", "31"), ln)
        ln = re.sub(r"\b([A-E]):W\b", lambda m: m.group(1) + ":" + c("W", "33"), ln)
        out.append(ln)
    return "\n".join(out)


def parse_rows(text):
    """'5,8-12' -> {5, 8, 9, 10, 11, 12} (row numbers as the plan prints them)."""
    out = set()
    for part in str(text).split(","):
        part = part.strip()
        if not part:
            continue
        m = re.match(r"^(\d+)(?:\s*-\s*(\d+))?$", part)
        if not m:
            raise SystemExit(f"--rows: '{part}' is not a row number or a range such as 8-12")
        lo, hi = int(m.group(1)), int(m.group(2) or m.group(1))
        out.update(range(min(lo, hi), max(lo, hi) + 1))
    return out


def saved_weather(name, fid=None):
    """The fires whose weather is kept (a set of names, or {'all'}); with fid, whether that fire's is."""
    s = set(budget(name).get("save_weather", []))
    return s if fid is None else ("all" in s or fid in s)


def bdir(name):
    return os.path.join(ROOT, "batches", name)


def fdir(name, fid):
    return os.path.join(bdir(name), "fires", fid)


def load_plan(name):
    p = os.path.join(bdir(name), "plan.json")
    if not os.path.exists(p):
        raise SystemExit(f"no batch called {name}. Make the folder {bdir(name)}, put the sheet in it, then: wrf-batch plan {name}")
    d = json.load(open(p))
    for e in d["fires"]:
        for k in ("ignition", "start", "end"):
            if e.get(k):
                e[k] = _dt.datetime.fromisoformat(e[k])
    return dict(planner.DEFAULTS, **d["conf"]), d["fires"]


def save_plan(name, cfg, fires, meta):
    os.makedirs(bdir(name), exist_ok=True)
    out = []
    for e in fires:
        d = dict(e)
        for k in ("ignition", "start", "end"):
            if d.get(k):
                d[k] = d[k].isoformat()
        out.append(d)
    pj = os.path.join(bdir(name), "plan.json")          # written whole, then swapped in: running jobs read this file
    with open(pj + ".tmp", "w") as f:
        json.dump(dict(meta, conf=cfg, fires=out), f, indent=1)
    os.replace(pj + ".tmp", pj)
    with open(os.path.join(bdir(name), "plan.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=planner.COLUMNS)
        w.writeheader()
        for e in fires:
            w.writerow(planner.as_row(e))


class Lock:
    def __init__(self, path):
        self.path = path

    def __enter__(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.f = open(self.path, "a+")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def state(name, fid):
    p = os.path.join(fdir(name, fid), "state.json")
    return json.load(open(p)) if os.path.exists(p) else None


def put_state(name, fid, st, event=None, **more):
    st.update(more)
    if event:
        st.setdefault("history", []).append(dict(t=now(), event=event, **{k: v for k, v in more.items() if k in ("stage", "status", "detail", "job")}))
    p = os.path.join(fdir(name, fid), "state.json")
    with open(p + ".tmp", "w") as f:
        json.dump(st, f, indent=1, default=str)
    os.replace(p + ".tmp", p)
    return st


def log(event, **kw):
    try:
        ledger_append(dict(event=event, **{k: str(v) for k, v in kw.items()}))
    except OSError as ex:
        raise SystemExit(f"cannot write the ledger ({ex}); nothing was done")


def person():
    import getpass
    p = os.path.join(ROOT, "people", getpass.getuser(), "profile.conf")
    d = {}
    if os.path.exists(p):
        for line in open(p):
            if "=" in line and not line.startswith("#"):
                k, v = line.strip().split("=", 1)
                d[k] = v
    return d


def run_cmd(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def slurm_state(jobs):
    """{job id: (STATE, elapsed seconds, cpus)} from squeue, then sacct."""
    out = {}
    jobs = [str(j) for j in jobs if j]
    if not jobs:
        return out
    try:
        for line in run_cmd(["squeue", "-h", "-j", ",".join(jobs), "-o", "%i|%T|%M|%C"], timeout=60).stdout.splitlines():
            p = line.split("|")
            if len(p) >= 2:
                out[p[0]] = (p[1], None, None)
        rest = [j for j in jobs if j not in out]
        if rest:
            for line in run_cmd(["sacct", "-n", "-P", "-X", "-j", ",".join(rest), "-o", "JobID,State,ElapsedRaw,AllocCPUS"], timeout=60).stdout.splitlines():
                p = line.split("|")
                if len(p) >= 4 and p[0] in rest:
                    out[p[0]] = (p[1].split()[0] if p[1] else "UNKNOWN", int(p[2] or 0), int(p[3] or 0))
    except Exception:
        pass
    return out


def put(text, name, value, group):
    try:
        return set_namelist(text, name, value)
    except KeyError:
        text = split_assignments(text)
        return re.sub(rf"(&{group}\b[^\n]*\n)", rf"\1 {name} = {value},\n", text, count=1, flags=re.I)


# ---------------------------------------------------------------- namelists
def keys_for(e):
    m = re.search(r"/landfire(_ncar)?/(LF20\d\d)/(FBFM40|FBFM13)/?$", e["fuel_layer"])
    if not m:
        raise SystemExit(f"{e['id']}: fuel layer {e['fuel_layer']} is not under static/landfire/<LFyyyy>/<FBFM40|FBFM13>")
    fk = ("ncar_" if m.group(1) else "") + m.group(2).lower() + ("_fbfm13" if m.group(3) == "FBFM13" else "")
    return fk, os.path.basename(e["terrain_layer"].rstrip("/")).lower()


def dims(e):
    fx, fy = [int(v) for v in e["fire_cells"].split("x")]
    ox, oy = [int(v) for v in e["outer_cells"].split("x")]
    return ox, oy, fx, fy


def parent_start(e, cfg):
    ox, oy, fx, fy = dims(e)
    r = int(cfg["fire_ratio"])
    return (ox - (fx - 1) // r) // 2 + 1, (oy - (fy - 1) // r) // 2 + 1


def namelist_wps(e, cfg, start, end, max_dom=2):
    ox, oy, fx, fy = dims(e)
    i, j = parent_start(e, cfg)
    fk, tk = keys_for(e)
    s, en, m = f"{start:%Y-%m-%d_%H:%M:%S}", f"{end:%Y-%m-%d_%H:%M:%S}", cfg["fire_mesh_ratio"]
    return f"""&share
 wrf_core = 'ARW', max_dom = {max_dom},
 start_date = '{s}','{s}',
 end_date   = '{en}','{s}',
 interval_seconds = 3600, io_form_geogrid = 2,
 subgrid_ratio_x = 0, {m}, subgrid_ratio_y = 0, {m},
/
&geogrid
 parent_id = 1, 1,  parent_grid_ratio = 1, {cfg['fire_ratio']},
 i_parent_start = 1, {i},  j_parent_start = 1, {j},
 e_we = {ox}, {fx},  e_sn = {oy}, {fy},
 geog_data_res = '{fk}+default', '{tk}+{fk}+default',
 dx = {cfg['outer_dx_m']}, dy = {cfg['outer_dx_m']}, map_proj = 'lambert',
 ref_lat = {e['center_lat']}, ref_lon = {e['center_lon']},
 truelat1 = {e['center_lat']}, truelat2 = {e['center_lat']}, stand_lon = {e['center_lon']},
 geog_data_path = '{ROOT}/static/WPS_GEOG/',
 opt_geogrid_tbl_path = '{ROOT}/tables/fire/'
/
&ungrib
 out_format = 'WPS', prefix = 'FILE',
/
&metgrid
 fg_name = 'FILE', io_form_metgrid = 2,
 opt_metgrid_tbl_path = '{ROOT}/tables/fire/'
/
"""


def namelist_input(e, cfg, start=None, restart=False, run_minutes=None, history=True, restart_minutes=None):
    """The fire's namelist.input from the base namelist. start: where this job begins (a restart time);
    run_minutes: a short test run."""
    base = cfg.get("base_namelist") or os.path.join(HOME, "templates", "namelist.input")
    nl = open(planner.root_path(base)).read()
    ox, oy, fx, fy = dims(e)
    i, j = parent_start(e, cfg)
    r = int(cfg["fire_ratio"])
    fdx = cfg["outer_dx_m"] / r
    t0, t1, ti = e["start"], e["end"], e["ignition"]
    s = start or t0
    two = lambda a, b: f"{a}, {b}"
    try:
        g = lambda n: float((get_namelist(nl, n) or ["0", "0"])[-1])
        ign_len = max(1, int(g("fire_ignition_end_time1") - g("fire_ignition_start_time1")))
    except ValueError:
        ign_len = 60
    if run_minutes:
        rem = _dt.timedelta(minutes=run_minutes); stop = s + rem
    else:
        rem = t1 - s; stop = t1
    sec = int(rem.total_seconds())
    sets = [("time_control", "run_days", sec // 86400), ("time_control", "run_hours", sec % 86400 // 3600),
            ("time_control", "run_minutes", sec % 3600 // 60), ("time_control", "run_seconds", sec % 60)]
    for k, fmt in [("year", "%Y"), ("month", "%m"), ("day", "%d"), ("hour", "%H"), ("minute", "%M"), ("second", "%S")]:
        sets += [("time_control", f"start_{k}", two(s.strftime(fmt), s.strftime(fmt))),
                 ("time_control", f"end_{k}", two(stop.strftime(fmt), stop.strftime(fmt)))]
    hist = int(cfg["history_minutes"])
    sets += [("time_control", "interval_seconds", 3600),
             ("time_control", "history_interval", two(60, hist) if history else two(99999, 99999)),
             ("time_control", "restart", ".true." if restart else ".false."),
             ("time_control", "restart_interval", int(restart_minutes or 99999)),
             ("domains", "max_dom", 2), ("domains", "time_step", int(cfg["time_step_s"])),
             ("domains", "e_we", two(ox, fx)), ("domains", "e_sn", two(oy, fy)),
             ("domains", "dx", two(cfg["outer_dx_m"], f"{fdx:g}")), ("domains", "dy", two(cfg["outer_dx_m"], f"{fdx:g}")),
             ("domains", "parent_grid_ratio", two(1, r)), ("domains", "parent_time_step_ratio", two(1, r)),
             ("domains", "i_parent_start", two(1, i)), ("domains", "j_parent_start", two(1, j)),
             ("domains", "sr_x", two(0, cfg["fire_mesh_ratio"])), ("domains", "sr_y", two(0, cfg["fire_mesh_ratio"])),
             ("fire", "ifire", "0, 2"), ("fire", "fire_fuel_read", "-1, -1"), ("fire", "fire_num_ignitions", "0, 1"),
             ("fire", "fire_ignition_start_lat1", two(0, e["ignition_lat"])), ("fire", "fire_ignition_end_lat1", two(0, e["ignition_lat"])),
             ("fire", "fire_ignition_start_lon1", two(0, e["ignition_lon"])), ("fire", "fire_ignition_end_lon1", two(0, e["ignition_lon"])),
             ("fire", "fire_ignition_start_time1", two(0, int((ti - t0).total_seconds()))),
             ("fire", "fire_ignition_end_time1", two(0, int((ti - t0).total_seconds()) + ign_len))]
    for grp, k, val in sets:
        nl = put(nl, k, str(val), grp)
    return nl


# ---------------------------------------------------------------- plan
OURS = ("plan.csv",)


def find_sheet(arg):
    """The sheet and the batch name from what the user gave: a batch name or a folder (the one sheet in it; the
    folder's name is the batch's name), or a sheet file."""
    folder = arg if os.path.isdir(arg) else (bdir(arg) if os.sep not in arg and os.path.isdir(bdir(arg)) else None)
    if folder is None:
        if not os.path.isfile(arg):
            raise SystemExit(f"no such file or folder: {arg}\n(make a folder {os.path.join(ROOT, 'batches')}/NAME, put the sheet in it, then: wrf-batch plan NAME)")
        return arg, None
    folder = os.path.abspath(folder)
    c = sorted(f for f in os.listdir(folder) if f.lower().endswith((".xlsx", ".xlsm", ".csv")) and f not in OURS
               and not f.startswith(("~$", ".", "sheet.")))
    if not c and any(f.startswith("sheet.") for f in os.listdir(folder)):
        c = sorted(f for f in os.listdir(folder) if f.startswith("sheet."))
    if len(c) != 1:
        raise SystemExit(f"{folder}: expected one sheet (.xlsx or .csv) in the folder, found {len(c)}" + (": " + ", ".join(c) if c else ""))
    return os.path.join(folder, c[0]), os.path.basename(folder)


def cmd_plan(a):
    a.sheet, from_folder = find_sheet(a.sheet)
    rows, found, unknown = sheet.read(a.sheet)
    name = a.name or from_folder or re.sub(r"[^A-Za-z0-9_]+", "_", os.path.splitext(os.path.basename(a.sheet))[0]).strip("_")
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$", name):
        raise SystemExit(f"batch name '{name}': use letters, digits, _ . - only (rename the folder)")
    # lab-wide settings, then this batch's own from an earlier plan (so they stick), then --conf and --set
    cfg = planner.load_conf(os.path.join(ROOT, "batch.conf"), os.path.join(bdir(name), "batch.conf"), a.conf)
    for kv in a.set or []:
        k, v = kv.split("=", 1)
        if k not in planner.DEFAULTS:
            raise SystemExit(f"unknown setting {k}")
        d = planner.DEFAULTS[k]
        cfg[k] = int(float(v)) if isinstance(d, int) else (float(v) if isinstance(d, float) else v)
    for k, dflt in (("base_namelist", "namelist.input"), ("namelist_fire", "namelist.fire.sb40")):
        v = str(cfg[k]).strip()
        f = planner.root_path(v) if v else os.path.join(HOME, "templates", dflt)
        if v.lower() != "none" and not os.path.isfile(f):
            raise SystemExit(f"setting {k}: no such file {f}")
    fires = planner.build(rows, cfg)
    old = {}
    if os.path.exists(os.path.join(bdir(name), "plan.json")):
        _, prev = load_plan(name)
        old = {e["id"]: e for e in prev if state(name, e["id"])}
    wdir = planner.root_path(cfg["weather_dir"])
    _, listed = planner.releases_available(cfg)
    for k, e in enumerate(fires):
        if e["id"] in old:
            fires[k] = old[e["id"]]; fires[k].setdefault("notes", [])
            if "already started: plan kept as it was" not in fires[k]["notes"]:
                fires[k]["notes"].append("already started: plan kept as it was")
            continue
        if e["status"] == "blocked":
            continue
        cov = planner.coverage(e)
        e["coverage"] = cov
        t, tl = cov.get("terrain_layer"), cov.get("terrain_missing_on_land")
        if isinstance(t, float) and t < 100:
            if tl is None or tl > 0.5:
                e["blocked"].append(f"the terrain map is missing under {(100 - t if tl is None else tl):.0f}% of the fire area, over land (the area crosses the map's edge)")
            elif t < 99.5:
                e["notes"].append(f"{100 - t:.0f}% of the fire area is sea or outside the fuel map; the terrain map has nothing there")
        f = cov.get("fuel_layer")
        if isinstance(f, float) and f < 80:
            e["review"].append(f"the fuel map covers only {f:.0f}% of the fire area")
        elif isinstance(f, float) and f < 99.5:
            e["notes"].append(f"the fuel map has no data under {100 - f:.0f}% of the fire area (ocean or outside the map): no fuel there")
        e["weather_missing"] = len(hrrr.missing(wdir, e["start"], e["end"]))
        e["status"] = "blocked" if e["blocked"] else ("review" if e["review"] else "ready")
    meta = dict(name=name, sheet=os.path.abspath(a.sheet), sheet_sha256=sha256_file(a.sheet), planned=now(), release=RELEASE,
                columns_used=found, columns_ignored=unknown)
    os.makedirs(bdir(name), exist_ok=True)
    log("batch_plan", batch=name, sheet=a.sheet, sha256=meta["sheet_sha256"][:16], fires=len(fires))
    if os.path.dirname(os.path.abspath(a.sheet)) != os.path.abspath(bdir(name)):
        shutil.copy2(a.sheet, os.path.join(bdir(name), "sheet" + os.path.splitext(a.sheet)[1]))
    save_plan(name, cfg, fires, meta)
    with open(os.path.join(bdir(name), "batch.conf"), "w") as f:
        f.write(f"# Settings this plan was made with ({now()}). To change one: wrf-batch plan SHEET --name {name} --set key=value\n"
                f"# What each one means: wrf-batch settings {name}\n")
        for k in planner.DEFAULTS:
            f.write(f"{k} = {cfg[k]}\n")
    txt = summary(name, cfg, fires, found, unknown, listed)
    open(os.path.join(bdir(name), "PLAN.txt"), "w").write(txt)
    title(f"Plan for batch {name}")
    info(f"sheet   {a.sheet}")
    info(f"folder  {bdir(name)}")
    info("nothing is started by a plan; it can be made again at any time")
    say()
    say(pretty(txt))
    r = sorted((e for e in fires if e["status"] == "ready"), key=lambda e: e["est_core_h"])
    out_gb = sum(e.get("est_output_gb", 0) for e in fires if e["status"] != "blocked")
    free_gb = shutil.disk_usage(bdir(name)).free / 1e9
    if out_gb > free_gb:
        say()
        warn(f"disk: the runnable fires would write about {out_gb:,.0f} GB and {free_gb:,.0f} GB are free. Fires are only started while there is room for them; "
             f"the rest will stop with 'not enough disk space' until space is freed.")
    if r:
        nxt(f"try two small fires first   wrf-batch submit {name} --email YOU@buffalo.edu --only {','.join(e['id'] for e in r[:2])}",
            f"or pick by row number       wrf-batch submit {name} --email YOU@buffalo.edu --rows {r[0]['row']}",
            f"or every ready fire         wrf-batch submit {name} --email YOU@buffalo.edu --status ready")


def summary(name, cfg, fires, found, unknown, listed=True):
    L = [f"Batch {name}: {len(fires)} fires in the sheet", ""]
    by = {s: [e for e in fires if e["status"] == s] for s in ("ready", "review", "blocked")}
    L.append(f"  ready    {len(by['ready']):3d}   can be submitted")
    L.append(f"  review   {len(by['review']):3d}   runnable, but someone should look first (submit them with --include-review)")
    L.append(f"  blocked  {len(by['blocked']):3d}   cannot run as the sheet stands")
    ok = by["ready"] + by["review"]
    if ok:
        hrs = set()
        for e in ok:
            hrs.update(hrrr.hours(e["start"], e["end"]))
        wdir, miss = planner.root_path(cfg["weather_dir"]), set()
        for e in ok:
            miss.update(hrrr.missing(wdir, e["start"], e["end"]))
        miss = len(miss)
        L += ["", f"For the {len(ok)} runnable fires (upper estimates, before any test run):",
              f"  simulated time     {sum(e['run_h'] for e in ok):,.0f} h in all; longest {max(e['run_h'] for e in ok):.0f} h",
              f"  compute            about {sum(e['est_core_h'] for e in ok):,.0f} core-hours; largest single fire {max(e['est_core_h'] for e in ok):,.0f}",
              f"  nodes per fire     " + ", ".join(f"{n} node{'s' if n > 1 else ''}: {c} fires" for n, c in sorted({n: sum(1 for e in ok if e['nodes'] == n) for n in {e['nodes'] for e in ok}}.items())),
              f"  output             about {sum(e['est_output_gb'] for e in ok) / 1000:,.1f} TB of history files",
              f"  weather            {len(hrs):,} hourly files, about {len(hrs) * 0.4 / 1000:,.2f} TB; {miss:,} of them not here now" + ("" if int(cfg["keep_weather"]) else " (each fire downloads its own when it starts and removes it after)"),
              f"  fuel maps          " + ", ".join(f"{k}: {v}" for k, v in sorted(_count(e.get('fuel') for e in ok).items())),
              f"  weather versions   " + ", ".join(f"{k}: {v}" for k, v in sorted(_count(e.get('hrrr') for e in ok).items()))]
        cut = [e for e in ok if any("window cut" in n for n in e["notes"])]
        stale = [e for e in ok if any("fuel map LF" in n for n in e["notes"])]
        est = [e for e in ok if e.get("extent", "").startswith("estimated")]
        if cut:
            L.append(f"  cut short          {len(cut)} fires run for {cfg['max_sim_hours']} h after ignition instead of the sheet's longer window")
        if stale:
            L.append(f"  older fuel map     {len(stale)} fires use a fuel map older than the release just before them")
        if est:
            L.append(f"  area by estimate   {len(est)} fires have their simulated area sized from acres (no extent in the sheet)")
        if not listed:
            L.append("  (the fuel maps could not be listed here; the releases in the settings were assumed)")
    L += ["", "Every fire (times are UTC):",
          f"{'ROW':>4}  {'FIRE':<26} {'STATUS':<8} {'FROM':<16} {'HOURS':>5} {'AREA km':>8} {'NODES':>5} {'CORE-H':>8} {'OUT GB':>7}  FUEL"]
    for e in sorted(fires, key=lambda e: e.get("row", 0)):
        if e.get("start"):
            L.append(f"{e['row']:>4}  {e['id']:<26} {e['status']:<8} {e['start']:%Y-%m-%d %H:%M} {e.get('run_h', 0):>5.0f} {str(e.get('fire_km', '-')):>8} "
                     f"{str(e.get('nodes', '-')):>5} {e.get('est_core_h', 0):>8,.0f} {e.get('est_output_gb', 0):>7,.0f}  {e.get('fuel', '-')}")
        else:
            L.append(f"{e['row']:>4}  {e['id']:<26} {e['status']:<8} {'-':<16} {'-':>5} {'-':>8} {'-':>5} {'-':>8} {'-':>7}  -")
    for s in ("blocked", "review"):
        if by[s]:
            L += ["", f"{s.capitalize()}:"]
            for e in by[s]:
                L.append(f"  {e['id']:<26} row {e['row']:<4} " + " | ".join(e["blocked"] + e["review"]))
    L += ["", f"Columns used: " + ", ".join(f"{v}" for v in found.values()),
          f"Full plan, one line per fire: {os.path.join(bdir(name), 'plan.csv')}"]
    return "\n".join(L) + "\n"


def _count(it):
    d = {}
    for x in it:
        d[x] = d.get(x, 0) + 1
    return d


# ---------------------------------------------------------------- weather
def lock_weather(wdir, paths, log=say):
    """Make weather files read-only and record each one's size and SHA-256 in MANIFEST.sha256 (once per file)."""
    man = os.path.join(wdir, "MANIFEST.sha256")
    os.makedirs(wdir, exist_ok=True)
    with Lock(os.path.join(wdir, ".manifest.lock")):
        have = {}
        if os.path.exists(man):
            for line in open(man):
                p_ = line.rstrip("\n").split("  ", 2)
                if len(p_) == 3:
                    have[p_[2]] = (p_[0], int(p_[1]))
        n = 0
        with open(man, "a") as f:
            for p in sorted(paths):
                rel = os.path.relpath(p, wdir)
                if rel in have:
                    continue
                f.write(f"{sha256_file(p)}  {os.path.getsize(p)}  {rel}\n"); f.flush()
                n += 1
                try:
                    os.chmod(p, 0o444)
                except OSError:
                    pass                      # someone else's file: recorded, left as it is
    return n


def verify_weather(wdir, paths):
    """Files whose size or checksum no longer matches the manifest, and files not in it."""
    man, have = os.path.join(wdir, "MANIFEST.sha256"), {}
    if os.path.exists(man):
        for line in open(man):
            p_ = line.rstrip("\n").split("  ", 2)
            if len(p_) == 3:
                have[p_[2]] = (p_[0], int(p_[1]))
    changed, unlisted = [], []
    for p in sorted(paths):
        rel = os.path.relpath(p, wdir)
        if rel not in have:
            unlisted.append(rel)
        elif os.path.getsize(p) != have[rel][1] or sha256_file(p) != have[rel][0]:
            changed.append(rel)
    return changed, unlisted


def cmd_weather(a):
    from concurrent.futures import ThreadPoolExecutor
    cfg, fires = load_plan(a.name)
    only = set(a.only.split(",")) if a.only else None
    if a.save:
        pick = {x.strip() for x in a.save.split(",") if x.strip()}
        unknown = pick - {e["id"] for e in fires} - {"all"}
        if unknown:
            raise SystemExit(f"not in the plan: {', '.join(sorted(unknown))}")
        with Lock(os.path.join(bdir(a.name), ".budget.lock")):
            b = budget(a.name)
            b["save_weather"] = sorted(set(b.get("save_weather", [])) | pick)
            save_budget(a.name, b)
        only = None if "all" in pick else pick
        log("batch_weather_save", batch=a.name, fires=",".join(sorted(pick)))
    wdir = planner.root_path(cfg["weather_dir"])
    title(f"Weather for batch {a.name}" + (f" ({', '.join(sorted(only))})" if only else ""))
    need, hours_all = set(), set()
    for e in fires:
        if e["status"] == "blocked" or (only and e["id"] not in only):
            continue
        need.update(hrrr.missing(wdir, e["start"], e["end"]))
        hours_all.update(hrrr.hours(e["start"], e["end"]))
    need = sorted(need)
    present = [hrrr.find(wdir, t_)[0] for t_ in sorted(hours_all)]
    present = [p for p in present if p]
    os.makedirs(wdir, exist_ok=True)
    free = shutil.disk_usage(wdir).free / 1e9
    say(f"{len(hours_all)} hourly weather files needed; {len(present)} here, {len(need)} to download into {wdir} "
        f"(about {len(need) * 0.4:.0f} GB; {free:,.0f} GB free there)")
    kept = saved_weather(a.name)
    info("kept after use: " + ("every fire's" if "all" in kept else (", ".join(sorted(kept)) if kept else "none (each fire's weather is removed once its inputs pass their checks)")))
    if a.remove:
        keep = set(a.keep.split(",")) if a.keep else set()
        log("batch_weather_remove", batch=a.name, only=a.only or "", keep=a.keep or "")
        n = 0
        for e in fires:
            if (only and e["id"] not in only) or e["id"] in keep:
                continue
            n += prune_weather(a.name, e["id"], cfg, fires, keep_for=keep)
        say(f"removed {n} weather files; {shutil.disk_usage(wdir).free / 1e9:,.0f} GB free now" + (f"; kept those of {', '.join(sorted(keep))}" if keep else ""))
        return
    if a.verify:
        changed, unlisted = verify_weather(wdir, present)
        say(f"checked {len(present)} files against the manifest: {len(changed)} changed, {len(unlisted)} not locked yet")
        for c in changed[:40]:
            say("  CHANGED  " + c)
        if changed:
            raise SystemExit(2)
        return
    if a.check:
        return
    if need and free < len(need) * 0.45 + 20 and not a.force:
        raise SystemExit(f"not enough room: about {len(need) * 0.45:.0f} GB needed, {free:,.0f} GB free. Free some space, "
                         f"plan fewer hours (--set max_sim_hours=24), or add --force")
    log("batch_weather", batch=a.name, files=len(need), only=a.only or "")
    bad, done = [], [0]
    mu = threading.Lock()

    def one(t_):
        p, lead = hrrr.fetch(wdir, t_, log=say)
        with mu:
            done[0] += 1
            say(f"  [{done[0]}/{len(need)}] {t_:%Y-%m-%d %H}:00 UTC  " + ("ok" if p else "NOT AVAILABLE"))
        if p:
            lock_weather(wdir, [p])
        else:
            with mu:
                bad.append(t_)
    if need:
        with ThreadPoolExecutor(max_workers=max(1, int(a.jobs))) as ex:
            list(ex.map(one, need))
    n = lock_weather(wdir, present)
    say(f"done: {len(need) - len(bad)} downloaded, {len(bad)} not available; every file here is read-only and listed with its checksum in "
        f"{os.path.join(wdir, 'MANIFEST.sha256')}" + (f" ({n} earlier files added)" if n else ""))
    if bad:
        bad.sort()
        say("not available: " + ", ".join(f"{t_:%Y-%m-%d %H}" for t_ in bad[:40]) + (" ..." if len(bad) > 40 else ""))
        say("run the same command again later; fires that still miss weather are not started")
        raise SystemExit(2)
    if a.save:
        here = [p_ for p_ in (hrrr.find(wdir, t_)[0] for t_ in sorted(hours_all)) if p_]
        changed, unlisted = verify_weather(wdir, here)
        (bad if changed else good)(f"checked {len(here)} kept files against their checksums: {len(changed)} changed")
        if changed:
            raise SystemExit(2)
    pump(a.name) if budget(a.name).get("queue") else None


# ---------------------------------------------------------------- Slurm jobs
def copies_of(st):
    """Job numbers of all copies of the fire's current job (one, unless it is a race between node types)."""
    return [str(j) for j in (st.get("copies") or [st.get("job")]) if j]


def race_file(d, st):
    return os.path.join(d, "logs", f"race_{st['race']}.json") if st.get("race") else None


def winner(d, st):
    """The copy that started and ran, from its claim file; None while none has."""
    try:
        return json.load(open(os.path.join(d, "logs", f"race_{st['race']}.claim")))
    except (KeyError, OSError, ValueError):
        return None


def job_now(d, st, js):
    """(job number, slurm_state entry) that stands for the fire: the copy that ran, else a live copy, else the first."""
    w = winner(d, st)
    ids = [str(w["job"])] if w else copies_of(st)
    live = [j for j in ids if js.get(j, ("",))[0] in ACTIVE]
    j = (live or ids or [str(st.get("job"))])[0]
    return j, js.get(j)


def sbatch(script, after=None, hold_h=0):
    cmd = ["sbatch", "--parsable"]
    if hold_h:
        cmd.append(f"--begin=now+{int(hold_h * 60)}minutes")
    if after:
        cmd += [f"--dependency=afterany:{after}", "--kill-on-invalid-dep=yes"]
    r = run_cmd(cmd + [script])
    jid = r.stdout.strip().split(";")[0]
    if r.returncode or not jid.isdigit():
        raise RuntimeError(f"sbatch failed for {script}: {r.stderr.strip() or r.stdout.strip()}")
    return jid


def header(cfg, job, out, nodes=1, ntasks=1, hours=1.0, exclusive=False, mem=None, constraint=False, mail=None, email=None):
    h, m = int(hours), int(round((hours - int(hours)) * 60))
    L = ["#!/bin/bash", f"#SBATCH -J {job}", f"#SBATCH -p {cfg['partition']}", f"#SBATCH --qos={cfg['qos']}",
         f"#SBATCH -N {nodes}", f"#SBATCH -n {ntasks}", f"#SBATCH -t {h}:{m:02d}:00", f"#SBATCH -o {out}"]
    if cfg.get("account"):
        L.append(f"#SBATCH --account={cfg['account']}")
    if exclusive:
        L += ["#SBATCH --exclusive", "#SBATCH --mem=0"]
    elif mem:
        L.append(f"#SBATCH --mem={mem}")
    if isinstance(constraint, str):
        L.append(f'#SBATCH --constraint="{constraint}"' if "|" in constraint else f"#SBATCH --constraint={constraint}")
    elif constraint and cfg.get("constraint"):
        L.append(f"#SBATCH --constraint={cfg['constraint']}")
    p = person()
    email = email or p.get("EMAIL")
    if mail and email and str(mail).upper() != "NONE":
        L += [f"#SBATCH --mail-user={email}", f"#SBATCH --mail-type={mail}"]
    L += [f"export WRF_ROOT={ROOT}"] + ([f"export WG_WRF_RUN={os.environ['WG_WRF_RUN']}"] if os.environ.get("WG_WRF_RUN") else [])
    cur = os.path.join(ROOT, "pipeline", "current")       # the installed release as it is when the job runs, so a fix reaches fires already going
    home = cur if os.path.realpath(cur) == os.path.realpath(HOME) else HOME
    L += [f"source {home}/lib/wrfgate.sh", "wg_modules || exit 3", "export OMP_NUM_THREADS=1 UCX_LOG_LEVEL=error"]
    return "\n".join(L) + "\n"


def submit_stage(name, e, cfg, st, stage, body, **hdr):
    """Write and submit the stage's job and the small job that follows it; record both."""
    d = fdir(name, e["id"])
    os.makedirs(os.path.join(d, "logs"), exist_ok=True)
    tag = f"{stage}{st.get('segment', '') if stage == 'X' else ''}_{_dt.datetime.now():%m%d%H%M%S}"
    script = os.path.join(d, "logs", f"{tag}.sbatch")
    b_ = budget(name)
    hdr.setdefault("email", b_.get("email", {}).get(e["id"]))
    hdr["mail"] = b_.get("mail", {}).get(e["id"], "ALL")       # every stage job sends mail; the small check jobs never do
    open(script, "w").write(header(cfg, f"w{stage}_{e['id']}"[:60], os.path.join(d, "logs", f"{tag}_%j.out"), **hdr) + body + "\n")
    jid = sbatch(script)
    for k in ("copies", "race"):
        st.pop(k, None)
    fol = os.path.join(d, "logs", f"{tag}_next.sbatch")
    open(fol, "w").write(header(cfg, f"wn_{e['id']}"[:60], os.path.join(d, "logs", f"{tag}_next_%j.out"), hours=1.0, mem="16G") +
                         f"python3 -m wrfgate.batch advance {name} {e['id']} --job {jid}\n")
    try:
        fid = sbatch(fol, after=jid)
    except RuntimeError:
        run_cmd(["scancel", jid])
        raise
    put_state(name, e["id"], st, event="submitted", stage=stage, status="queued", job=jid, follower=fid, detail="")
    log("batch_job", batch=name, fire=e["id"], stage=stage, job=jid, follower=fid, nodes=hdr.get("nodes", 1), ntasks=hdr.get("ntasks", 1), hours=hdr.get("hours", 1))
    return jid


def submit_race(name, e, cfg, st, copies):
    """Submit one copy of the simulation per node type, and one small job that follows when all of them have ended."""
    d = fdir(name, e["id"])
    race = f"{st['segment']}_{_dt.datetime.now():%m%d%H%M%S}"
    b_ = budget(name)
    email, mail = b_.get("email", {}).get(e["id"]), b_.get("mail", {}).get(e["id"], "ALL")
    done, errs = [], []
    try:
        for k, o in enumerate(copies):
            tag = f"X{race}" + (f"_{o['type'].split('-')[0]}" if k else "")
            script = os.path.join(d, "logs", f"{tag}.sbatch")
            h = header(cfg, f"wX_{e['id']}"[:60], os.path.join(d, "logs", f"{tag}_%j.out"), nodes=o["nodes"], ntasks=o["ranks"], hours=o["limit_h"],
                       exclusive=True, constraint=o["type"], email=email, mail=mail)
            open(script, "w").write(h + f"python3 -m wrfgate.batch job-run {name} {e['id']} --ranks {o['ranks']} --race {race}\n")
            try:
                o["job"] = sbatch(script, hold_h=o["hold_h"])
                done.append(o)
            except RuntimeError as ex:             # a limit on jobs per person, say: the copies already in are enough
                errs.append(str(ex))
        if not done:
            raise RuntimeError(errs[0])
        rf = os.path.join(d, "logs", f"race_{race}.json")
        with open(rf + ".tmp", "w") as f:
            json.dump(dict(submitted=f"{_dt.datetime.now():%Y-%m-%d %H:%M:%S}", copies=done, not_submitted=errs), f, indent=1)
        os.replace(rf + ".tmp", rf)
        fol = os.path.join(d, "logs", f"X{race}_next.sbatch")
        open(fol, "w").write(header(cfg, f"wn_{e['id']}"[:60], os.path.join(d, "logs", f"X{race}_next_%j.out"), hours=1.0, mem="16G") +
                             f"python3 -m wrfgate.batch advance {name} {e['id']} --job {done[0]['job']}\n")
        fid = sbatch(fol, after=":".join(o["job"] for o in done))
    except Exception:
        for o in done:
            run_cmd(["scancel", o["job"]])
        raise
    st.update(copies=[o["job"] for o in done], race=race)
    put_state(name, e["id"], st, event="submitted", stage="X", status="queued", job=done[0]["job"], follower=fid, detail=race_note(done))
    log("batch_race", batch=name, fire=e["id"], follower=fid, copies=[{k: (round(v, 2) if isinstance(v, float) else v) for k, v in o.items()} for o in done])
    return done[0]["job"]


def race_note(copies):
    out = []
    for o in copies:
        w = "start unknown" if o.get("wait_h") is None else f"starts in ~{o['wait_h']:.0f} h"
        out.append(f"{nodes.short(o['type'])} {o['nodes']}n {w}, runs {o['run_h']:.0f} h" + (" (held back)" if o["hold_h"] else ""))
    return "first to start runs: " + "; ".join(out) if len(out) > 1 else out[0]


def budget(name):
    p = os.path.join(bdir(name), "queue.json")
    if not os.path.exists(p):
        p = os.path.join(bdir(name), "budget.json")          # the name this file had in earlier releases
    return json.load(open(p)) if os.path.exists(p) else {"fires": {}}


def save_budget(name, b):
    p = os.path.join(bdir(name), "queue.json")
    old = os.path.join(bdir(name), "budget.json")
    if os.path.exists(old) and not os.path.exists(p):
        os.replace(old, p)
    with open(p + ".tmp", "w") as f:
        json.dump(b, f, indent=1)
    os.replace(p + ".tmp", p)


def spent(b):
    return sum(sum(v.values()) for v in b["fires"].values())


def charge(name, fid, key, core_h):
    """Record core-hours for one job of a fire (a commitment when submitted, the real figure when it has ended)."""
    with Lock(os.path.join(bdir(name), ".budget.lock")):
        b = budget(name)
        b["fires"].setdefault(fid, {})[key] = round(float(core_h), 1)
        save_budget(name, b)
        return b


def overhead(cfg):
    return 12 + int(cfg["cores_per_node"]) * 2.0


# ---------------------------------------------------------------- stages
def start_fire(name, e, cfg):
    d = fdir(name, e["id"])
    for s in ("wps", "inputs", "gates", "logs"):
        os.makedirs(os.path.join(d, s), exist_ok=True)
    rec = {"fire": e["id"], "name": e["name"], "start": f"{e['start']:%Y-%m-%d %H:%M:%S}", "end": f"{e['end']:%Y-%m-%d %H:%M:%S}",
           "ignition_time": f"{e['ignition']:%Y-%m-%d %H:%M:%S}", "ignition_lat": e["ignition_lat"], "ignition_lon": e["ignition_lon"],
           "fuel_layer": e["fuel_layer"], "terrain_layer": e["terrain_layer"], "batch": name, "sheet_row": e["row"], "created": now()}
    p = person()
    rec["created_by"] = f"{p.get('NAME', '?')} <{p.get('EMAIL', '?')}>"
    rp = os.path.join(d, "fire.yaml")
    if not os.path.exists(rp):
        write_record(rp, rec, "Fire record, written by wrf-batch from the sheet. Times are UTC. Do not edit.")
        os.chmod(rp, 0o444)
    open(os.path.join(d, "wps", "namelist.wps"), "w").write(namelist_wps(e, cfg, e["start"], e["start"]))
    st = {"id": e["id"], "segment": 0, "attempts": {}, "history": []}
    put_state(name, e["id"], st, event="started", stage="W", status="new")
    charge(name, e["id"], "W", 12)
    return submit_w(name, e, cfg, st)


def submit_w(name, e, cfg, st):
    hours = min(24.0, 2.0 + 0.2 * e["weather_hours"])
    body = f"cd {fdir(name, e['id'])}/wps\npython3 -m wrfgate.batch job-wps {name} {e['id']}"
    return submit_stage(name, e, cfg, st, "W", body, hours=hours, mem="64G")


NODE_TYPES = {"SAPPHIRE-RAPIDS-IB": 114.0, "ICE-LAKE-IB": 169.0, "CASCADE-LAKE-IB": 207.0}     # cost of a column update, microseconds


def test_ranks(e, cfg):
    """Cores and memory for the start files and the two-minute test run. With test_cores > 0 it takes a part of a
    node of any of the three types, so it starts in minutes; a whole node of the simulation's type can wait days."""
    tc = int(cfg["test_cores"])
    if tc <= 0:
        return min(int(e["rank_cap"]), int(cfg["cores_per_node"])), None
    big = max(int(v) for v in str(e.get("fire_cells", "217x217")).split("x"))
    k = 1 if big <= 400 else (2 if big <= 600 else 3)
    return max(1, min(int(e["rank_cap"]), tc * k)), f"{64 * 2 ** (k - 1)}G"


def submit_p(name, e, cfg, st):
    ranks, mem = test_ranks(e, cfg)
    body = f"python3 -m wrfgate.batch job-prep {name} {e['id']} --ranks {ranks}"
    st["smoke_ranks"] = ranks
    if mem is None:
        charge(name, e["id"], "P", int(cfg["cores_per_node"]) * 2.0)
        return submit_stage(name, e, cfg, st, "P", body, nodes=1, ntasks=ranks, hours=2.0, exclusive=True, constraint=True)
    charge(name, e["id"], "P", ranks * 3.0)
    return submit_stage(name, e, cfg, st, "P", body, nodes=1, ntasks=ranks, hours=3.0, mem=mem, constraint="|".join(NODE_TYPES))


def latest_restart(run_dir):
    """Newest time for which both domains have a restart file, or None."""
    for p in sorted(glob.glob(os.path.join(run_dir, "wrfrst_d01_*")), reverse=True):
        s = os.path.basename(p)[len("wrfrst_d01_"):]
        if os.path.exists(os.path.join(run_dir, "wrfrst_d02_" + s)):
            return _dt.datetime.strptime(s, "%Y-%m-%d_%H:%M:%S")
    return None


def submit_x(name, e, cfg, st):
    """Size the next simulation job from the measured speed and submit it."""
    d = fdir(name, e["id"])
    run = os.path.join(d, "run")
    os.makedirs(run, exist_ok=True)
    gd = json.load(open(os.path.join(d, "gates", "gate_D.json")))["facts"]
    ga = json.load(open(os.path.join(d, "gates", "gate_A.json")))["facts"]
    seg = st.get("segment", 0) + 1
    begin = latest_restart(run) or e["start"]        # a later job, or a retry, resumes from the newest saved state
    steps = (e["end"] - begin).total_seconds() / cfg["time_step_s"]
    cap = min(int(e["rank_cap"]), int(ga.get("rank_cap", e["rank_cap"])))
    try:
        node = json.load(open(os.path.join(d, "smoke", "node.json")))
    except (OSError, ValueError):
        node = {}
    scale = nodes.speed_scale(e["updates"], cfg, gd.get("seconds_per_step_d01"), st.get("smoke_ranks"), node)
    # a continuation keeps the rank count of the job before it; the node type is chosen afresh each time
    cands = nodes.candidates(e["updates"], cap, steps, cfg, scale, ranks=st["sizing"]["ranks"] if seg > 1 and st.get("sizing") else None)
    if not cands:
        raise RuntimeError(f"no node type can finish this fire in {cfg['max_segments']} jobs of {cfg['wall_limit_h']} h; shorten it with Sim_Hours in the sheet")
    copies = nodes.decide(cands, cfg, lambda o: nodes.ask_start(header(cfg, "wq", "/dev/null", nodes=o["nodes"], ntasks=o["ranks"], hours=o["limit_h"],
                                                                      exclusive=True, constraint=o["type"])))
    s = copies[0]
    hours = s["limit_h"]
    cost = s["core_h"]
    if seg == 1 and begin == e["start"]:          # room for this fire's output, beside what the fires already simulating will still write
        _, fires_ = load_plan(name)
        others = sum(x.get("est_output_gb", 0) for x in fires_ if x["id"] != e["id"]
                     and (state(name, x["id"]) or {}).get("stage") == "X" and (state(name, x["id"]) or {}).get("status") == "queued")
        free = shutil.disk_usage(d).free / 1e9
        need = e.get("est_output_gb", 0) * 1.1 + float(cfg["min_free_gb"])
        if free - others < need:
            put_state(name, e["id"], st, event="no_room", stage="X", status="failed",
                      detail=f"not started: not enough disk space. This fire's output needs about {e.get('est_output_gb', 0):,.0f} GB; {free:,.0f} GB are free and "
                             f"{others:,.0f} GB of that is spoken for by fires now simulating. Free some space, then: wrf-batch retry {name} {e['id']}")
            log("batch_no_room", batch=name, fire=e["id"], free_gb=round(free), need_gb=round(need), others_gb=round(others))
            return None
    with Lock(os.path.join(bdir(name), ".budget.lock")):
        b = budget(name)
        b["fires"].setdefault(e["id"], {})[f"X{seg}"] = round(cost, 1)
        save_budget(name, b)
    for f in glob.glob(os.path.join(d, "prep", "wrfinput_d0*")) + [os.path.join(d, "prep", "wrfbdy_d01")]:
        _link(f, os.path.join(run, os.path.basename(f)))
    for f in glob.glob(os.path.join(d, "prep", "*")):
        b_ = os.path.basename(f)
        if os.path.islink(f) and not b_.startswith(("met_em", "wrfinput", "wrfbdy")):
            _link(os.path.realpath(f), os.path.join(run, b_))
    prev = glob.glob(os.path.join(run, "rsl.*"))
    if prev:                                         # logs of the job before this one are kept, out of the way
        old = os.path.join(run, f"logs_before_{_dt.datetime.now():%Y%m%d_%H%M%S}")
        os.makedirs(old, exist_ok=True)
        for f in prev + [os.path.join(run, "namelist.input")]:
            if os.path.exists(f):
                os.replace(f, os.path.join(old, os.path.basename(f)))
    rmin = int(cfg["restart_minutes"]) if int(cfg["max_segments"]) > 1 else None
    open(os.path.join(run, "namelist.input"), "w").write(namelist_input(e, cfg, start=begin, restart=begin != e["start"], restart_minutes=rmin))
    _fire_table(cfg, run)
    st["sizing"] = dict(type=s["type"], nodes=s["nodes"], ranks=s["ranks"], hours=hours, est_wall_h=round(s["run_h"], 1), est_sps=round(s["sps"], 3),
                        from_step=str(begin), core_hours=cost)
    st["segment"] = seg
    st["segment_start"] = str(begin)
    return submit_race(name, e, cfg, st, copies)


def _fire_table(cfg, folder):
    v = str(cfg.get("namelist_fire") or "").strip()
    if v.lower() == "none":
        return
    src = planner.root_path(v) if v else os.path.join(HOME, "templates", "namelist.fire.sb40")
    dst = os.path.join(folder, "namelist.fire")
    if os.path.lexists(dst):
        os.remove(dst)
    shutil.copyfile(src, dst)


def _link(src, dst):
    if os.path.lexists(dst):
        os.remove(dst)
    os.symlink(src, dst)


def tables_dir():
    if os.environ.get("WG_WRF_RUN"):
        return os.environ["WG_WRF_RUN"]
    for p in glob.glob(os.path.join(os.environ.get("EBROOTWRF", "/nonexistent"), "**", "RRTMG_LW_DATA"), recursive=True):
        return os.path.dirname(p)
    return None


def srun(args, cwd, ranks=1, mpi=False):
    cmd = ["srun"] + (["--mpi=pmi2", "--cpu-bind=cores"] if mpi else []) + ["-n", str(ranks)] + args
    say("  $ " + " ".join(cmd))
    return subprocess.run(cmd, cwd=cwd, stdin=subprocess.DEVNULL).returncode


def _exe(folder, name):
    """./name when the WRF run folder linked it in, else the one on PATH, else the one under the WRF module."""
    if os.path.exists(os.path.join(folder, name)):
        return "./" + name
    if shutil.which(name):
        return shutil.which(name)
    for p in glob.glob(os.path.join(os.environ.get("EBROOTWRF", "/nonexistent"), "**", name), recursive=True):
        return p
    return name


def _log_ok(path, text):
    return os.path.exists(path) and text in open(path, errors="replace").read()


# ---- inside the W job
def job_wps(a):
    from . import gate_a, gate_b
    cfg, fires = load_plan(a.name)
    e = next(x for x in fires if x["id"] == a.id)
    d = fdir(a.name, a.id)
    wps, inp, gates = os.path.join(d, "wps"), os.path.join(d, "inputs"), os.path.join(d, "gates")
    wdir = planner.root_path(cfg["weather_dir"])
    times = list(hrrr.hours(e["start"], e["end"]))
    files = {t: hrrr.find(wdir, t)[0] for t in times}
    have = set()                                   # hours in six-hour pieces that are already complete
    for c0 in range(0, len(times), 6):
        part = times[c0:c0 + 6]
        if all(os.path.exists(os.path.join(inp, f"met_em.d01.{t:%Y-%m-%d_%H:%M:%S}.nc")) for t in part) and \
           (c0 > 0 or os.path.exists(os.path.join(inp, f"met_em.d02.{times[0]:%Y-%m-%d_%H:%M:%S}.nc"))):
            have.update(part)
    if have:
        say(f"== {len(have)} of {len(times)} hours of model input are already made; weather is fetched only for the rest")
    miss = [t for t, p in files.items() if p is None and t not in have]
    if miss and not int(cfg["keep_weather"]):
        from concurrent.futures import ThreadPoolExecutor
        say(f"== downloading {len(miss)} hourly weather files")

        def one(t_):
            p_, _ = hrrr.fetch(wdir, t_, log=say)
            if p_:
                lock_weather(wdir, [p_])
        with ThreadPoolExecutor(max_workers=4) as ex:
            list(ex.map(one, miss))
        files = {t: hrrr.find(wdir, t)[0] for t in times}
        miss = [t for t, p in files.items() if p is None and t not in have]
        if miss:
            _fail_note(d, f"weather could not be downloaded for {len(miss)} hours (first {miss[0]:%Y-%m-%d %H}:00) from the node this job ran on; "
                          f"on a login node run: wrf-batch weather {a.name} --only {a.id}   then: wrf-batch retry {a.name} {a.id}")
            return 4
    elif miss:
        _fail_note(d, f"weather files missing for {len(miss)} hours (first {miss[0]:%Y-%m-%d %H}:00); run: wrf-batch weather {a.name}")
        return 4
    if not _log_ok(os.path.join(wps, "geogrid.log"), "Successful completion"):
        srun(["geogrid.exe"], wps)
        if not _log_ok(os.path.join(wps, "geogrid.log"), "Successful completion"):
            _fail_note(d, "geogrid did not finish; see wps/geogrid.log"); return 5
    tmp_root = os.environ.get("SLURMTMPDIR") or os.environ.get("TMPDIR") or wps
    tmp = os.path.join(tmp_root, f"wrfbatch_{a.id}_{os.getpid()}")
    chunk = 6
    for c0 in range(0, len(times), chunk):
        part = times[c0:c0 + chunk]
        if all(os.path.exists(os.path.join(inp, f"met_em.d01.{t:%Y-%m-%d_%H:%M:%S}.nc")) for t in part) and \
           (c0 > 0 or os.path.exists(os.path.join(inp, f"met_em.d02.{times[0]:%Y-%m-%d_%H:%M:%S}.nc"))):
            continue
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp)
        first = c0 == 0
        open(os.path.join(tmp, "namelist.wps"), "w").write(namelist_wps(e, cfg, part[0], part[-1], max_dom=2 if first else 1))
        for g in glob.glob(os.path.join(wps, "geo_em.d0*.nc")):
            _link(g, os.path.join(tmp, os.path.basename(g)))
        _link(os.path.join(ROOT, "tables", "fire", "Vtable.HRRR.prs"), os.path.join(tmp, "Vtable"))
        for k, t in enumerate(part):
            _link(files[t], os.path.join(tmp, "GRIBFILE." + chr(65 + k // 676) + chr(65 + k // 26 % 26) + chr(65 + k % 26)))
        say(f"== weather {part[0]:%Y-%m-%d %H}:00 to {part[-1]:%Y-%m-%d %H}:00")
        srun(["ungrib.exe"], tmp)
        if not _log_ok(os.path.join(tmp, "ungrib.log"), "Successful completion"):
            shutil.copy2(os.path.join(tmp, "ungrib.log"), os.path.join(wps, "ungrib.log")) if os.path.exists(os.path.join(tmp, "ungrib.log")) else None
            _fail_note(d, f"ungrib failed for {part[0]:%Y-%m-%d %H}:00; see wps/ungrib.log"); return 6
        srun(["metgrid.exe"], tmp)
        if not _log_ok(os.path.join(tmp, "metgrid.log"), "Successful completion"):
            shutil.copy2(os.path.join(tmp, "metgrid.log"), os.path.join(wps, "metgrid.log")) if os.path.exists(os.path.join(tmp, "metgrid.log")) else None
            _fail_note(d, f"metgrid failed for {part[0]:%Y-%m-%d %H}:00; see wps/metgrid.log"); return 7
        for m in glob.glob(os.path.join(tmp, "met_em.d0*.nc")):
            shutil.move(m, os.path.join(inp, os.path.basename(m)))
        for lg in ("ungrib.log", "metgrid.log"):
            shutil.copy2(os.path.join(tmp, lg), os.path.join(wps, lg))
    shutil.rmtree(tmp, ignore_errors=True)
    nofuel = fill_no_data(os.path.join(inp, f"met_em.d02.{times[0]:%Y-%m-%d_%H:%M:%S}.nc"))
    if nofuel:
        say(f"== {nofuel[0]} of {nofuel[1]} fire cells had no fuel data (code 0) and were set to 99, bare ground that cannot burn")
        log("batch_fuel_filled", batch=a.name, fire=a.id, cells=nofuel[0], of=nofuel[1])
    with open(os.path.join(inp, "MANIFEST.txt"), "w") as f:
        f.write(f"fire: {a.id}\nbatch: {a.name}\nmade: {now()}\nrelease: {RELEASE}\nfiles:\n")
        for m in sorted(glob.glob(os.path.join(inp, "met_em.d0*.nc"))):
            f.write(f"  {sha256_file(m)}  {os.path.getsize(m)}  {os.path.basename(m)}\n")
    rec = os.path.join(d, "fire.yaml")
    for g in ("gate_A.json", "gate_B.json"):
        if os.path.exists(os.path.join(gates, g)):
            os.replace(os.path.join(gates, g), os.path.join(gates, g + f".before_{_dt.datetime.now():%Y%m%d_%H%M%S}"))
    say("== gate A"); ra = gate_a.run(inp, rec, gates)
    say("== gate B"); rb = gate_b.run(inp, e["fuel_layer"], scan_dir=planner.root_path(cfg["fuel_root"]), dem=e["terrain_layer"], record=rec, out=gates)
    for m in glob.glob(os.path.join(inp, "*")):
        os.chmod(m, 0o444)
    if saved_weather(a.name, a.id) or int(cfg["keep_weather"]):
        here = [p_ for p_ in (hrrr.find(wdir, t_)[0] for t_ in times) if p_]
        lock_weather(wdir, here)
        changed, unlisted = verify_weather(wdir, here)
        say(f"== weather kept for this fire: {len(here)} files, each checked against its checksum: {len(changed)} changed")
        if changed:
            _fail_note(d, f"{len(changed)} kept weather files no longer match their checksums (first {changed[0]}); download them again")
            return 9
    elif "FAIL" not in (ra, rb):
        n = prune_weather(a.name, a.id, cfg, fires)
        say(f"== inputs made and checked; {n} weather files no longer needed were removed")
    return 8 if "FAIL" in (ra, rb) else 0


def fill_no_data(path, limit=0.5):
    """Fire cells where the fuel map has no data come out of geogrid as code 0, which is not a fuel code: WRF's lookup
    for it is undefined. They are sea, or ground outside the fuel map. Up to `limit` of the mesh, set them to 99 (bare ground, cannot burn)
    and say so; more than that is left alone for gate A to fail, because the map then does not cover the fire. Returns (changed, cells) or None."""
    import numpy as np
    from netCDF4 import Dataset
    if not os.path.exists(path):
        return None
    with Dataset(path, "r+") as nc:
        if "NFUEL_CAT" not in nc.variables:
            return None
        sr = int(getattr(nc, "sr_x", 1))
        ny, nx = nc.dimensions["south_north"].size * sr, nc.dimensions["west_east"].size * sr
        v = nc["NFUEL_CAT"]
        a = np.asarray(v[0])
        zero = a[:ny, :nx] == 0
        n = int(zero.sum())
        if n == 0 or n > limit * ny * nx:
            return None
        a[:ny, :nx][zero] = 99
        v[0] = a
        nc.setncattr("wrfbatch_fuel_code_0_set_to_99", n)
    return n, ny * nx


def prune_weather(name, fid, cfg, fires, keep_for=None):
    """Remove the hourly weather files of fire `fid`, except hours another fire still needs: one whose first job is
    waiting or running (or, with keep_for, the fires named there). The checksum list keeps its lines as a record."""
    wdir = planner.root_path(cfg["weather_dir"])
    mine = next(e for e in fires if e["id"] == fid)
    if not mine.get("start"):
        return 0
    saved = saved_weather(name)
    if keep_for is None and ("all" in saved or fid in saved):
        return 0
    needed = set()
    for e in fires:                      # hours of fires whose weather is to be kept are never removed
        if e.get("start") and keep_for is None and e["id"] in saved:
            needed.update(hrrr.hours(e["start"], e["end"]))
    if keep_for is None:                 # nor hours that a fire in someone else's batch is preparing with, or keeps
        for other in sorted(os.listdir(os.path.join(ROOT, "batches"))):
            if other == name or not os.path.exists(os.path.join(bdir(other), "plan.json")):
                continue
            try:
                _, ofires = load_plan(other)
                osaved = saved_weather(other)
                for e in ofires:
                    if not e.get("start"):
                        continue
                    st = state(other, e["id"])
                    if "all" in osaved or e["id"] in osaved or (st and st.get("stage") == "W" and st.get("status") == "queued"):
                        needed.update(hrrr.hours(e["start"], e["end"]))
            except Exception:
                continue
    for e in fires:
        if e["id"] == fid or not e.get("start"):
            continue
        st = state(name, e["id"])
        if (keep_for is not None and e["id"] in keep_for) or (keep_for is None and st and st.get("stage") == "W" and st.get("status") == "queued"):
            needed.update(hrrr.hours(e["start"], e["end"]))
    n = 0
    for t_ in hrrr.hours(mine["start"], mine["end"]):
        if t_ in needed:
            continue
        while True:
            p_ = hrrr.find(wdir, t_)[0]
            if not p_:
                break
            try:
                os.remove(p_); n += 1
            except OSError:
                break
    return n


def _fail_note(d, text):
    say("FAILED: " + text)
    open(os.path.join(d, "logs", "last_failure.txt"), "w").write(text + "\n")


# ---- inside the P job
def node_type():
    """Which of the cluster's node types this job is on, from the processor's name (Xeon x4xx Sapphire Rapids,
    x3xx Ice Lake, x2xx Cascade Lake), and that type's cost of a column update."""
    import socket
    cpu = ""
    try:
        for line in open("/proc/cpuinfo"):
            if line.startswith("model name"):
                cpu = line.split(":", 1)[1].strip(); break
    except OSError:
        pass
    m = re.search(r"\b(?:Platinum|Gold|Silver|Bronze)\s+\d(\d)\d\d", cpu)
    typ = {"4": "SAPPHIRE-RAPIDS-IB", "3": "ICE-LAKE-IB", "2": "CASCADE-LAKE-IB"}.get(m.group(1) if m else "", "")
    return dict(host=socket.gethostname(), cpu=cpu, type=typ, cost_a=NODE_TYPES.get(typ))


def job_prep(a):
    from . import gate_c, gate_d
    cfg, fires = load_plan(a.name)
    e = next(x for x in fires if x["id"] == a.id)
    d = fdir(a.name, a.id)
    prep, smoke, inp, gates, rec = [os.path.join(d, x) for x in ("prep", "smoke", "inputs", "gates", "fire.yaml")]
    tb = tables_dir()
    if not tb:
        _fail_note(d, "WRF's run tables were not found (EBROOTWRF is not set by the modules); set WG_WRF_RUN"); return 3
    for x in (prep, smoke):
        os.makedirs(x, exist_ok=True)
    for f in glob.glob(os.path.join(inp, "met_em.d0*.nc")):
        _link(f, os.path.join(prep, os.path.basename(f)))
    for x in (prep, smoke):
        for f in glob.glob(os.path.join(tb, "*")):
            b = os.path.basename(f)
            if not b.startswith("namelist") and not os.path.lexists(os.path.join(x, b)):
                os.symlink(f, os.path.join(x, b))
    _fire_table(cfg, prep); _fire_table(cfg, smoke)
    open(os.path.join(prep, "namelist.input"), "w").write(namelist_input(e, cfg))
    for f in glob.glob(os.path.join(prep, "rsl.*")):
        os.remove(f)
    srun([_exe(prep, "real.exe")], prep, a.ranks, mpi=True)
    say("== gate C")
    if gate_c.run(prep, inp, rec, gates) == "FAIL":
        return 8
    for f in glob.glob(os.path.join(prep, "wrfinput_d0*")) + [os.path.join(prep, "wrfbdy_d01")]:
        _link(f, os.path.join(smoke, os.path.basename(f)))
    open(os.path.join(smoke, "namelist.input"), "w").write(namelist_input(e, cfg, run_minutes=int(cfg["smoke_minutes"]), history=False))
    for f in glob.glob(os.path.join(smoke, "rsl.*")):
        os.remove(f)
    srun([_exe(smoke, "wrf.exe")], smoke, a.ranks, mpi=True)
    node = node_type()
    json.dump(node, open(os.path.join(smoke, "node.json"), "w"))
    say(f"== test run on {node['host']}: {node['cpu']} ({node['type'] or 'type not recognised: speed used as measured'})")
    say("== gate D")
    rd = gate_d.run(smoke, gates)
    if rd != "FAIL" and not int(cfg["keep_test_output"]):
        for f in glob.glob(os.path.join(smoke, "wrfout_d0*")) + glob.glob(os.path.join(smoke, "wrfrst_d0*")):
            os.remove(f)
    return 8 if rd == "FAIL" else 0


# ---- inside the X job
def claim(base):
    """In a race between node types: true if this copy is the first to start. It then cancels the other copies."""
    me = str(os.environ.get("SLURM_JOB_ID", ""))
    node = node_type()
    try:
        fd = os.open(base + ".claim", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o664)
        with os.fdopen(fd, "w") as f:
            json.dump(dict(job=me, started=f"{_dt.datetime.now():%Y-%m-%d %H:%M:%S}", host=node["host"], cpu=node["cpu"]), f)
    except FileExistsError:
        for _ in range(10):
            try:
                if str(json.load(open(base + ".claim"))["job"]) == me:       # this same job, put back in the queue by Slurm
                    return True
                break
            except ValueError:
                time.sleep(1)
        say("another copy of this simulation started first; this one ends here")
        return False
    for _ in range(60):                            # the list of copies is written just after the last one is submitted
        if os.path.exists(base + ".json"):
            break
        time.sleep(2)
    try:
        others = [o["job"] for o in json.load(open(base + ".json"))["copies"] if str(o["job"]) != me]
        if others:
            run_cmd(["scancel"] + others)
            say(f"first to start, on {node['host']}; cancelled the other copies: {', '.join(others)}")
    except (OSError, ValueError):
        pass                                       # a copy that starts later finds the claim and ends by itself
    return True


def job_run(a):
    cfg, fires = load_plan(a.name)
    run = os.path.join(fdir(a.name, a.id), "run")
    keep = int(cfg["keep_restarts"])
    if a.race and not claim(os.path.join(fdir(a.name, a.id), "logs", f"race_{a.race}")):
        return 0
    stop = threading.Event()

    def prune():
        while not stop.wait(600):
            _prune(run, keep)
    if keep > 0:
        threading.Thread(target=prune, daemon=True).start()
    log("batch_run_start", batch=a.name, fire=a.id, ranks=a.ranks)
    rc = srun([_exe(run, "wrf.exe")], run, a.ranks, mpi=True)
    stop.set()
    if keep > 0:
        _prune(run, keep)
    log("batch_run_end", batch=a.name, fire=a.id, rc=rc)
    return 0 if rc == 0 else 1


def _prune(run, keep):
    """Keep the newest `keep` complete restart times; older checkpoint files are removed (they are only for resuming)."""
    stamps = sorted({os.path.basename(p)[len("wrfrst_d01_"):] for p in glob.glob(os.path.join(run, "wrfrst_d01_*"))
                     if os.path.exists(os.path.join(run, "wrfrst_d02_" + os.path.basename(p)[len("wrfrst_d01_"):]))})
    for s in stamps[:-keep]:
        for p in glob.glob(os.path.join(run, f"wrfrst_d0?_{s}")):
            try:
                os.remove(p)
            except OSError:
                pass


# ---------------------------------------------------------------- advance (the small job after each stage)
def gate_status(d, g):
    p = os.path.join(d, "gates", f"gate_{g}.json")
    if not os.path.exists(p):
        return None, []
    j = json.load(open(p))
    return j["status"], [f"{c['id']}: {c['text']}" for c in j["checks"] if c["status"] == "FAIL"]


def cmd_advance(a):
    advance(a.name, a.id, a.job)
    write_status(a.name)
    pump(a.name)


def advance(name, fid, job=None):
    """Look at how the fire's last job ended and either fail the fire with a reason or submit its next job."""
    import types
    a = types.SimpleNamespace(name=name, id=fid, job=job)
    cfg, fires = load_plan(a.name)
    e = next((x for x in fires if x["id"] == a.id), None)
    d = fdir(a.name, a.id)
    with Lock(os.path.join(d, ".lock")):
        st = state(a.name, a.id)
        if not st or (a.job and str(st.get("job")) != str(a.job)) or st.get("status") in ("done", "failed", "stopped", "held"):
            say("nothing to do"); return
        stage = st["stage"]
        js = job_now(d, st, slurm_state(copies_of(st)))[1] or ("UNKNOWN", None, None)
        w = winner(d, st) if stage == "X" else None
        if w and race_file(d, st) and os.path.exists(race_file(d, st)):
            won = next((o for o in json.load(open(race_file(d, st)))["copies"] if str(o["job"]) == str(w["job"])), None)
            if won:
                st["sizing"].update(type=won["type"], nodes=won["nodes"], ranks=won["ranks"], hours=won["limit_h"], est_wall_h=round(won["run_h"], 1))
        if js[1] and js[2]:
            charge(a.name, a.id, "X%d" % st["segment"] if stage == "X" else stage, js[1] * js[2] / 3600)
        fail = lambda why: (put_state(a.name, a.id, st, event="failed", status="failed", detail=why),
                            log("batch_fire_failed", batch=a.name, fire=a.id, stage=stage, why=why[:300]))
        note = os.path.join(d, "logs", "last_failure.txt")
        try:
            if stage == "W":
                sa, fa = gate_status(d, "A"); sb, fb = gate_status(d, "B")
                if sa is None or sb is None:
                    fail(open(note).read().strip() if os.path.exists(note) else f"the job ended ({js[0]}) before the checks ran; see logs/")
                elif "FAIL" in (sa, sb):
                    fail("weather and map files failed their checks: " + "; ".join(fa + fb))
                else:
                    submit_p(a.name, e, cfg, st)
            elif stage == "P":
                sc, fc = gate_status(d, "C"); sd, fd_ = gate_status(d, "D")
                if sc is None:
                    fail(open(note).read().strip() if os.path.exists(note) else f"the job ended ({js[0]}) before real.exe was checked; see prep/rsl.error.0000")
                elif sc == "FAIL":
                    fail("start files failed their checks: " + "; ".join(fc))
                elif sd is None:
                    fail(f"the job ended ({js[0]}) before the test run was checked; see smoke/rsl.error.0000")
                elif sd == "FAIL":
                    fail("the test run failed: " + "; ".join(fd_))
                else:
                    st.setdefault("smoke_ranks", min(int(e["rank_cap"]), int(cfg["cores_per_node"])))
                    submit_x(a.name, e, cfg, st)
            elif stage == "X":
                from . import gate_e
                run = os.path.join(d, "run")
                end = gate_e.ending(run)
                if end in ("finished", "domain_edge"):
                    s_e = gate_e.run(run, os.path.join(d, "fire.yaml"), os.path.join(d, "gates"))
                    how = "finished" if end == "finished" else "stopped early: the fire reached the edge of its area (output up to then is kept)"
                    if s_e == "FAIL":
                        fail(f"the run {how.split(':')[0]}, but its output failed the final check: " + "; ".join(gate_status(d, "E")[1]))
                    else:
                        put_state(a.name, a.id, st, event="done", status="done", detail=how + ("" if s_e == "PASS" else "; final check has warnings"))
                        log("batch_fire_done", batch=a.name, fire=a.id, ending=end, gate_E=s_e)
                elif end == "crash":
                    gate_e.run(run, os.path.join(d, "fire.yaml"), os.path.join(d, "gates"))
                    fail("the simulation crashed; see run/rsl.error.* (gate E has the details)")
                else:
                    last = latest_restart(run)
                    begun = _dt.datetime.fromisoformat(st["segment_start"])
                    if last and last > begun and st["segment"] < int(cfg["max_segments"]):
                        say(f"job ended ({js[0]}) at restart time {last}; continuing")
                        submit_x(a.name, e, cfg, st)
                    elif last and last > begun:
                        fail(f"reached {last} after {st['segment']} jobs, the most allowed (max_segments); the output so far is kept")
                    else:
                        fail(f"the job ended ({js[0]}) without finishing and without a newer restart file; see run/rsl.error.0000 and logs/")
        except Exception as ex:
            fail(f"could not go on: {ex}")


def heal(name):
    """A fire whose job and the small job after it have both ended, but which was never moved on (the small job was
    lost with its node, say), is moved on here. Returns how many."""
    cfg, fires = load_plan(name)
    n = 0
    for e in fires:
        st = state(name, e["id"])
        if not st or st.get("status") != "queued":
            continue
        ids = copies_of(st) + [str(st.get("follower"))]
        js = slurm_state(ids)
        both = [js.get(j) for j in ids]
        if all(b and b[0] not in ACTIVE for b in both):
            say(f"{e['id']}: its jobs have ended but it was not moved on; doing that now")
            advance(name, e["id"], st.get("job")); n += 1
    if n:
        pump(name)
    return n


# ---------------------------------------------------------------- submit, pump
def cmd_submit(a):
    cfg, fires = load_plan(a.name)
    if not person().get("NAME"):
        raise SystemExit("no profile: run wrf-me --name 'Your Name' --email you@buffalo.edu first")
    if not a.email or not re.match(r"^[^@\s,]+@[^@\s,]+\.[A-Za-z]{2,}$", a.email):
        raise SystemExit("give the email address for this submission's notices: --email you@buffalo.edu")
    ids = {e["id"] for e in fires}
    only = [x.strip() for x in a.only.split(",") if x.strip()] if a.only else []
    unknown = [x for x in only if x not in ids]
    if unknown:
        raise SystemExit(f"not in the plan: {', '.join(unknown)}   (names are in the FIRE column of: wrf-batch plan {a.name})")
    rows = parse_rows(a.rows) if a.rows else set()
    norow = sorted(rows - {e["row"] for e in fires})
    if norow:
        raise SystemExit(f"no fire on row {', '.join(map(str, norow))} (row numbers are in the ROW column of the plan)")
    want = {x.strip().lower() for x in a.status.split(",")} if a.status else set()
    if want - {"ready", "review", "all"}:
        raise SystemExit("--status takes ready, review or all")
    if "all" in want:
        want = {"ready", "review"}
    mail = (a.mail or "ALL").upper()
    if not re.match(r"^(ALL|NONE|(BEGIN|END|FAIL)(,(BEGIN|END|FAIL))*)$", mail):
        raise SystemExit("--mail takes ALL (the default), NONE, or a list from BEGIN,END,FAIL")
    picked = bool(only or rows)
    save = {x.strip() for x in a.save_weather.split(",") if x.strip()} if a.save_weather else set()
    if save - ids - {"all"}:
        raise SystemExit(f"--save-weather: not in the plan: {', '.join(sorted(save - ids - {'all'}))}")

    def chosen(e):
        if picked and not (e["id"] in only or e["row"] in rows):
            return False
        if want:
            return e["status"] in want
        return e["status"] == "ready" or (e["status"] == "review" and (picked or a.include_review))
    with Lock(os.path.join(bdir(a.name), ".budget.lock")):
        b = budget(a.name)
        if a.max_active:
            b["max_active"] = int(a.max_active)
        q = set(b.get("queue", []))
        sel = [e for e in sorted(fires, key=lambda e: e.get("est_core_h", 0)) if e["status"] != "blocked" and chosen(e)]
        add = [e["id"] for e in sel if e["id"] not in q]
        already = [e["id"] for e in sel if e["id"] in q]
        skipped = [e["id"] for e in fires if picked and (e["id"] in only or e["row"] in rows) and e["status"] == "blocked"]
        b["queue"] = b.get("queue", []) + add
        b.setdefault("email", {}).update({f: a.email for f in add})
        b.setdefault("mail", {}).update({f: mail for f in add})
        if save:
            b["save_weather"] = sorted(set(b.get("save_weather", [])) | save)
        if not a.dry_run:
            save_budget(a.name, b)
    by = {e["id"]: e for e in fires}
    need = sum(by[f]["est_core_h"] + overhead(cfg) for f in add)
    kept = set(b.get("save_weather", []))
    title(f"Submit to batch {a.name}" + ("  (dry run: nothing will start)" if a.dry_run else ""))
    info(f"notices go to   {a.email}   (" + {"ALL": "when each job of a fire starts, ends or fails", "NONE": "no mail"}.get(mail, "on " + mail) + ")")
    info(f"at once         at most {b.get('max_active', cfg['max_active'])} fires in progress; when one is done the next starts by itself")
    info("weather         " + ("kept for every fire" if "all" in kept else (f"kept for {', '.join(sorted(kept))}; removed after use for the others" if kept
                               else "each fire downloads its own and removes it once its inputs pass their checks")))
    say()
    if add:
        say(c(f"{'ROW':>4}  {'FIRE':<26} {'STATUS':<8} {'FROM (UTC)':<16} {'HOURS':>5} {'NODES':>5} {'CORE-H':>8}  WEATHER", "1"))
        for f in add:
            e = by[f]
            say(pretty(f"{e['row']:>4}  {f:<26} {e['status']:<8} {e['start']:%Y-%m-%d %H:%M} {e['run_h']:>5.0f} {e['nodes']:>5} {e['est_core_h']:>8,.0f}  "
                       + ("kept" if ("all" in kept or f in kept) else "removed after use")))
        say()
    good(f"{len(add)} fires added to the batch's queue ({len(b['queue'])} in all); estimated {need:,.0f} core-hours for these")
    if already:
        info(f"already in the queue, left as they are: {', '.join(already)}")
    if skipped:
        bad("blocked, not added: " + ", ".join(skipped))
    if not add and not already:
        warn("no fire matched. Check the names, rows and status against: wrf-batch plan " + a.name)
    if a.dry_run:
        say("dry run: nothing submitted. Would start first: " + ", ".join(add[:int(b.get('max_active', cfg['max_active']))]))
        return
    log("batch_submit", batch=a.name, added=len(add), mail=mail, only=a.only or "", rows=a.rows or "", status=a.status or "",
        include_review=a.include_review, email=a.email, save_weather=a.save_weather or "")
    started = pump(a.name)
    for f, jid in started:
        good(f"{f}: first job submitted (Slurm job {jid})")
    say(f"{len(started)} fires started now; the rest start by themselves as others finish (at most {b.get('max_active', cfg['max_active'])} at a time)")
    nxt(f"watch            wrf-batch status {a.name}",
        f"your jobs        squeue -u {os.environ.get('USER', '$USER')}",
        "you can log out; each fire moves through its steps by itself")


def cmd_check(a):
    """Is this person, on this machine, ready to plan and submit? Every line is one thing looked at."""
    import getpass
    title("Check: are you ready to run a batch?")
    n = {"bad": 0, "warn": 0}

    def line(ok_, text, fix="", soft=False):
        if ok_:
            good(text)
        else:
            (warn if soft else bad)(text + (f"   {SYM['arrow']} {fix}" if fix else ""))
            n["warn" if soft else "bad"] += 1

    def writable(path, kind="folder"):
        if not os.path.exists(path):
            return False
        if kind == "file":
            return os.access(path, os.W_OK)
        try:
            probe = os.path.join(path, f".check_{getpass.getuser()}_{os.getpid()}")
            open(probe, "w").close(); os.remove(probe)
            return True
        except OSError:
            return False
    user = getpass.getuser()
    owner = "whoever maintains the setup"
    pr = person()
    line(bool(pr.get("NAME")), f"profile for {user}: {pr.get('NAME', 'none')}", "wrf-me --name 'Your Name' --email you@buffalo.edu")
    line(os.path.isdir(ROOT) and os.access(ROOT, os.R_OK), f"shared folder readable: {ROOT}", "your account is not in the lab's group; ask the lab")
    line(writable(os.path.join(ROOT, "batches")), "you can make batch folders", f"ask {owner} to run install.sh again (it opens the shared folders to the group)")
    led = os.path.join(ROOT, "ledger", "commands.jsonl")
    line(writable(led, "file") if os.path.exists(led) else writable(os.path.join(ROOT, "ledger")), "you can write the record of who ran what (the ledger)",
         f"ask {owner} to run install.sh again")
    wdir = planner.root_path(planner.DEFAULTS["weather_dir"])
    line(writable(wdir), "you can write the weather folder", f"ask {owner} to run install.sh again")
    locked = [d_ for d_ in glob.glob(os.path.join(wdir, "hrrr.*", "conus")) if not os.access(d_, os.W_OK)]
    line(not locked, f"every dated weather folder is open to you ({len(glob.glob(os.path.join(wdir, 'hrrr.*', 'conus')))} looked at)",
         f"{len(locked)} are closed, for example {locked[0] if locked else ''}; ask {owner} to run install.sh again")
    man = os.path.join(wdir, "MANIFEST.sha256")
    lk = os.path.join(wdir, ".manifest.lock")
    line((not os.path.exists(man) or writable(man, "file")) and (not os.path.exists(lk) or writable(lk, "file")), "you can add to the weather checksum list", f"ask {owner} to run install.sh again")
    for rel, what in (("tables/fire/GEOGRID.TBL", "table of fuel and terrain maps"), ("tables/fire/METGRID.TBL", "metgrid table"), ("tables/fire/Vtable.HRRR.prs", "HRRR variable table"),
                      ("static/WPS_GEOG", "WPS geography data"), (planner.DEFAULTS["terrain_layer"], "fine terrain map")):
        line(os.path.exists(os.path.join(ROOT, rel)), f"{what}: {rel}", f"missing; tell {owner}")
    rel_, listed = planner.releases_available(planner.DEFAULTS)
    line(listed, "fuel maps installed: " + (", ".join(f"LF{y}" for y in rel_) if listed else "none found"), f"tell {owner}")
    for f in ("namelist.input", "namelist.fire.sb40"):
        line(os.path.isfile(os.path.join(HOME, "templates", f)), f"model settings template: {f}", f"the release is incomplete; tell {owner}")
    for exe in ("sbatch", "squeue", "sacct", "srun", "curl"):
        line(bool(shutil.which(exe)), f"command found: {exe}", "not on a CCR login node?")
    for exe in ("geogrid.exe", "ungrib.exe", "metgrid.exe"):
        line(bool(shutil.which(exe)), f"WPS program found: {exe}", "the WPS module did not load; run: source " + os.path.join(HOME, "setup.sh"))
    line(bool(tables_dir()), "WRF's run tables found", "the WRF module did not load")
    line(bool(shutil.which("real.exe")) or bool(tables_dir() and os.path.exists(os.path.join(tables_dir(), "real.exe")))
         or bool(glob.glob(os.path.join(os.environ.get("EBROOTWRF", "/nonexistent"), "**", "real.exe"), recursive=True)), "WRF programs found: real.exe, wrf.exe", "the WRF module did not load")
    try:
        import numpy, netCDF4          # noqa: F401
        line(True, f"Python {sys.version_info.major}.{sys.version_info.minor} with numpy and netCDF4")
    except Exception as ex:
        line(False, f"Python cannot load numpy or netCDF4 ({ex})", f"tell {owner}")
    if not a.offline:
        r = run_cmd(["curl", "-sI", "-m", "20", hrrr.URL.format(c=_dt.datetime(2025, 8, 7, 18), f=0)])
        line(r.returncode == 0 and " 200" in (r.stdout or "").split("\n")[0], "NOAA's weather archive can be reached from here", "no way out to the internet from this machine", soft=True)
    free = shutil.disk_usage(ROOT).free / 1e9
    line(free > 200, f"free space in the project folder: {free:,.0f} GB", "under 200 GB: large fires will not fit", soft=True)
    say()
    if n["bad"]:
        bad(f"{n['bad']} things must be fixed before you plan or submit" + (f" ({n['warn']} more to look at)" if n["warn"] else ""))
        return 1
    good("ready" + (f" ({n['warn']} things to look at, marked !)" if n["warn"] else ""))
    nxt(f"make a folder for your batch   mkdir {os.path.join(ROOT, 'batches')}/YOUR_BATCH_NAME",
        "put your sheet in it, then    wrf-batch plan YOUR_BATCH_NAME")


def pump(name):
    """Start queued fires while fewer than max_active are in progress. Returns the fires started."""
    cfg, fires = load_plan(name)
    by = {e["id"]: e for e in fires}
    started = []
    with Lock(os.path.join(bdir(name), ".pump.lock")):
        b = budget(name)
        limit_active = int(b.get("max_active", cfg["max_active"]))
        wdir = planner.root_path(cfg["weather_dir"])
        states = {fid: state(name, fid) for fid in b.get("queue", [])}
        active = sum(1 for e in fires if (state(name, e["id"]) or {}).get("status") in ("queued", "new"))
        waiting = {}
        import types
        again = list(b.get("retry_queue", []))
        while again and active < limit_active:          # fires being started again come before new ones
            fid = again.pop(0)
            try:
                jid = retry_one(types.SimpleNamespace(name=name, id=fid))
                started.append((fid, jid)); active += 1 if jid else 0
            except (SystemExit, Exception) as ex:       # one fire's trouble must not keep the others from starting
                say(f"  {fid}: not started again: {type(ex).__name__ + ': ' if not isinstance(ex, SystemExit) else ''}{ex}")
            b = budget(name); b["retry_queue"] = list(again); save_budget(name, b)
        for fid in b.get("queue", []):
            if active >= limit_active:
                break
            if states[fid]:
                continue
            e = by[fid]
            miss = hrrr.missing(wdir, e["start"], e["end"]) if int(cfg["keep_weather"]) else []
            if miss:
                waiting[fid] = f"weather files missing for {len(miss)} hours (wrf-batch weather {name})"; continue
            try:
                started.append((fid, start_fire(name, e, cfg))); active += 1
            except Exception as ex:
                waiting[fid] = f"could not be submitted: {ex}"
        b = budget(name)
        b["waiting"] = waiting
        save_budget(name, b)
    write_status(name)
    return started


# ---------------------------------------------------------------- status, retry, stop
def progress(run_dir):
    f = os.path.join(run_dir, "rsl.error.0000")
    if not os.path.exists(f):
        return None
    with open(f, "rb") as fh:
        fh.seek(0, 2); size = fh.tell(); fh.seek(max(0, size - 200_000))
        tail = fh.read().decode("utf-8", "replace")
    m = re.findall(r"Timing for main: time (\d{4}-\d\d-\d\d_\d\d:\d\d:\d\d) on domain\s+1:", tail)
    return _dt.datetime.strptime(m[-1], "%Y-%m-%d_%H:%M:%S") if m else None


def write_status(name, show_all=False):
    cfg, fires = load_plan(name)
    b = budget(name)
    sts = {e["id"]: state(name, e["id"]) for e in fires}
    js = slurm_state([j for s in sts.values() if s and s.get("status") == "queued" for j in copies_of(s)])
    L = [f"Batch {name}   {_dt.datetime.now():%Y-%m-%d %H:%M}   {spent(b):,.0f} core-hours used or set aside so far", ""]
    L.append(f"{'FIRE':<26} {'STAGE':<26} {'STATE':<10} {'JOB':<10} {'REACHED':<12} {'DONE':>5} {'GATES':<16} {'CORE-H':>8}  NOTE")
    count = {}
    hidden = 0
    for e in fires:
        s = sts[e["id"]]
        d = fdir(name, e["id"])
        if not s:
            if e["id"] in b.get("queue", []):
                kind, note = "waiting", b.get("waiting", {}).get(e["id"], "in the queue")
            else:
                kind, note = e["status"], " | ".join(e.get("blocked", []) + e.get("review", []))[:110] if e["status"] != "ready" else "not submitted"
            count[kind] = count.get(kind, 0) + 1
            if show_all or kind == "waiting":
                L.append(f"{e['id']:<26} {'-':<26} {kind:<10} {'-':<10} {'-':<12} {'-':>5} {'-':<16} {'-':>8}  {note}")
            else:
                hidden += 1
            continue
        stage = s["stage"]
        label = f"{stage} {STAGES[stage]}" + (f" (job {s['segment']})" if stage == "X" and s.get("segment", 1) > 1 else "")
        stt = s["status"]
        if e["id"] in b.get("retry_queue", []):
            stt, s = "waiting", dict(s, detail="will be started again when a place is free")
        if stt == "queued":
            jid, js_ = job_now(d, s, js)
            stt = (js_ or ("queued",))[0].lower()
            s = dict(s, job=jid)
            w = winner(d, s) if stage == "X" else None
            if w and os.path.exists(race_file(d, s)):
                o = next((o for o in json.load(open(race_file(d, s)))["copies"] if str(o["job"]) == str(w["job"])), None)
                if o:
                    s["detail"] = f"on {nodes.short(o['type'])}, {o['nodes']} node{'s' if o['nodes'] > 1 else ''}; about {o['run_h']:.0f} h from {w['started'][5:16]}"
        count[stt] = count.get(stt, 0) + 1
        gates = " ".join(f"{g}:{(gate_status(d, g)[0] or '-')[0]}" for g in "ABCDE")
        reached, pct = "-", "-"
        if stage == "X":
            p = progress(os.path.join(d, "run"))
            if p:
                reached = f"{p:%m-%d %H:%M}"
                pct = f"{100 * (p - e['start']).total_seconds() / (e['end'] - e['start']).total_seconds():.0f}%"
        used = sum(b["fires"].get(e["id"], {}).values())
        L.append(f"{e['id']:<26} {label:<26} {stt:<10} {str(s.get('job', '-')):<10} {reached:<12} {pct:>5} {gates:<16} {used:>8,.0f}  {s.get('detail', '')[:140]}")
    L.insert(1, "  " + ", ".join(f"{k}: {v}" for k, v in sorted(count.items())))
    if hidden:
        L.append(f"({hidden} fires not submitted are not listed; see them with: wrf-batch status {name} --all)")
    L.append("")
    L.append("Gates: P pass, W warning, F fail, - not run yet. Details: batches/%s/fires/<FIRE>/gates/GATES.txt" % name)
    txt = "\n".join(L) + "\n"
    p = os.path.join(bdir(name), "STATUS.txt")
    with open(p + ".tmp", "w") as f:
        f.write(txt)
    os.replace(p + ".tmp", p)
    return txt


def cmd_status(a):
    if not a.name:
        names = sorted(n for n in (os.listdir(os.path.join(ROOT, "batches")) if os.path.isdir(os.path.join(ROOT, "batches")) else [])
                       if os.path.exists(os.path.join(bdir(n), "plan.json")))
        if not names:
            say("no batches yet; make one with: wrf-batch plan SHEET"); return
        say(f"{'BATCH':<28} {'FIRES':>5} {'STARTED':>8} {'DONE':>5} {'FAILED':>7}  PLANNED")
        for n in names:
            d = json.load(open(os.path.join(bdir(n), "plan.json")))
            sts = [state(n, e["id"]) for e in d["fires"]]
            say(f"{n:<28} {len(sts):>5} {sum(1 for s in sts if s):>8} {sum(1 for s in sts if s and s['status'] == 'done'):>5} "
                f"{sum(1 for s in sts if s and s['status'] == 'failed'):>7}  {d.get('planned', '')[:16]}")
        return
    heal(a.name)
    if budget(a.name).get("retry_queue") or budget(a.name).get("queue"):
        pump(a.name)                     # fill any free place (fires started under an older release do not do it themselves)
    txt = write_status(a.name, a.all)
    title(f"Status of batch {a.name}")
    say(pretty(txt))
    sts = {e["id"]: state(a.name, e["id"]) for e in load_plan(a.name)[1]}
    rq = set(budget(a.name).get("retry_queue", []))
    failed = [f for f, s in sts.items() if s and s.get("status") == "failed" and f not in rq]
    hints = []
    if failed:
        hints += [f"why a fire failed     cat {os.path.join(fdir(a.name, failed[0]), 'gates', 'GATES.txt')}",
                  f"start it again        wrf-batch retry {a.name} {failed[0]}" + (f"     (all {len(failed)} failed fires: wrf-batch retry {a.name} --status failed)" if len(failed) > 1 else "")]
    if hints:
        nxt(*hints)


def cmd_queue(a):
    """For every simulation submitted: each node type's predicted start, run time and finish, and what happened."""
    cfg, fires = load_plan(a.name)
    title(f"Node choice in batch {a.name}")
    say("  A simulation goes to the node type where waiting plus running ends soonest. One copy is entered per type;")
    say("  the first to start cancels the others. 'held' copies may only start if the predicted winner is late.")
    say()
    errs, shown = {}, 0
    for e in fires:
        d = fdir(a.name, e["id"])
        for rf in sorted(glob.glob(os.path.join(d, "logs", "race_*.json"))):
            r = json.load(open(rf))
            try:
                w = json.load(open(rf[:-5] + ".claim"))
            except (OSError, ValueError):
                w = None
            t0 = _dt.datetime.strptime(r["submitted"], "%Y-%m-%d %H:%M:%S")
            if w:
                o = next((o for o in r["copies"] if str(o["job"]) == str(w["job"])), None)
                if o and o.get("wait_h") is not None:
                    act = (_dt.datetime.strptime(w["started"], "%Y-%m-%d %H:%M:%S") - t0).total_seconds() / 3600
                    errs.setdefault(o["type"], []).append((o["wait_h"], act))
            if a.id and e["id"] != a.id:
                continue
            shown += 1
            say(c(f"  {e['id']}   entered {t0:%m-%d %H:%M}", "1"))
            say(f"    {'NODE TYPE':<17} {'NODES':>5} {'STARTS':>12} {'WAIT h':>7} {'RUN h':>6} {'DONE BY':>12} {'CORE-H':>8}  JOB")
            for o in r["copies"]:
                hrs = lambda k: "?" if o.get(k) is None else f"{o[k]:.0f}"
                at = lambda k: "?" if o.get(k) is None else f"{t0 + _dt.timedelta(hours=o[k]):%m-%d %H:%M}"
                what = ("started first " + w["started"][5:16] if str(o["job"]) == str(w["job"]) else "cancelled") if w else \
                       (f"held until {t0 + _dt.timedelta(hours=o['hold_h']):%m-%d %H:%M}" if o["hold_h"] else "waiting")
                say(f"    {nodes.short(o['type']):<17} {o['nodes']:>5} {at('wait_h'):>12} {hrs('wait_h'):>7} {o['run_h']:>6.0f} {at('finish_h'):>12} {o['core_h']:>8,.0f}  {o['job']}  {what}")
            say()
    if not shown:
        info("no simulation has been submitted yet; each one appears here once its test run has passed")
    if errs:
        say(c("  How good Slurm's predictions have been (hours waited: predicted, actual)", "1"))
        for k, v in errs.items():
            say(f"    {nodes.short(k):<17} " + ", ".join(f"{x:.0f}/{y:.0f}" for x, y in v[-12:]))


def cmd_settings(a):
    cfg = planner.load_conf(os.path.join(ROOT, "batch.conf"), os.path.join(bdir(a.name), "batch.conf") if a.name else None)
    say("Settings (key = value). Lab-wide: %s/batch.conf. For one batch: wrf-batch plan SHEET --name N --set key=value" % ROOT)
    for k, v, d in planner.SETTINGS:
        if d is None:
            say(f"\n{k}")
        else:
            say(f"  {k:<24} {str(cfg[k]) or '(blank)':<26} {d}" + ("" if cfg[k] == v else f"   [default {v}]"))


def cmd_retry(a):
    import types
    if bool(a.id) == bool(a.status):
        raise SystemExit("name one fire (wrf-batch retry NAME FIRE) or a state (wrf-batch retry NAME --status failed)")
    title(f"Retry in batch {a.name}")
    if a.id:
        retry_one(a); write_status(a.name); return
    want = {x.strip().lower() for x in a.status.split(",")}
    if "all" in want:
        want = {"failed", "stopped"}
    if want - {"failed", "held", "stopped"}:
        raise SystemExit("--status takes failed, stopped or all")
    cfg, fires = load_plan(a.name)
    ids = [e["id"] for e in sorted(fires, key=lambda e: e.get("est_core_h", 0)) if (state(a.name, e["id"]) or {}).get("status") in want]
    if not ids:
        warn(f"no fire is {' or '.join(sorted(want))}")
        return
    with Lock(os.path.join(bdir(a.name), ".budget.lock")):        # they take their turn like any other fire, cheapest first
        b = budget(a.name)
        b["retry_queue"] = [f for f in b.get("retry_queue", []) if f not in ids] + ids
        save_budget(a.name, b)
    log("batch_retry_many", batch=a.name, status=",".join(sorted(want)), fires=len(ids))
    started = pump(a.name)
    b = budget(a.name)
    left = len(b.get("retry_queue", []))
    info(f"{len(ids)} fires to start again; {len(started)} started now, {left} wait for a free place "
         f"(at most {b.get('max_active', cfg['max_active'])} fires in progress at once)")


def retry_one(a):
    cfg, fires = load_plan(a.name)
    e = next((x for x in fires if x["id"] == a.id), None)
    st = state(a.name, a.id)
    if not e or not st:
        raise SystemExit(f"{a.id} has not been started in batch {a.name}")
    if st["status"] == "queued" and any(v[0] in ACTIVE for v in slurm_state(copies_of(st)).values()):
        raise SystemExit(f"{a.id} still has job {st['job']} queued or running")
    log("batch_retry", batch=a.name, fire=a.id, stage=st["stage"])
    stage = st["stage"]
    st["attempts"][stage] = st["attempts"].get(stage, 0) + 1
    d = fdir(a.name, a.id)
    note = os.path.join(d, "logs", "last_failure.txt")
    if os.path.exists(note):
        os.replace(note, note + f".{_dt.datetime.now():%Y%m%d_%H%M%S}")
    aside = lambda gs: [os.replace(os.path.join(d, "gates", f"gate_{g}.json"), os.path.join(d, "gates", f"gate_{g}.json.before_{_dt.datetime.now():%Y%m%d_%H%M%S}"))
                        for g in gs if os.path.exists(os.path.join(d, "gates", f"gate_{g}.json"))]
    if stage == "W":
        redo = aside("AB")
        if redo and getattr(a, "rebuild", False):   # asked for: make the files again from nothing
            stamp = f"{_dt.datetime.now():%Y%m%d_%H%M%S}"
            for x in ("inputs", "wps"):
                os.replace(os.path.join(d, x), os.path.join(d, f"{x}.before_{stamp}"))
                os.makedirs(os.path.join(d, x))
            open(os.path.join(d, "wps", "namelist.wps"), "w").write(namelist_wps(e, cfg, e["start"], e["start"]))
        for m in glob.glob(os.path.join(d, "inputs", "*")):
            os.chmod(m, 0o644)
        jid = submit_w(a.name, e, cfg, st)
    elif stage == "P":
        aside("CD"); jid = submit_p(a.name, e, cfg, st)
    else:
        if st.get("status") != "held":          # a held job was never submitted; a failed one is done again
            st["segment"] = max(0, st["segment"] - 1)
        aside("E"); jid = submit_x(a.name, e, cfg, st)
    if jid:
        good(f"{a.id}: step {stage} ({STAGES[stage]}) submitted again as Slurm job {jid}; earlier results are kept beside the new ones")
    else:
        warn(f"{a.id}: step {stage} was not submitted: " + state(a.name, a.id).get("detail", ""))
    return jid


def cmd_stop(a):
    cfg, fires = load_plan(a.name)
    ids = [a.id] if a.id else [e["id"] for e in fires]
    log("batch_stop", batch=a.name, fire=a.id or "ALL")
    title(f"Stop in batch {a.name}")
    n = 0
    with Lock(os.path.join(bdir(a.name), ".budget.lock")):
        b = budget(a.name)
        b["retry_queue"] = [f for f in b.get("retry_queue", []) if a.id and f != a.id]
        if not a.id:
            b["queue"] = [f for f in b.get("queue", []) if state(a.name, f)]
        save_budget(a.name, b)
    if a.id and not state(a.name, a.id):
        with Lock(os.path.join(bdir(a.name), ".budget.lock")):
            b = budget(a.name)
            if a.id in b.get("queue", []):
                b["queue"].remove(a.id); save_budget(a.name, b)
                say(f"{a.id} taken out of the queue (it had not started)")
    for fid in ids:
        st = state(a.name, fid)
        if st and st.get("status") == "queued":
            for j in [st.get("follower")] + copies_of(st):
                if j:
                    run_cmd(["scancel", str(j)])
            put_state(a.name, fid, st, event="stopped", status="stopped", detail="stopped by hand; start it again with wrf-batch retry")
            good(f"{fid}: jobs cancelled; output so far is kept")
            n += 1
    say(f"{n} fires stopped" + ("" if a.id else "; fires not yet started were taken out of the queue"))
    write_status(a.name)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="wrf-batch", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan"); p.add_argument("sheet"); p.add_argument("--name"); p.add_argument("--conf"); p.add_argument("--set", action="append")
    p = sub.add_parser("weather"); p.add_argument("name"); p.add_argument("--only"); p.add_argument("--check", action="store_true")
    p.add_argument("--verify", action="store_true"); p.add_argument("--remove", action="store_true"); p.add_argument("--keep", default=""); p.add_argument("--save"); p.add_argument("--force", action="store_true"); p.add_argument("--jobs", type=int, default=4)
    p = sub.add_parser("submit"); p.add_argument("name"); p.add_argument("--only"); p.add_argument("--mail")
    p.add_argument("--email"); p.add_argument("--rows"); p.add_argument("--status"); p.add_argument("--save-weather")
    p.add_argument("--include-review", action="store_true"); p.add_argument("--max-active", type=int); p.add_argument("--dry-run", action="store_true")
    p = sub.add_parser("status"); p.add_argument("name", nargs="?"); p.add_argument("--all", action="store_true")
    p = sub.add_parser("settings"); p.add_argument("name", nargs="?")
    p = sub.add_parser("queue"); p.add_argument("name"); p.add_argument("id", nargs="?")
    p = sub.add_parser("check"); p.add_argument("--offline", action="store_true")
    p = sub.add_parser("retry"); p.add_argument("name"); p.add_argument("id", nargs="?"); p.add_argument("--status"); p.add_argument("--rebuild", action="store_true")
    p = sub.add_parser("stop"); p.add_argument("name"); p.add_argument("id", nargs="?")
    p = sub.add_parser("advance"); p.add_argument("name"); p.add_argument("id"); p.add_argument("--job")
    for n in ("job-wps", "job-prep", "job-run"):
        p = sub.add_parser(n); p.add_argument("name"); p.add_argument("id"); p.add_argument("--ranks", type=int, default=1); p.add_argument("--race", default="")
    a = ap.parse_args(argv)
    os.umask(0o002)                      # shared folders: what one person makes, the group can use
    fn = {"plan": cmd_plan, "weather": cmd_weather, "submit": cmd_submit, "status": cmd_status, "settings": cmd_settings, "queue": cmd_queue, "check": cmd_check, "retry": cmd_retry, "stop": cmd_stop,
          "advance": cmd_advance, "job-wps": job_wps, "job-prep": job_prep, "job-run": job_run}[a.cmd]
    rc = fn(a)
    sys.exit(rc or 0)


if __name__ == "__main__":
    main()
