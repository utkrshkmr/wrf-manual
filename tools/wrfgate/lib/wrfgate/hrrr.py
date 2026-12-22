"""HRRR pressure-level files for a window: where they live, which are missing, and downloading them.
Each hour uses the analysis (f00) of that hour; when the archive lacks it, the 1- to 3-hour forecast valid at
that hour from an earlier cycle is used instead."""
import datetime as _dt
import os
import subprocess

URL = "https://noaa-hrrr-bdp-pds.s3.amazonaws.com/hrrr.{c:%Y%m%d}/conus/hrrr.t{c:%H}z.wrfprsf{f:02d}.grib2"
MAX_LEAD = 3


def path(root, valid, lead=0):
    c = valid - _dt.timedelta(hours=lead)
    return os.path.join(root, f"hrrr.{c:%Y%m%d}", "conus", f"hrrr.t{c:%H}z.wrfprsf{lead:02d}.grib2")


def hours(start, end, step_h=1):
    t = start
    while t <= end:
        yield t
        t += _dt.timedelta(hours=step_h)


def find(root, valid):
    """Local file for this valid hour: (path, lead) with the shortest lead available, or (None, None)."""
    for lead in range(MAX_LEAD + 1):
        p = path(root, valid, lead)
        if os.path.exists(p) and os.path.getsize(p) > 10_000_000:
            return p, lead
    return None, None


def missing(root, start, end):
    return [t for t in hours(start, end) if find(root, t)[0] is None]


def fetch(root, valid, log=print, run=subprocess.run):
    """Download the file for one valid hour, trying f00 then earlier cycles' forecasts. Returns (path, lead) or (None, None)."""
    for lead in range(MAX_LEAD + 1):
        c = valid - _dt.timedelta(hours=lead)
        dest = path(root, valid, lead)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.exists(dest) and os.path.getsize(dest) > 10_000_000:
            return dest, lead
        part = f"{dest}.part{os.getpid()}_{__import__('threading').get_ident()}"
        r = run(["curl", "-fsS", "--retry", "3", "--retry-delay", "5", "-o", part, URL.format(c=c, f=lead)], capture_output=True, text=True)
        if r.returncode == 0 and os.path.exists(part) and os.path.getsize(part) > 10_000_000:
            os.replace(part, dest)
            if lead:
                log(f"    {valid:%Y-%m-%d %H}:00 not in the archive as an analysis; using the {lead}-hour forecast from {c:%H}:00")
            return dest, lead
        if os.path.exists(part):
            os.remove(part)
        if r.returncode != 22:            # 22 = the archive answered "no such file"; anything else is the network: try again later
            log(f"    download failed ({(r.stderr or '').strip()[-120:] or 'curl exit ' + str(r.returncode)}); not trying a forecast in its place")
            return None, None
    return None, None
