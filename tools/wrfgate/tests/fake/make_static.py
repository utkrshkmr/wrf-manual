#!/usr/bin/env python3
"""Write small fake fuel and terrain layers (real WPS layer format: an index file and binary tiles) under
$WRF_ROOT/static, covering the given points. usage: make_static.py LAT,LON,HALF_KM[,nofuel|noterrain] ..."""
import os, sys
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "lib"))
from wrfgate.geo import WPSLayer

ROOT = os.environ["WRF_ROOT"]
CODES = np.array([102, 122, 142, 165, 183], "u1")
FUEL_INDEX = """type = categorical
category_min = 0
category_max = 204
projection = albers_nad83
dx = 30.0
dy = 30.0
known_x = 1.0
known_y = 9000.0
known_lat = 31.0
known_lon = -125.0
truelat1 = 29.5
truelat2 = 45.5
stdlon = -96.0
wordsize = 1
tile_x = 600
tile_y = 600
tile_z = 1
tile_bdr = 0
missing_value = 0
units = "fuel category"
description = "test fuel layer"
"""
DEM_INDEX = """type = continuous
projection = regular_ll
dx = 0.000277777777778
dy = 0.000277777777778
known_x = 1.0
known_y = 1.0
known_lat = 31.0
known_lon = -125.0
wordsize = 2
signed = yes
tile_x = 1200
tile_y = 1200
tile_z = 1
tile_bdr = 0
units = "m"
description = "test elevation layer"
"""


def tiles(folder, index, pts, fn, dtype):
    os.makedirs(folder, exist_ok=True)
    open(os.path.join(folder, "index"), "w").write(index)
    L = WPSLayer(folder)
    n = 0
    for lat, lon, half in pts:
        la = np.array([lat - half / 111.0, lat + half / 111.0] * 2); lo = np.repeat([lon - half / 90.0, lon + half / 90.0], 2)
        c, r = L.pixel(la, lo)
        for i0 in range((c.min() - 1) // L.tx * L.tx + 1, c.max() + 1, L.tx):
            for j0 in range((r.min() - 1) // L.ty * L.ty + 1, r.max() + 1, L.ty):
                p = os.path.join(folder, f"{i0:05d}-{i0 + L.tx - 1:05d}.{j0:05d}-{j0 + L.ty - 1:05d}")
                if not os.path.exists(p):
                    R, C = np.mgrid[j0:j0 + L.ty, i0:i0 + L.tx]
                    fn(R, C).astype(dtype).tofile(p); n += 1
    return n


def main():
    fuel, dem = [], []
    for a in sys.argv[1:]:
        p = a.split(",")
        pt = (float(p[0]), float(p[1]), float(p[2]))
        if "nofuel" not in p:
            fuel.append(pt)
        if "noterrain" not in p:
            dem.append(pt)
    for rel in ("LF2016", "LF2022", "LF2023", "LF2024"):
        tiles(os.path.join(ROOT, "static", "landfire", rel, "FBFM40"), FUEL_INDEX, fuel, lambda R, C: CODES[(C // 20 + R // 20) % 5], "u1")
    tiles(os.path.join(ROOT, "static", "elevation", "CA_1s"), DEM_INDEX, dem, lambda R, C: 300 + 0.05 * C + 0.03 * R, ">i2")
    t = os.path.join(ROOT, "tables", "fire")
    os.makedirs(t, exist_ok=True)
    sep = "===============================\n"
    lf = "".join(f"    abs_path=lf{y}:{ROOT}/static/landfire/LF{y}/FBFM40/\n" for y in (2016, 2022, 2023, 2024))
    open(os.path.join(t, "GEOGRID.TBL"), "w").write(
        sep + "name = NFUEL_CAT\n    priority = 1\n    dest_type = categorical\n    subgrid = yes\n" + lf + sep +
        f"name = ZSF\n    priority = 1\n    dest_type = continuous\n    subgrid = yes\n    abs_path=ca_1s:{ROOT}/static/elevation/CA_1s/\n" + sep)
    open(os.path.join(t, "Vtable.HRRR.prs"), "w").write("fake Vtable\n")


main()
