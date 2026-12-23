"""Turn the rows of a fire sheet into a run plan: for every fire its ID, UTC window, domains, fuel map, weather hours,
size and cost, and whether it is ready, needs review, or is blocked. Pure calculation: nothing is created or submitted."""
import datetime as _dt
import glob
import math
import os
import re
try:
    from zoneinfo import ZoneInfo
except ImportError:                      # Python older than 3.9
    ZoneInfo = None
from .common import ROOT
from . import sheet

SETTINGS = [
    # (key, default, what it means) - shown by `wrf-batch settings` and on the website
    ("Times", None, None),
    ("timezone", "America/Los_Angeles", "time zone of the sheet's local times (not used for columns given in UTC)"),
    ("spinup_hours", 2, "hours of weather simulated before the ignition, so the winds settle"),
    ("default_sim_hours", 24, "hours simulated after ignition when the sheet gives no end time"),
    ("max_sim_hours", 72, "longest time simulated after ignition; a fire that lasted longer is cut here"),
    ("history_minutes", 15, "minutes between saved pictures of the fire area"),
    ("Simulated area", None, None),
    ("extent_factor", 2.0, "without an extent in the sheet, the fire is given room to reach this many times sqrt(final area) from the ignition"),
    ("margin_km", 3.0, "clear ground kept between the fire's extent and the edge of the fire area"),
    ("min_fire_cells", 217, "smallest fire area, in 100 m cells per side"),
    ("max_fire_cells", 811, "largest fire area, in 100 m cells per side; a fire needing more is blocked"),
    ("outer_margin_cells", 15, "900 m cells of weather domain around the fire area, each side"),
    ("min_outer_cells", 97, "smallest weather domain, in 900 m cells per side (97 lets one 64-core node be used fully)"),
    ("outer_dx_m", 900, "cell size of the weather domain, metres"),
    ("fire_ratio", 9, "weather-domain cell / fire-area cell (900 m / 9 = 100 m)"),
    ("fire_mesh_ratio", 4, "fire-area cell / fire-mesh cell (100 m / 4 = 25 m)"),
    ("min_patch", 12, "fewest cells per side that each processor core is given"),
    ("time_step_s", 3, "model time step, seconds"),
    ("Data", None, None),
    ("fuel_root", "static/landfire", "folder of the LANDFIRE fuel maps (one folder per release)"),
    ("fuel_releases", "2016,2022,2023,2024,2025", "releases assumed when that folder cannot be listed"),
    ("terrain_layer", "static/elevation/CA_1s", "fine elevation map for the fire area"),
    ("weather_dir", "inputs/weather/hrrr", "where the HRRR weather files are kept"),
    ("keep_weather", 0, "0: each fire downloads its own weather when its first job starts, and the files are removed once its inputs pass their checks; 1: weather is downloaded beforehand with wrf-batch weather and kept"),
    ("base_namelist", "", "the model settings every fire starts from; blank = the release's templates/namelist.input"),
    ("namelist_fire", "", "the fuel table (namelist.fire) copied into every run; blank = the release's templates/namelist.fire.sb40 (WRF's own values, with code 204 allowed); none = no file"),
    ("bounds", "32.0,42.2,-125.0,-114.0", "south,north,west,east: an ignition outside this box is blocked"),
    ("max_ignition_outside_m", 200, "an ignition point further than this outside the mapped perimeter is set aside for review"),
    ("Cluster", None, None),
    ("partition", "general-compute", "Slurm partition"),
    ("qos", "general-compute", "Slurm QOS"),
    ("account", "", "Slurm account; blank = your default"),
    ("constraint", "SAPPHIRE-RAPIDS-IB", "node type the simulations run on"),
    ("cores_per_node", 64, "cores on that node type"),
    ("max_nodes", 24, "most nodes one fire may use"),
    ("wall_target_h", 60, "a fire gets more nodes until one job is expected to finish within this many hours"),
    ("wall_limit_h", 72, "longest job the cluster allows, hours"),
    ("wall_margin", 1.5, "safety factor on the expected run time"),
    ("max_segments", 3, "most jobs in a row for one fire (each resumes from the last saved state)"),
    ("restart_minutes", 720, "simulated minutes between saved states to resume from"),
    ("keep_restarts", 2, "saved states kept per fire while it runs (older ones are removed; 0 keeps all)"),
    ("keep_test_output", 0, "1 keeps the output file of the 2-minute test run; 0 removes it once the test is checked"),
    ("test_cores", 16, "cores for the start files and the test run, on part of a node of any type so it starts soon (32 or 48 for large fires); 0 = a whole node of the simulation's type"),
    ("smoke_minutes", 2, "simulated minutes of the test run that measures the speed"),
    ("min_free_gb", 50, "a simulation is not started unless its output fits with this many gigabytes to spare"),
    ("max_active", 20, "fires in progress at once; when one is done the next in the queue starts"),
    ("node_types", "SAPPHIRE-RAPIDS-IB:64:114,ICE-LAKE-IB:56:169,CASCADE-LAKE-IB:40:207", "node types a simulation may use, as type:cores:cost; it goes where waiting plus running ends soonest"),
    ("race", 1, "1: one copy of a simulation is entered per node type and the first to start cancels the others; 0: only the predicted best"),
    ("max_cost_ratio", 2.0, "node choices costing more than this many times the cheapest choice's core-hours are not considered"),
    ("cost_a_us", 114, "cost model: microseconds per column update on this node type"),
    ("cost_k", 110, "cost model: overhead constant for small patches"),
    ("bytes_per_cell_frame", 2744, "output size model: bytes per fire-area cell per saved picture (measured on Eaton)"),
]
DEFAULTS = {k: v for k, v, d in SETTINGS if d is not None}
LANDFIRE_RELEASES = [2016, 2019, 2020, 2022, 2023, 2024, 2025]   # every release since the 2016 remap
HRRR_ERAS = [(_dt.datetime(2018, 7, 12, 12), "HRRRv2"), (_dt.datetime(2020, 12, 2, 12), "HRRRv3"), (_dt.datetime(2100, 1, 1), "HRRRv4")]
ACRE_KM2 = 0.00404686


