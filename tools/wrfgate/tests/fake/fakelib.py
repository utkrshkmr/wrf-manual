"""Stand-ins for WPS and WRF used by the tests: they read the same namelists and write small files with the
fields the gates read. Not a model of the atmosphere; a model of the file formats and logs."""
import datetime as dt
import glob
import os
import re
import sys
import numpy as np
from netCDF4 import Dataset

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "lib"))
from wrfgate.common import get_namelist            # noqa: E402
from wrfgate.geo import WPSLayer                   # noqa: E402
from wrfgate.metem import fire_mesh_latlon         # noqa: E402

ROOT = os.environ["WRF_ROOT"]
FIELDS3 = ["TT", "UU", "VV", "GHT", "PRES", "RH"]
FIELDS2 = ["PSFC", "PMSL", "SKINTEMP", "LU_INDEX", "LANDMASK", "SOILHGT"]


def nml(path="namelist.wps"):
    return open(path).read()


def vals(t, name, cast=str):
    return [cast(v) for v in get_namelist(t, name)]


def when(s):
    return dt.datetime.strptime(s, "%Y-%m-%d_%H:%M:%S")


def grid(t, d):
    """lat, lon of domain d's mass points (2-D), from the namelist.wps text."""
    ew, es = vals(t, "e_we", int), vals(t, "e_sn", int)
    dx = float(vals(t, "dx")[0]); clat, clon = float(vals(t, "ref_lat")[0]), float(vals(t, "ref_lon")[0])
    nx1, ny1 = ew[0] - 1, es[0] - 1
    if d == 1:
        x = (np.arange(nx1) + 0.5 - nx1 / 2) * dx; y = (np.arange(ny1) + 0.5 - ny1 / 2) * dx
    else:
        r = vals(t, "parent_grid_ratio", int)[1]; i0, j0 = vals(t, "i_parent_start", int)[1], vals(t, "j_parent_start", int)[1]
        x = ((i0 - 1) + (np.arange(ew[1] - 1) + 0.5) / r - nx1 / 2) * dx; y = ((j0 - 1) + (np.arange(es[1] - 1) + 0.5) / r - ny1 / 2) * dx
    lat = clat + y[:, None] / 111200.0 + 0 * x[None, :]
    lon = clon + x[None, :] / (111200.0 * np.cos(np.radians(clat))) + 0 * y[:, None]
    return lat, lon


def layers(t):
    """Folders of the fuel and terrain layers that geog_data_res selects, read from the lab's GEOGRID.TBL."""
    res = vals(t, "geog_data_res")[1].split("+")
    tbl = open(os.path.join(ROOT, "tables", "fire", "GEOGRID.TBL")).read()
    out = {}
    for fld in ("NFUEL_CAT", "ZSF"):
        blk = re.search(rf"name\s*=\s*{fld}\b(.*?)^=+", tbl, re.S | re.M).group(1)
        paths = dict(re.findall(r"abs_path\s*=\s*([^:\s]+):(\S+)", blk))
        out[fld] = next(paths[k] for k in res if k in paths)
    return out


