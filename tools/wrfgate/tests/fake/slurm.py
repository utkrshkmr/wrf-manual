#!/usr/bin/env python3
"""A tiny stand-in for Slurm for the tests: sbatch queues a script, 'drain' runs queued jobs one at a time in order,
honouring afterany dependencies. squeue, sacct and scancel answer from the same spool ($FAKE_SLURM)."""
import json, os, re, subprocess, sys
SP = os.environ["FAKE_SLURM"]
DB = os.path.join(SP, "jobs.json")


def load():
    return json.load(open(DB)) if os.path.exists(DB) else []


def save(j):
    os.makedirs(SP, exist_ok=True)
    json.dump(j, open(DB + ".tmp", "w"), indent=1); os.replace(DB + ".tmp", DB)


def opt(args, name):
    for a in args:
        if a.startswith(name + "="):
            return a.split("=", 1)[1]
    if name in args:
        return args[args.index(name) + 1]
    return None


def main():
    cmd, args = os.path.basename(sys.argv[0]), sys.argv[1:]
    jobs = load()
    if cmd == "sbatch":
        if os.environ.get("FAKE_SBATCH_FAIL"):
            print("sbatch: error: QOSMaxSubmitJobPerUserLimit", file=sys.stderr); sys.exit(1)
        script = [a for a in args if not a.startswith("-")][-1]
        txt = open(script).read()
        h = dict(re.findall(r"^#SBATCH (-\w|--[\w-]+)[ =](\S+)", txt, re.M))
        ntype = h.get("--constraint", "").strip('"')
        if "--test-only" in args:                # FAKE predicted waits in hours per node type: $FAKE_SLURM/predict.json
            import datetime
            pr = os.path.join(SP, "predict.json")
            pr = json.load(open(pr)) if os.path.exists(pr) else {}
            if ntype not in pr:
                print("allocation failure: Requested node configuration is not available", file=sys.stderr); sys.exit(1)
            at = datetime.datetime.now() + datetime.timedelta(hours=pr[ntype])
            print(f"sbatch: Job 999 to start at {at:%Y-%m-%dT%H:%M:%S} using 64 processors on nodes cpn-x in partition general-compute", file=sys.stderr)
            sys.exit(0)
        dep = opt(args, "--dependency")
        jid = str(1000 + len(jobs))
        jobs.append(dict(id=jid, script=script, dep=dep.split(":")[1:] if dep else None, type=ntype, begin=opt(args, "--begin"), state="PENDING", name=h.get("-J", ""),
                         n=int(h.get("-n", 1)), N=int(h.get("-N", 1)), out=h.get("-o", "/dev/null").replace("%j", jid), time=h.get("-t", "")))
        save(jobs); print(jid)
    elif cmd == "squeue":
        ids = (opt(args, "-j") or "").split(",")
        for j in jobs:
            if j["id"] in ids and j["state"] in ("PENDING", "RUNNING"):
                print(f"{j['id']}|{j['state']}|0:00|{j['n']}")
    elif cmd == "sacct":
        ids = (opt(args, "-j") or "").split(",")
        for j in jobs:
            if j["id"] in ids and j["state"] not in ("PENDING", "RUNNING"):
                print(f"{j['id']}|{j['state']}|{j.get('elapsed', 600)}|{j['N'] * int(os.environ.get('FAKE_CORES', 4))}")
    elif cmd == "scancel":
        for j in jobs:
            if j["id"] in args and j["state"] == "PENDING":
                j["state"] = "CANCELLED"
        save(jobs)
    elif cmd == "drain":
        limit = int(args[0]) if args else 10 ** 6
        ran = 0
        while ran < limit:
            jobs = load()
            done = {j["id"]: j["state"] for j in jobs if j["state"] not in ("PENDING", "RUNNING")}
            # node types in $FAKE_SLURM/stuck never start; a job with --begin starts only when nothing else can
            sf = os.path.join(SP, "stuck")
            stuck = open(sf).read().split() if os.path.exists(sf) else []
            can = [j for j in jobs if j["state"] == "PENDING" and (j["dep"] is None or all(x in done for x in j["dep"])) and j["type"] not in stuck]
            nxt = next(iter(sorted(can, key=lambda j: j["begin"] is not None)), None)
            if not nxt:
                break
            nxt["state"] = "RUNNING"; save(jobs)
            env = dict(os.environ, SLURM_JOB_ID=nxt["id"], SLURMTMPDIR=os.path.join(SP, "tmp", nxt["id"]))
            os.makedirs(env["SLURMTMPDIR"], exist_ok=True)
            for f in os.listdir(os.path.join(SP, "env")) if os.path.isdir(os.path.join(SP, "env")) else []:
                if nxt["name"].endswith(f) and not nxt["name"].startswith("wn_"):
                    for line in open(os.path.join(SP, "env", f)):
                        if "=" in line:
                            k, v = line.strip().split("=", 1); env[k] = v
            os.makedirs(os.path.dirname(nxt["out"]), exist_ok=True)
            with open(nxt["out"], "w") as o:
                rc = subprocess.run(["bash", nxt["script"]], env=env, stdout=o, stderr=subprocess.STDOUT).returncode
            jobs = load()
            me = next(j for j in jobs if j["id"] == nxt["id"])
            me["state"] = "COMPLETED" if rc == 0 else "FAILED"
            hh = [int(x) for x in me["time"].split(":")] if me["time"] else [0, 10, 0]
            me["elapsed"] = int(os.environ.get("FAKE_ELAPSED", 600))
            save(jobs); ran += 1
        print(f"ran {ran} jobs; {sum(j['state'] == 'PENDING' for j in load())} still queued")
    elif cmd == "srun":
        a = args
        while a and a[0].startswith("-"):
            a = a[2:] if a[0] in ("-n", "-N") else a[1:]
        os.execvp(a[0], a)
    elif cmd == "module":
        pass


main()