def load_conf(*paths):
    c = dict(DEFAULTS)
    for p in paths:
        if p and os.path.exists(p):
            for line in open(p):
                line = line.split("#", 1)[0].strip()
                if "=" in line:
                    k, v = [x.strip() for x in line.split("=", 1)]
                    if k not in DEFAULTS:
                        raise SystemExit(f"{p}: unknown setting '{k}'")
                    d = DEFAULTS[k]
                    c[k] = type(d)(float(v)) if isinstance(d, int) and not isinstance(d, bool) else (float(v) if isinstance(d, float) else v)
    return c


def root_path(p):
    return p if os.path.isabs(p) else os.path.join(ROOT, p)


def fire_id(name, year):
    s = re.sub(r"[^A-Z0-9]+", "_", str(name).upper()).strip("_")
    return f"{s}_{int(year)}" if year else s


def releases_available(cfg):
    found = sorted(int(p.split(os.sep)[-3][2:]) for p in glob.glob(os.path.join(root_path(cfg["fuel_root"]), "LF20??", "FBFM40", "index")))
    return (found, True) if found else ([int(x) for x in str(cfg["fuel_releases"]).split(",")], False)


def model_sps(U, ranks, cfg):
    """Seconds per coarse step from the campaign's cost model."""
    side = math.sqrt(U / ranks)
    return U * cfg["cost_a_us"] * (1 + cfg["cost_k"] / side) / ranks * 1e-6


def factor(r):
    """Most square px x py with px * py = r, px <= py (how WRF splits r ranks over a square domain)."""
    px = max(d for d in range(1, int(math.isqrt(r)) + 1) if r % d == 0)
    return px, r // px


def _wall(sps, steps, cfg):
    return sps * steps * cfg["wall_margin"] / 3600 + 1


