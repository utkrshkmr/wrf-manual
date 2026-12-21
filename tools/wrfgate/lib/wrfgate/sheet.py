"""Read a fire sheet (.xlsx or .csv) into rows: one dict per fire, with the sheet's own column names mapped
to the names the planner uses. Standard library only, so it works on any login node."""
import csv
import datetime as _dt
import re
import zipfile
from xml.etree import ElementTree as ET

# planner name -> accepted column headers (case and punctuation ignored)
ALIASES = {
    "name": ["fire_name", "name", "fire", "incident_name"],
    "year": ["year_", "year"],
    "objectid": ["objectid", "id"],
    "irwinid": ["irwinid", "irwin_id"],
    "acres": ["gis_acres", "acres", "final_acres"],
    "lat": ["ignition_lat", "lat", "latitude"],
    "lon": ["ignition_lon", "lon", "longitude"],
    "ignition_local": ["sim_start_t0", "start_local", "ignition_local", "ignition_time_local"],
    "end_local": ["sim_end", "end_local"],
    "ignition_utc": ["ignition_utc", "sim_start_utc", "start_utc"],
    "end_utc": ["sim_end_utc", "end_utc"],
    "outside_m": ["distance_m", "ignition_outside_perimeter_m"],
    "min_lat": ["extent_minlat", "bbox_minlat", "min_lat"],
    "max_lat": ["extent_maxlat", "bbox_maxlat", "max_lat"],
    "min_lon": ["extent_minlon", "bbox_minlon", "min_lon"],
    "max_lon": ["extent_maxlon", "bbox_maxlon", "max_lon"],
    "fuel_layer": ["fuel_layer", "fuel"],
    "sim_hours": ["sim_hours", "max_sim_hours"],
    "skip": ["skip", "exclude"],
    "match": ["cf_match"],
}
REQUIRED = ["name", "lat", "lon"]


def _key(s):
    return re.sub(r"[^a-z0-9]+", "_", str(s).strip().lower()).strip("_")


def _xlsx_rows(path):
    """All rows of the first worksheet as lists of values (str, float, bool or None)."""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
          "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
                shared.append("".join(t.text or "" for t in si.iter("{%s}t" % ns["m"])))
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        first = wb.find("m:sheets", ns)[0]
        rid = first.get("{%s}id" % ns["r"])
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        target = next(r.get("Target") for r in rels if r.get("Id") == rid)
        target = target.lstrip("/") if target.startswith("/") else "xl/" + target
        sheet = ET.fromstring(z.read(target))
    rows = []
    for row in sheet.iter("{%s}row" % ns["m"]):
        vals = {}
        for c in row.findall("m:c", ns):
            ref = c.get("r", "A1")
            col = 0
            for ch in re.match(r"[A-Z]+", ref).group(0):
                col = col * 26 + ord(ch) - 64
            t, v = c.get("t"), c.find("m:v", ns)
            if t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter("{%s}t" % ns["m"]))
            elif v is None or v.text is None:
                val = None
            elif t == "s":
                val = shared[int(v.text)]
            elif t == "b":
                val = v.text == "1"
            elif t in ("str", "e"):
                val = v.text
            else:
                val = float(v.text)
            vals[col] = val
        rows.append([vals.get(i) for i in range(1, max(vals, default=0) + 1)])
    return rows


def _csv_rows(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [[(c if c != "" else None) for c in r] for r in csv.reader(f)]


def read(path):
    """Return (rows, columns_found, columns_unknown). Each row: planner names -> values, plus '_row' (sheet row number)
    and '_raw' (all original columns)."""
    raw = _xlsx_rows(path) if str(path).lower().endswith((".xlsx", ".xlsm")) else _csv_rows(path)
    lookup = {a: k for k, al in ALIASES.items() for a in al}
    head_i = None
    for i, r in enumerate(raw[:30]):
        keys = [_key(c) for c in r if c is not None]
        if sum(k in lookup for k in keys) >= 3 and any(lookup.get(k) == "name" for k in keys):
            head_i = i
            break
    if head_i is None:
        raise SystemExit("could not find the header row: need at least a fire name, a latitude and a longitude column "
                         f"(accepted names: {', '.join(ALIASES['name'] + ALIASES['lat'] + ALIASES['lon'])})")
    head = raw[head_i]
    by_key = {}
    for j, h in enumerate(head):
        if h is not None:
            by_key.setdefault(_key(h), j)
    cols, found = {}, {}
    for k, al in ALIASES.items():                 # the first alias in the list that the sheet has wins
        for a in al:
            if a in by_key:
                cols[by_key[a]] = k; found[k] = str(head[by_key[a]])
                break
    unknown = [str(h) for j, h in enumerate(head) if h is not None and j not in cols]
    missing = [k for k in REQUIRED if k not in found]
    if missing:
        raise SystemExit(f"the sheet has no column for: {', '.join(missing)}")
    rows = []
    for i, r in enumerate(raw[head_i + 1:], head_i + 2):
        if not any(v not in (None, "") for v in r):
            continue
        d = {k: (r[j] if j < len(r) else None) for j, k in cols.items()}
        if d.get("name") in (None, ""):
            continue
        d["_row"] = i
        d["_raw"] = {str(h): (r[j] if j < len(r) else None) for j, h in enumerate(head) if h is not None}
        rows.append(d)
    return rows, found, unknown


def to_time(v):
    """A sheet time (text 'YYYY-MM-DD HH:MM[:SS]', ISO with T/Z, or an Excel serial number) -> naive datetime, or None."""
    if v in (None, ""):
        return None
    if isinstance(v, (int, float)):
        return _dt.datetime(1899, 12, 30) + _dt.timedelta(days=float(v))
    s = str(v).strip().replace("T", " ").rstrip("Z").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%m/%d/%Y %H:%M", "%m/%d/%Y %H:%M:%S"):
        try:
            return _dt.datetime.strptime(s, fmt)
        except ValueError:
            pass
    raise ValueError(f"cannot read the time '{v}'")


def to_float(v):
    if v in (None, ""):
        return None
    return float(v)
