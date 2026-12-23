"""Which kind of node should a simulation run on? The one where waiting plus running ends soonest.

For every node type and a few node counts: run time from the fire's own test run and the lab's cost model, start time
from Slurm (`sbatch --test-only`, which submits nothing). One copy per node type is then submitted; the first to start
cancels the others. A type that would lose even so is held back until the predicted winner is late."""
import datetime as _dt
import math
import os
import re
import subprocess
import tempfile

from . import plan as planner

COUNTS = (1, 2, 3, 4, 6, 8, 12, 16, 20, 24)


def types(cfg):
    """[(name, cores per node, microseconds per column update)], from the node_types setting."""
    out = []
    for part in str(cfg["node_types"]).split(","):
        p = part.strip().split(":")
        if len(p) == 3:
            out.append((p[0], int(p[1]), float(p[2])))
    if not out:
        raise RuntimeError("setting node_types is empty")
    return out


def short(name):
    return {"SAPPHIRE-RAPIDS-IB": "Sapphire Rapids", "ICE-LAKE-IB": "Ice Lake", "CASCADE-LAKE-IB": "Cascade Lake"}.get(name, name)


def speed_scale(U, cfg, sps_meas, ranks_meas, node):
    """Measured / modelled speed of the test run on the node type it ran on. A test on part of a node has the memory
    bandwidth more to itself than a full node does, so it may show the model to be too fast, never too slow."""
    if not sps_meas or not ranks_meas:
        return 1.0
    a = float((node or {}).get("cost_a") or cfg["cost_a_us"])
    s = sps_meas / planner.model_sps(U, ranks_meas, dict(cfg, cost_a_us=a))
    cores = next((c for n, c, _ in types(cfg) if n == (node or {}).get("type")), int(cfg["cores_per_node"]))
    return max(1.0, s) if ranks_meas < 0.9 * cores else s


def candidates(U, cap, steps, cfg, scale=1.0, ranks=None):
    """Every (type, node count) worth asking about. With `ranks` (a continuation) the rank count is kept."""
    out = []
    for name, cores, a in types(cfg):
        c = dict(cfg, cores_per_node=cores, cost_a_us=a)
        last = 0
        for n in ([math.ceil(ranks / cores)] if ranks else COUNTS):
            if n > int(cfg["max_nodes"]) and not ranks:
                break
            r = ranks or min(cap, n * cores)
            if r <= last:
                break
            last = r
            n = math.ceil(r / cores)
            sps = planner.model_sps(U, r, c) * scale
            run = sps * steps / 3600 + 0.2
            limit = min(float(cfg["wall_limit_h"]), max(2, math.ceil(run * cfg["wall_margin"] + 1)))
            seg = max(1, math.ceil(run / max(1.0, limit - 2)))
            if seg > int(cfg["max_segments"]):
                continue
            out.append(dict(type=name, nodes=n, ranks=r, sps=sps, run_h=run, limit_h=float(limit), segments=seg, core_h=n * cores * run))
    if out:                                        # no paying more than twice the cheapest for a little less time
        low = min(o["core_h"] for o in out)
        out = [o for o in out if o["core_h"] <= float(cfg["max_cost_ratio"]) * low]
    return out


def ask_start(header_text):
    """When Slurm would start this job if it were submitted now (datetime), or None if it does not say."""
    with tempfile.NamedTemporaryFile("w", suffix=".sbatch", delete=False) as f:
        f.write(header_text + "\ntrue\n")
    try:
        r = subprocess.run(["sbatch", "--test-only", f.name], capture_output=True, text=True, timeout=60)
        m = re.search(r"to start at (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)", (r.stderr or "") + (r.stdout or ""))
        return _dt.datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S") if m else None
    except (OSError, subprocess.TimeoutExpired):
        return None
    finally:
        os.unlink(f.name)


def decide(cands, cfg, ask, now=None):
    """Fill in wait and finish for each candidate and pick the copies to submit, best first. `ask(candidate)` gives a
    start time or None. Each copy gets hold_h: hours before it may start (0 = at once)."""
    now = now or _dt.datetime.now()
    for o in cands:
        t = ask(o)
        o["wait_h"] = None if t is None else max(0.0, (t - now).total_seconds() / 3600)
        # each further job in a chain waits again; a day is the longest wait assumed for those
        o["finish_h"] = None if t is None else o["wait_h"] + o["run_h"] + (o["segments"] - 1) * min(24.0, o["wait_h"])

    def pick(group):
        known = [o for o in group if o["finish_h"] is not None]
        if known:
            f = min(o["finish_h"] for o in known)
            return min((o for o in known if o["finish_h"] <= 1.1 * f), key=lambda o: o["core_h"])
        fits = [o for o in group if o["run_h"] <= cfg["wall_target_h"]] or group
        return min(fits, key=lambda o: o["core_h"])
    per = [pick([o for o in cands if o["type"] == n]) for n in dict.fromkeys(o["type"] for o in cands)]
    known = [o for o in per if o["finish_h"] is not None]
    if known:
        best = pick(known)
    else:                                          # Slurm gave no estimates: the usual type leads, the others race it
        best = next((o for o in per if o["type"] == cfg["constraint"]), per[0])
    best["hold_h"] = 0.0
    copies = [best]
    if int(cfg["race"]):
        for o in per:
            if o is best:
                continue
            o["hold_h"] = 0.0
            if best["finish_h"] is not None:
                f = o["finish_h"] if o["finish_h"] is not None else o["run_h"]
                if f > 1.1 * best["finish_h"]:     # it would lose: only let it in if the winner is late
                    o["hold_h"] = round(best["wait_h"] + max(2.0, 0.25 * best["wait_h"]), 1)
            copies.append(o)
    return copies