def _finish(best, cfg):
    best["segments"] = max(1, math.ceil(best["wall_h"] / (cfg["wall_limit_h"] - 2)))
    best["core_h"] = best["nodes"] * int(cfg["cores_per_node"]) * best["wall_h"]
    return best


def plan_size(fx, fy, base_ox, base_oy, steps, cfg):
    """Plan time: the fewest whole nodes that finish inside the wall target, and the outer domain big enough
    for that many ranks (every rank's patch at least min_patch cells a side on both domains)."""
    cores, mp, r9, best = int(cfg["cores_per_node"]), int(cfg["min_patch"]), int(cfg["fire_ratio"]), None
    for n in range(1, int(cfg["max_nodes"]) + 1):
        r = n * cores
        if n == 1:                                # a very small fire area cannot use a whole node's cores
            r = max(1, min(r, ((fx - 1) // mp) * ((fy - 1) // mp)))
        px, py = factor(r)
        if (min(fx, fy) - 1) // py < mp and best:
            break
        ox, oy = max(base_ox, mp * py + 1), max(base_oy, mp * py + 1)
        U = (ox - 1) * (oy - 1) + (fx - 1) * (fy - 1) * r9
        sps = model_sps(U, r, cfg)
        best = dict(nodes=n, ranks=r, sps=sps, wall_h=_wall(sps, steps, cfg), ox=ox, oy=oy, U=U)
        if best["wall_h"] <= cfg["wall_target_h"]:
            break
    return _finish(best, cfg)


def size_run(U, cap, steps, cfg, sps_meas=None, ranks_meas=None, max_nodes=None):
    """Run time: domains exist, so ranks are limited by their cap. With a measured rate (the smoke run) the model
    is scaled to it. Fewest whole nodes inside the wall target; else the most useful nodes and several segments."""
    cores, best, last_r = int(cfg["cores_per_node"]), None, 0
    scale = sps_meas / model_sps(U, ranks_meas, cfg) if sps_meas and ranks_meas else 1.0
    for n in range(1, int(max_nodes or cfg["max_nodes"]) + 1):
        r = min(cap, n * cores)
        if r <= last_r:
            break
        last_r = r
        sps = model_sps(U, r, cfg) * scale
        best = dict(nodes=n, ranks=r, sps=sps, wall_h=_wall(sps, steps, cfg))
        if best["wall_h"] <= cfg["wall_target_h"]:
            break
    return _finish(best, cfg)


def _pacific_offset(t):
    """Hours behind UTC for a local US Pacific time: 7 during daylight saving (second Sunday of March 02:00 to
    first Sunday of November 02:00, the rule since 2007), else 8."""
    def nth_sunday(month, n):
        d = _dt.datetime(t.year, month, 1)
        return d + _dt.timedelta(days=(6 - d.weekday()) % 7 + 7 * (n - 1), hours=2)
    return 7 if nth_sunday(3, 2) <= t < nth_sunday(11, 1) else 8


def _to_utc(zone):
    """A function turning a local time in `zone` into UTC (both without tzinfo)."""
    if ZoneInfo is not None:
        try:
            tz = ZoneInfo(zone)
            return lambda t: t.replace(tzinfo=tz).astimezone(_dt.timezone.utc).replace(tzinfo=None)
        except Exception:
            pass
    if zone in ("America/Los_Angeles", "US/Pacific"):
        return lambda t: t + _dt.timedelta(hours=_pacific_offset(t))
    if zone.upper() in ("UTC", "GMT"):
        return lambda t: t
    raise SystemExit(f"time zone {zone}: this Python has no time-zone data; use America/Los_Angeles or UTC, or give UTC columns in the sheet")


def _cells(km, cfg):
    fdx = cfg["outer_dx_m"] / cfg["fire_ratio"]
    r = int(cfg["fire_ratio"])
    return r * math.ceil(km * 1000 / fdx / r) + 1


def build(rows, cfg, sheet_name=""):
    """Return the list of plan entries (dicts), in sheet order."""
    to_utc = _to_utc(cfg["timezone"])
    avail, listed = releases_available(cfg)
    b = [float(x) for x in str(cfg["bounds"]).split(",")]
    ids = {}
    for r in rows:
        y = r.get("year") or (sheet.to_time(r.get("ignition_local") or r.get("ignition_utc")) or _dt.datetime(1, 1, 1)).year
        ids.setdefault(fire_id(r["name"], y), []).append(r)
    plan = []
    for r in rows:
        e = dict(row=r["_row"], name=str(r["name"]), notes=[], review=[], blocked=[])
        try:
            ign_l, end_l = sheet.to_time(r.get("ignition_local")), sheet.to_time(r.get("end_local"))
            ign = sheet.to_time(r.get("ignition_utc")) or (to_utc(ign_l) if ign_l else None)
            end = sheet.to_time(r.get("end_utc")) or (to_utc(end_l) if end_l else None)
        except ValueError as ex:
            ign = end = None; e["blocked"].append(str(ex))
        year = int(r["year"]) if r.get("year") else (ign.year if ign else 0)
        base = fire_id(r["name"], year)
        e["id"] = base if len(ids.get(base, [])) <= 1 else f"{base}_{int(r['objectid']) if r.get('objectid') else r['_row']}"
        if len(ids.get(base, [])) > 1:
            e["notes"].append(f"{len(ids[base])} fires share the name {base}; the sheet's ID was added to tell them apart")
        e["year"] = year
        lat, lon = sheet.to_float(r.get("lat")), sheet.to_float(r.get("lon"))
        if lat is None or lon is None:
            e["blocked"].append("no ignition latitude/longitude")
        elif not (b[0] <= lat <= b[1] and b[2] <= lon <= b[3]):
            e["blocked"].append(f"ignition {lat}, {lon} is outside the area the fuel and terrain maps cover")
        if ign is None and not e["blocked"]:
            e["blocked"].append("no ignition time")
        if str(r.get("skip") or "").strip().lower() in ("1", "yes", "y", "true", "x"):
            e["blocked"].append("marked skip in the sheet")
        if e["blocked"]:
            e["status"] = "blocked"; plan.append(e); continue
        if r.get("year") and ign_l and ign_l.year != year:
            e["review"].append(f"the sheet's year {year} differs from the ignition date {ign_l:%Y-%m-%d}")
        # --- window
        asked = ((end - ign).total_seconds() / 3600 if end else float(cfg["default_sim_hours"]))
        if end is None:
            e["notes"].append(f"no end time in the sheet: {cfg['default_sim_hours']} h used")
        if end is not None and asked <= 0:
            e["blocked"].append("the end time is not after the ignition"); e["status"] = "blocked"; plan.append(e); continue
        cap = float(r["sim_hours"]) if r.get("sim_hours") else float(cfg["max_sim_hours"])
        sim_h = min(asked, cap)
        if asked > cap + 0.05:
            e["notes"].append(f"window cut to {cap:g} h after ignition (the sheet asks for {asked:.0f} h)")
        start = (ign - _dt.timedelta(hours=float(cfg["spinup_hours"]))).replace(minute=0, second=0, microsecond=0)
        stop = ign + _dt.timedelta(hours=sim_h)
        stop = stop.replace(minute=0, second=0, microsecond=0) + (_dt.timedelta(hours=1) if (stop.minute or stop.second) else _dt.timedelta(0))
        e.update(ignition_lat=lat, ignition_lon=lon, ignition=ign, start=start, end=stop, asked_h=round(asked, 1),
                 sim_h=round((stop - ign).total_seconds() / 3600, 1), run_h=round((stop - start).total_seconds() / 3600, 1))
        e["weather_hours"] = int((stop - start).total_seconds() // 3600) + 1
        e["hrrr"] = next(n for t, n in HRRR_ERAS if start < t)
        if start < _dt.datetime(2014, 10, 1):
            e["blocked"].append("before the HRRR archive starts (October 2014)")
        # --- domains
        acres = sheet.to_float(r.get("acres")) or 0.0
        km_lat = 111.2; km_lon = 111.2 * math.cos(math.radians(lat))
        ext = [sheet.to_float(r.get(k)) for k in ("min_lat", "max_lat", "min_lon", "max_lon")]
        if all(v is not None for v in ext):
            lo_la, hi_la, lo_lo, hi_lo = min(ext[0], lat), max(ext[1], lat), min(ext[2], lon), max(ext[3], lon)
            clat, clon = (lo_la + hi_la) / 2, (lo_lo + hi_lo) / 2
            side_y = (hi_la - lo_la) * km_lat + 2 * cfg["margin_km"]; side_x = (hi_lo - lo_lo) * km_lon + 2 * cfg["margin_km"]
            e["extent"] = "from the sheet"
        else:
            reach = cfg["extent_factor"] * math.sqrt(acres * ACRE_KM2)
            clat, clon = lat, lon
            side_x = side_y = 2 * (reach + cfg["margin_km"])
            e["extent"] = "estimated from acres" if acres else "smallest domain (no acres, no extent)"
        fx = max(_cells(side_x, cfg), int(cfg["min_fire_cells"])); fy = max(_cells(side_y, cfg), int(cfg["min_fire_cells"]))
        if max(fx, fy) > cfg["max_fire_cells"]:
            e["blocked"].append(f"fire area {fx} x {fy} cells ({(fx - 1) / 10:.0f} x {(fy - 1) / 10:.0f} km) is over the limit of "
                                f"{cfg['max_fire_cells']}: give the fire's extent in the sheet, a shorter sim_hours with a smaller extent, or raise max_fire_cells")
        r9 = int(cfg["fire_ratio"])
        ox = max((fx - 1) // r9 + 2 * int(cfg["outer_margin_cells"]), int(cfg["min_outer_cells"]))
        oy = max((fy - 1) // r9 + 2 * int(cfg["outer_margin_cells"]), int(cfg["min_outer_cells"]))
        mp = int(cfg["min_patch"])
        steps = (stop - start).total_seconds() / cfg["time_step_s"]
        s = plan_size(fx, fy, ox, oy, steps, cfg)
        ox, oy, U = s["ox"], s["oy"], s["U"]
        cap_r = min(((ox - 1) // mp) * ((oy - 1) // mp), ((fx - 1) // mp) * ((fy - 1) // mp))
        e.update(center_lat=round(clat, 6), center_lon=round(clon, 6), fire_cells=f"{fx}x{fy}", outer_cells=f"{ox}x{oy}",
                 fire_km=f"{(fx - 1) / 10:.1f}x{(fy - 1) / 10:.1f}", rank_cap=cap_r, updates=U, steps=int(steps),
                 nodes=s["nodes"], ranks=s["ranks"], est_sps=round(s["sps"], 2), est_wall_h=round(s["wall_h"], 1),
                 segments=s["segments"], est_core_h=round(s["core_h"]), acres=round(acres))
        if s["segments"] > cfg["max_segments"]:
            e["blocked"].append(f"needs about {s['wall_h']:.0f} h of run time even on {s['nodes']} nodes: more than {cfg['max_segments']} jobs of {cfg['wall_limit_h']} h")
        elif s["segments"] > 1:
            e["notes"].append(f"needs {s['segments']} jobs in a row (about {s['wall_h']:.0f} h of run time), resuming from restart files")
        frames = e["sim_h"] * 60 / cfg["history_minutes"] + e["weather_hours"]
        e["est_output_gb"] = round(frames * (fx - 1) * (fy - 1) * cfg["bytes_per_cell_frame"] / 1e9, 1)
        # --- fuel
        if r.get("fuel_layer"):
            v = str(r["fuel_layer"]).strip()
            m = re.match(r"^(ncar_)?lf(20\d\d)(_fbfm13)?$", v.lower())          # a layer's short name, as in static/LAYERS.txt
            if m:
                top = root_path(cfg["fuel_root"]) if not m.group(1) else os.path.join(os.path.dirname(root_path(cfg["fuel_root"]).rstrip("/")), "landfire_ncar")
                v = os.path.join(top, f"LF{m.group(2)}", "FBFM13" if m.group(3) else "FBFM40")
            e["fuel_layer"] = root_path(v); e["fuel"] = os.path.basename(os.path.dirname(e["fuel_layer"].rstrip("/")))
            e["notes"].append(f"fuel map set in the sheet: {e['fuel']}")
            if not re.search(r"/landfire(_ncar)?/LF20\d\d/(FBFM40|FBFM13)/?$", e["fuel_layer"]):
                e["blocked"].append(f"fuel map '{r['fuel_layer']}' is not a layer name such as lf2023 (see static/LAYERS.txt)")
        else:
            ideal = max([y for y in LANDFIRE_RELEASES if y < year], default=None)
            have = max([y for y in avail if y < year], default=None)
            if have is None:
                e["blocked"].append(f"no LANDFIRE release older than {year} is installed")
            else:
                e["fuel"] = f"LF{have}"; e["fuel_layer"] = os.path.join(root_path(cfg["fuel_root"]), f"LF{have}", "FBFM40")
                if ideal and have != ideal:
                    e["notes"].append(f"fuel map LF{have} used; LF{ideal} is the release just before this fire and is not installed")
        e["terrain_layer"] = root_path(cfg["terrain_layer"])
        # --- sheet's own quality columns
        out_m = sheet.to_float(r.get("outside_m"))
        if out_m is not None and out_m > cfg["max_ignition_outside_m"]:
            e["review"].append(f"ignition point is {out_m:.0f} m outside the mapped perimeter (lab rule: {cfg['max_ignition_outside_m']} m)")
        e["status"] = "blocked" if e["blocked"] else ("review" if e["review"] else "ready")
        plan.append(e)
    return plan


def coverage(e, n=21):
    """Share of the fire domain that the fuel and terrain layers have data for, by exact projection.
    Returns {} when the layers or numpy are not available here."""
    try:
        import numpy as np
        from .geo import WPSLayer
    except Exception:
        return {}
    fx, fy = [int(v) for v in e["fire_cells"].split("x")]
    hx, hy = (fx - 1) * 0.05, (fy - 1) * 0.05
    ys = np.linspace(-hy, hy, n)[:, None] + np.zeros((1, n)); xs = np.linspace(-hx, hx, n)[None, :] + np.zeros((n, 1))
    lat = e["center_lat"] + ys / 111.2
    lon = e["center_lon"] + xs / (111.2 * np.cos(np.radians(lat)))
    out, got = {}, {}
    for key in ("fuel_layer", "terrain_layer"):
        p = e.get(key)
        if p and os.path.exists(os.path.join(p, "index")):
            try:
                v = WPSLayer(p).sample(lat, lon)
                got[key] = v
                out[key] = float(np.isfinite(v).mean() * 100)
            except Exception as ex:
                out[key] = f"error: {ex}"
    if len(got) == 2:
        # terrain missing over land (the fuel map has a land code there) is the terrain map's edge;
        # terrain missing where the fuel map has nothing or open water (98) is sea or outside the country
        f, z = got["fuel_layer"], got["terrain_layer"]
        land = np.isfinite(f) & (f != 98)
        out["terrain_missing_on_land"] = float((land & ~np.isfinite(z)).mean() * 100)
    return out


COLUMNS = ["id", "status", "name", "year", "row", "ignition", "start", "end", "asked_h", "sim_h", "ignition_lat", "ignition_lon",
           "center_lat", "center_lon", "extent", "fire_cells", "fire_km", "outer_cells", "rank_cap", "nodes", "ranks", "est_sps",
           "est_wall_h", "segments", "est_core_h", "est_output_gb", "fuel", "hrrr", "weather_hours", "acres", "problems", "notes"]


def as_row(e):
    d = {k: e.get(k, "") for k in COLUMNS}
    for k in ("ignition", "start", "end"):
        if e.get(k):
            d[k] = f"{e[k]:%Y-%m-%d %H:%M}"
    d["problems"] = " | ".join(e.get("blocked", []) + e.get("review", []))
    d["notes"] = " | ".join(e.get("notes", []))
    return d