def write_met_em(t, d, time, outdir="."):
    lat, lon = grid(t, d)
    ny, nx = lat.shape
    ew, es = vals(t, "e_we", int), vals(t, "e_sn", int)
    sr = vals(t, "subgrid_ratio_x", int)[d - 1]
    p = os.path.join(outdir, f"met_em.d{d:02d}.{time:%Y-%m-%d_%H:%M:%S}.nc")
    with Dataset(p, "w") as nc:
        for k, v in {"DX": float(vals(t, "dx")[0]) / (1 if d == 1 else vals(t, "parent_grid_ratio", int)[1]), "DY": float(vals(t, "dy")[0]) / (1 if d == 1 else vals(t, "parent_grid_ratio", int)[1]),
                     "WEST-EAST_GRID_DIMENSION": ew[d - 1], "SOUTH-NORTH_GRID_DIMENSION": es[d - 1], "CEN_LAT": float(lat.mean()), "CEN_LON": float(lon.mean()),
                     "MAP_PROJ": 1, "TRUELAT1": float(vals(t, "truelat1")[0]), "TRUELAT2": float(vals(t, "truelat2")[0]), "STAND_LON": float(vals(t, "stand_lon")[0]),
                     "sr_x": max(sr, 1), "sr_y": max(sr, 1), "parent_grid_ratio": vals(t, "parent_grid_ratio", int)[d - 1],
                     "i_parent_start": vals(t, "i_parent_start", int)[d - 1], "j_parent_start": vals(t, "j_parent_start", int)[d - 1],
                     }.items():      # no NUM_METGRID_LEVELS attribute either: real files have it only as a dimension      # no FLAG_NFUEL_CAT / FLAG_ZSF: the lab's GEOGRID.TBL does not ask for them
            nc.setncattr(k, v)
        nc.createDimension("Time", 1); nc.createDimension("south_north", ny); nc.createDimension("west_east", nx)
        nc.createDimension("num_metgrid_levels", 41); nc.createDimension("z-dimension0021", 21)
        z = np.zeros((ny, nx), "f4")
        if sr > 1:
            fla, flo, shape = fire_mesh_latlon_arrays(lat, lon, sr)
            L = layers(t)
            fuel = np.nan_to_num(WPSLayer(L["NFUEL_CAT"]).sample(fla, flo), nan=0.0)
            zsf = np.nan_to_num(WPSLayer(L["ZSF"]).sample(fla, flo), nan=0.0)
            if os.environ.get("FAKE_NO_FUEL"):
                fuel[:] = 0
            fuel[0, :5] = 0                      # a few cells without data, as real geogrid output has
            nc.createDimension("south_north_subgrid", (ny + 1) * sr); nc.createDimension("west_east_subgrid", (nx + 1) * sr)
            for nm, a in (("NFUEL_CAT", fuel), ("ZSF", zsf)):
                v = nc.createVariable(nm, "f4", ("Time", "south_north_subgrid", "west_east_subgrid"))
                full = np.zeros(((ny + 1) * sr, (nx + 1) * sr), "f4"); full[: ny * sr, : nx * sr] = a
                v[0] = full
            z = zsf.reshape(ny, sr, nx, sr).mean(axis=(1, 3)).astype("f4")
        for nm in FIELDS3:
            nc.createVariable(nm, "f4", ("Time", "num_metgrid_levels", "south_north", "west_east"), zlib=True, complevel=1, chunksizes=(1, 1, ny, nx))[0, 0] = 280.0
        for nm in FIELDS2:
            nc.createVariable(nm, "f4", ("Time", "south_north", "west_east"))[0] = 1.0
        nc.createVariable("HGT_M", "f4", ("Time", "south_north", "west_east"))[0] = z
        nc.createVariable("XLAT_M", "f4", ("Time", "south_north", "west_east"))[0] = lat
        nc.createVariable("XLONG_M", "f4", ("Time", "south_north", "west_east"))[0] = lon
        nc.createVariable("LANDUSEF", "f4", ("Time", "z-dimension0021", "south_north", "west_east"))[0] = 0.0


def fire_mesh_latlon_arrays(la, lo, sr):
    """Same bilinear refinement as the gates use, but from arrays (the met_em file is not written yet)."""
    ny, nx = la.shape
    fy = (np.arange(ny * sr) + 0.5) / sr - 0.5; fx = (np.arange(nx * sr) + 0.5) / sr - 0.5
    la = la.astype("f4").astype(float); lo = lo.astype("f4").astype(float)          # as they will be read back

    def interp(a):
        y0 = np.clip(np.floor(fy).astype(int), 0, ny - 2); x0 = np.clip(np.floor(fx).astype(int), 0, nx - 2)
        wy = (fy - y0)[:, None]; wx = (fx - x0)[None, :]
        return (a[np.ix_(y0, x0)] * (1 - wy) * (1 - wx) + a[np.ix_(y0, x0 + 1)] * (1 - wy) * wx +
                a[np.ix_(y0 + 1, x0)] * wy * (1 - wx) + a[np.ix_(y0 + 1, x0 + 1)] * wy * wx)
    return interp(la), interp(lo), (ny * sr, nx * sr)


def char_times(nc, times):
    nc.createDimension("DateStrLen", 19)
    v = nc.createVariable("Times", "S1", ("Time", "DateStrLen"))
    for k, t in enumerate(times):
        v[k] = np.array(list(f"{t:%Y-%m-%d_%H:%M:%S}"), "S1")
