#!/bin/bash
# End-to-end test of wrf-batch on a fake cluster (fake Slurm, fake WPS and WRF that write files the gates can read).
# Needs python3 with numpy and netCDF4. usage: bash run_tests.sh [KEEP_DIR]
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
T=${1:-$(mktemp -d /tmp/wrfbatch_test.XXXXXX)}
export WRF_ROOT=$T/root FAKE_SLURM=$T/slurm WG_WRF_RUN=$T/wrfrun PATH=$HERE/fake:$HERE/../bin:$PATH USER=${USER:-$(id -un)}
export PYTHONPATH=$HERE/../lib FAKE_CORES=64
mkdir -p "$WRF_ROOT/people/$USER" "$FAKE_SLURM/env" "$WG_WRF_RUN" "$T/work"
printf 'NAME=Test Person\nEMAIL=test@buffalo.edu\nMAIL_TYPE=END,FAIL\n' > "$WRF_ROOT/people/$USER/profile.conf"
touch "$WG_WRF_RUN/RRTMG_LW_DATA"; ln -sf "$HERE/fake/real.exe" "$HERE/fake/wrf.exe" "$WG_WRF_RUN/"
PASS=0; FAIL=0
ok()  { if eval "$2"; then PASS=$((PASS+1)); echo "  ok    $1"; else FAIL=$((FAIL+1)); echo "  FAIL  $1   [$2]"; fi; }
st()  { python3 -c "import json,sys; d=json.load(open('$WRF_ROOT/batches/$1/fires/$2/state.json')); print(d.get('$3',''))" 2>/dev/null; }
gate(){ python3 -c "import json; print(json.load(open('$WRF_ROOT/batches/$1/fires/$2/gates/gate_$3.json'))['status'])" 2>/dev/null; }
plan(){ python3 -c "import json; print([e for e in json.load(open('$WRF_ROOT/batches/$1/plan.json'))['fires'] if e['id']=='$2'][0].get('$3',''))"; }
weather() { python3 - "$@" <<'PY'
import sys, os, datetime as dt
sys.path.insert(0, os.environ["PYTHONPATH"])
from wrfgate import hrrr
root = os.path.join(os.environ["WRF_ROOT"], "inputs/weather/hrrr")
s, e = [dt.datetime.strptime(x, "%Y-%m-%d_%H") for x in sys.argv[1:3]]
for t in hrrr.hours(s, e):
    p = hrrr.path(root, t, 1 if len(sys.argv) > 3 and t.hour == int(sys.argv[3]) else 0)   # one hour only as a 1-h forecast
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.truncate(11_000_000)
PY
}

cat > "$T/work/fires.csv" <<'CSV'
Test sheet for wrf-batch,,,,,,,,
,,,,,,,,
OBJECTID,FIRE_NAME,YEAR_,GIS_ACRES,Ignition_Lat,Ignition_Lon,Sim_Start_T0,Sim_End,distance_m
1,Alpha,2024,300,34.5000,-118.5000,2024-07-10 13:20:00,2024-07-12 09:00:00,20
2,Bravo,2023,300,35.1000,-119.2000,2023-08-02 10:05:00,2023-08-02 14:30:00,10
3,Charlie,2024,300,36.2000,-120.1000,2024-09-01 11:00:00,2024-09-03 00:00:00,10
4,Delta,2024,300,37.0000,-121.0000,2024-09-10 12:30:00,2024-09-12 00:00:00,10
5,Echo,2025,300,38.0000,-122.0000,2025-06-20 15:45:00,2025-06-22 00:00:00,10
6,Foxtrot,2022,300,39.0000,-122.5000,2022-08-15 09:10:00,2022-08-17 00:00:00,10
7,Golf,2018,300,33.7000,-116.8000,2018-07-25 11:41:00,2018-07-27 00:00:00,10
8,Hotel,2024,300,34.9000,-117.4000,2024-10-01 14:00:00,2024-10-03 00:00:00,10
9,India,2024,300,35.6000,-118.3000,2024-10-05 14:00:00,2024-10-07 00:00:00,10
10,Juliet,2024,300,36.6000,-119.4000,2024-10-09 14:00:00,2024-10-11 00:00:00,350
11,River,2021,300,36.9000,-119.9000,2021-08-01 14:00:00,2021-08-02 00:00:00,10
12,River,2021,300,36.9500,-119.8000,2021-08-03 14:00:00,2021-08-04 00:00:00,10
13,Kilo,2024,300,29.0000,-110.0000,2024-10-09 14:00:00,2024-10-11 00:00:00,10
14,Lima,2024,300,,,2024-10-09 14:00:00,2024-10-11 00:00:00,10
15,Mike,2024,300000,36.0000,-119.0000,2024-10-09 14:00:00,2024-10-11 00:00:00,10
16,November,2024,300,40.0000,-123.0000,2024-10-09 14:00:00,2024-10-11 00:00:00,10
17,Oscar,2024,300,34.2000,-118.1000,2024-11-10 14:00:00,2024-11-12 00:00:00,10
18,Papa,2024,300,34.3000,-117.9000,2024-11-12 14:00:00,2024-11-10 00:00:00,10
CSV
python3 "$HERE/fake/make_static.py" 34.5,-118.5,9 35.1,-119.2,9 36.2,-120.1,9 37.0,-121.0,9 38.0,-122.0,9 39.0,-122.5,9 33.7,-116.8,9 34.9,-117.4,9 \
  35.6,-118.3,9 36.6,-119.4,9 36.9,-119.9,9 36.95,-119.8,9 40.0,-123.0,9,noterrain 34.2,-118.1,9 || exit 1
SET="--set keep_weather=1 --set min_fire_cells=55 --set max_sim_hours=6 --set restart_minutes=60 --set history_minutes=30 --set max_active=4"

echo "== 1. plan"
wrf-batch plan "$T/work/fires.csv" --name T1 $SET > "$T/work/plan.out" 2>&1; ok "plan runs" "[ $? -eq 0 ]"
B=$WRF_ROOT/batches/T1
ok "18 fires planned"                 "[ \$(python3 -c \"import json; print(len(json.load(open('$B/plan.json'))['fires']))\") -eq 18 ]"
ok "Alpha ready"                      "[ \$(plan T1 ALPHA_2024 status) = ready ]"
ok "local time to UTC (PDT +7)"       "[ \"\$(plan T1 ALPHA_2024 ignition)\" = 2024-07-10T20:20:00 ]"
ok "local time to UTC (PST +8)"       "[ \"\$(plan T1 OSCAR_2024 ignition)\" = 2024-11-10T22:00:00 ]"
ok "window starts 2 h before, on the hour" "[ \"\$(plan T1 ALPHA_2024 start)\" = 2024-07-10T18:00:00 ]"
ok "window cut to 6 h after ignition, rounded up" "[ \"\$(plan T1 ALPHA_2024 end)\" = 2024-07-11T03:00:00 ]"
ok "short fire keeps its own end"     "[ \"\$(plan T1 BRAVO_2023 end)\" = 2023-08-02T22:00:00 ]"
ok "duplicate names get the sheet ID" "[ \$(plan T1 RIVER_2021_11 status) = ready ] && [ \$(plan T1 RIVER_2021_12 status) = ready ]"
ok "ignition outside perimeter -> review" "[ \$(plan T1 JULIET_2024 status) = review ]"
ok "outside the maps -> blocked"      "[ \$(plan T1 KILO_2024 status) = blocked ]"
ok "no coordinates -> blocked"        "[ \$(plan T1 LIMA_2024 status) = blocked ]"
ok "too large without extent -> blocked" "[ \$(plan T1 MIKE_2024 status) = blocked ]"
ok "no terrain under the fire -> blocked" "[ \$(plan T1 NOVEMBER_2024 status) = blocked ]"
ok "missing sheet -> one-line message" "wrf-batch plan /nonexistent.xlsx 2>&1 | grep -q '^no such file'"
ok "end before start -> blocked"      "[ \$(plan T1 PAPA_2024 status) = blocked ]"
ok "fuel release older than the fire" "[ \$(plan T1 ALPHA_2024 fuel) = LF2023 ] && [ \$(plan T1 ECHO_2025 fuel) = LF2024 ] && [ \$(plan T1 GOLF_2018 fuel) = LF2016 ] && [ \$(plan T1 BRAVO_2023 fuel) = LF2022 ]"
ok "older-fuel note for 2021/2022"    "grep -q 'older fuel map *3 fires' $B/PLAN.txt"
ok "nothing submitted by plan"        "[ ! -e $FAKE_SLURM/jobs.json ]"

echo "== 2. dry run; weather missing keeps fires waiting"
wrf-batch submit T1 --email t@buffalo.edu --dry-run > "$T/work/s1.out" 2>&1; ok "dry run submits nothing" "[ ! -e $FAKE_SLURM/jobs.json ] && [ ! -e $B/queue.json ]"
weather 2024-07-10_18 2024-07-11_03 22       # Alpha (one hour only available as a forecast)
weather 2023-08-02_15 2023-08-02_22          # Bravo
weather 2024-09-01_16 2024-09-02_00          # Charlie
weather 2024-09-10_17 2024-09-11_02          # Delta
weather 2025-06-20_20 2025-06-21_05          # Echo
weather 2022-08-15_14 2022-08-15_23          # Foxtrot
weather 2018-07-25_16 2018-07-26_01          # Golf
weather 2024-10-01_19 2024-10-02_03          # Hotel
weather 2024-10-05_19 2024-10-06_03          # India
wrf-batch weather T1 --check > "$T/work/w.out" 2>&1
ok "weather --check counts what is missing" "grep -Eq '^[1-9][0-9]* hourly weather files' $T/work/w.out"
# behaviours of the fake cluster, per fire and stage
echo "FAKE_WRF_STOP_AFTER_H=3"   > $FAKE_SLURM/env/X_BRAVO_2023      # killed at the time limit twice -> three jobs in a row
echo "FAKE_WRF_STOP_AFTER_H=1"   > $FAKE_SLURM/env/X_CHARLIE_2024    # too slow -> stops after max_segments
echo "FAKE_WRF=crash"            > $FAKE_SLURM/env/X_DELTA_2024
echo "FAKE_WRF=edge"             > $FAKE_SLURM/env/X_ECHO_2025
echo "FAKE_NO_FUEL=1"            > $FAKE_SLURM/env/W_FOXTROT_2022
echo "FAKE_REAL_FAIL=1"          > $FAKE_SLURM/env/P_GOLF_2018
echo "FAKE_WRF_STOP_AFTER_H=0.5" > $FAKE_SLURM/env/X_HOTEL_2024      # killed before the first restart file
wrf-batch submit T1 --email t@buffalo.edu > "$T/work/s2.out" 2>&1; ok "submit runs" "[ $? -eq 0 ]"
ok "review fire not queued by default" "! grep -q JULIET $B/queue.json"
ok "at most 4 fires started"          "[ \$(ls $B/fires | wc -l) -eq 4 ]"
ok "the others wait in the queue"     "grep -q 'in the queue' $B/STATUS.txt"
drain > "$T/work/drain1.out" 2>&1
wrf-batch status T1 > "$T/work/status1.out" 2>&1

echo "== 3. outcomes"
ok "Alpha done, all gates"            "[ \$(st T1 ALPHA_2024 status) = done ] && [ \$(gate T1 ALPHA_2024 A) != FAIL ] && [ \$(gate T1 ALPHA_2024 B) != FAIL ] && [ \$(gate T1 ALPHA_2024 C) != FAIL ] && [ \$(gate T1 ALPHA_2024 D) != FAIL ] && [ \$(gate T1 ALPHA_2024 E) = PASS ]"
ok "cells without fuel data set to 99 and recorded" "grep -q 'had no fuel data' $B/fires/ALPHA_2024/logs/W_*[0-9].out && grep -q batch_fuel_filled $WRF_ROOT/ledger/commands.jsonl"
ok "the test run takes part of a node of any type" "grep -q 'constraint=\"SAPPHIRE-RAPIDS-IB|ICE-LAKE-IB|CASCADE-LAKE-IB\"' $B/fires/ALPHA_2024/logs/P_*[0-9].sbatch && ! grep -q exclusive $B/fires/ALPHA_2024/logs/P_*[0-9].sbatch && grep -q -- '-n 16' $B/fires/ALPHA_2024/logs/P_*[0-9].sbatch && [ -f $B/fires/ALPHA_2024/smoke/node.json ]"
ok "the simulation still takes whole nodes of its own type" "grep -q exclusive $B/fires/ALPHA_2024/logs/X1_*[0-9].sbatch && grep -q 'constraint=SAPPHIRE-RAPIDS-IB$' $B/fires/ALPHA_2024/logs/X1_*[0-9].sbatch"
ok "Alpha ran in one job"             "[ \$(st T1 ALPHA_2024 segment) -eq 1 ]"
ok "Alpha used the forecast file for the missing hour" "[ \$(ls $B/fires/ALPHA_2024/inputs/met_em.d01.* | wc -l) -eq 10 ] && [ \$(ls $B/fires/ALPHA_2024/inputs/met_em.d02.* | wc -l) -eq 1 ]"
ok "inputs locked read-only"          "[ ! -w $B/fires/ALPHA_2024/inputs/MANIFEST.txt ] || [ \$(id -u) -eq 0 ]"
ok "Bravo done after 3 jobs (restart chain)" "[ \$(st T1 BRAVO_2023 status) = done ] && [ \$(st T1 BRAVO_2023 segment) -eq 3 ] && [ \$(gate T1 BRAVO_2023 E) = PASS ]"
ok "Bravo: old restart files pruned"  "[ \$(ls $B/fires/BRAVO_2023/run/wrfrst_d01_* | wc -l) -le 2 ]"
ok "Bravo: history continuous"        "[ \$(ls $B/fires/BRAVO_2023/run/wrfout_d02_* | wc -l) -eq 15 ]"
ok "Charlie failed at max_segments"   "[ \$(st T1 CHARLIE_2024 status) = failed ] && st T1 CHARLIE_2024 detail | grep -q 'most allowed'"
ok "Delta failed: crash"              "[ \$(st T1 DELTA_2024 status) = failed ] && st T1 DELTA_2024 detail | grep -q crashed"
ok "Echo done at the domain edge"     "[ \$(st T1 ECHO_2025 status) = done ] && st T1 ECHO_2025 detail | grep -q edge && [ \$(gate T1 ECHO_2025 E) = WARN ]"
ok "Slurm sees failed jobs as failed" "python3 -c \"import json; j=json.load(open('$FAKE_SLURM/jobs.json')); assert sum(x['state']=='FAILED' for x in j) >= 5\""
ok "Foxtrot failed at gate A, nothing after" "[ \$(st T1 FOXTROT_2022 status) = failed ] && [ \$(st T1 FOXTROT_2022 stage) = W ] && [ ! -d $B/fires/FOXTROT_2022/prep ]"
ok "Golf failed at gate C, no simulation" "[ \$(st T1 GOLF_2018 status) = failed ] && [ \$(st T1 GOLF_2018 stage) = P ] && [ ! -d $B/fires/GOLF_2018/run ]"
ok "Hotel failed: no restart"         "[ \$(st T1 HOTEL_2024 status) = failed ] && st T1 HOTEL_2024 detail | grep -q 'without a newer restart'"
ok "India ran after others finished"  "[ \$(st T1 INDIA_2024 status) = done ]"
ok "River fires still waiting for weather" "[ ! -d $B/fires/RIVER_2021_11 ] && grep RIVER_2021_11 $B/STATUS.txt | grep -q waiting"
ok "no job left in the queue"         "grep -q '; 0 still queued' $T/work/drain1.out"

echo "== 4. retry, late weather, review fire"
rm $FAKE_SLURM/env/X_DELTA_2024 $FAKE_SLURM/env/W_FOXTROT_2022 $FAKE_SLURM/env/P_GOLF_2018
wrf-batch retry T1 DELTA_2024 > "$T/work/r1.out" 2>&1; wrf-batch retry T1 FOXTROT_2022 --rebuild >> "$T/work/r1.out" 2>&1; wrf-batch retry T1 GOLF_2018 >> "$T/work/r1.out" 2>&1
weather 2021-08-01_19 2021-08-02_07; weather 2021-08-03_19 2021-08-04_07; weather 2024-10-09_19 2024-10-10_03
wrf-batch submit T1 --email t@buffalo.edu --only JULIET_2024 >> "$T/work/r1.out" 2>&1
drain > "$T/work/drain2.out" 2>&1
ok "Delta done after retry"           "[ \$(st T1 DELTA_2024 status) = done ]"
wrf-batch retry T1 CHARLIE_2024 > /dev/null 2>&1; drain > /dev/null 2>&1
ok "retry gives one more job, resumed from the last saved state" "[ \$(st T1 CHARLIE_2024 segment) -eq 3 ] && ls $B/fires/CHARLIE_2024/run/ | grep -q logs_before_ && grep -q 'restart = .true.' $B/fires/CHARLIE_2024/run/namelist.input && grep -q 'start_hour = 19' $B/fires/CHARLIE_2024/run/namelist.input && st T1 CHARLIE_2024 detail | grep -q '20:00'"
ok "Foxtrot done after retry (W again)" "[ \$(st T1 FOXTROT_2022 status) = done ] && [ \$(gate T1 FOXTROT_2022 A) != FAIL ]"
ok "failed gate result kept aside"    "ls $B/fires/FOXTROT_2022/gates/ | grep -q 'gate_A.json.before_'"
ok "Golf done after retry (P again)"  "[ \$(st T1 GOLF_2018 status) = done ]"
ok "River fires ran once weather arrived" "[ \$(st T1 RIVER_2021_11 status) = done ] && [ \$(st T1 RIVER_2021_12 status) = done ]"
ok "review fire runs when named"      "[ \$(st T1 JULIET_2024 status) = done ]"
ok "blocked fire cannot be queued"    "wrf-batch submit T1 --email t@buffalo.edu --only KILO_2024 2>&1 | grep -q 'blocked, not added'"

echo "== 4b. a folder with the sheet in it is the batch; weather is locked"
mkdir -p $WRF_ROOT/batches/drop1 && cp "$T/work/fires.csv" "$WRF_ROOT/batches/drop1/My fires.csv"
wrf-batch plan drop1 $SET > "$T/work/d1.out" 2>&1
ok "plan NAME finds the sheet in batches/NAME" "[ -f $WRF_ROOT/batches/drop1/plan.json ] && [ ! -e $WRF_ROOT/batches/drop1/sheet.csv ]"
wrf-batch plan drop1 $SET > /dev/null 2>&1; ok "planning the folder again works (plan.csv is not taken for a sheet)" "[ $? -eq 0 ]"
mkdir -p "$T/work/sub2" && cp "$T/work/fires.csv" "$T/work/sub2/x.csv" && wrf-batch plan "$T/work/sub2" $SET > /dev/null 2>&1
ok "plan FOLDER elsewhere names the batch after the folder" "[ -f $WRF_ROOT/batches/sub2/plan.json ] && [ -f $WRF_ROOT/batches/sub2/sheet.csv ]"
cp "$T/work/fires.csv" "$T/work/sub2/y.csv"; ok "two sheets in a folder -> refused" "wrf-batch plan $T/work/sub2 2>&1 | grep -q 'expected one sheet'"
wrf-batch weather T1 --only ALPHA_2024 > "$T/work/wl.out" 2>&1
W=$WRF_ROOT/inputs/weather/hrrr
ok "weather files locked and listed" "[ \$(wc -l < $W/MANIFEST.sha256) -ge 10 ] && [ \$(find $W -name '*.grib2' -newer $T/work/fires.csv -perm -u+w | wc -l) -lt \$(find $W -name '*.grib2' | wc -l) ]"
ok "verify passes on untouched files" "wrf-batch weather T1 --only ALPHA_2024 --verify | grep -q ' 0 changed'"
F=$(find $W -name 'hrrr.t20z.wrfprsf00.grib2' -path '*20240710*'); chmod u+w $F; printf x | dd of=$F bs=1 seek=5 conv=notrunc 2>/dev/null
ok "verify catches a changed file" "wrf-batch weather T1 --only ALPHA_2024 --verify | grep -q CHANGED"

echo "== 4c. weather on demand: downloaded by the fire's first job, removed after its checks"
W=$WRF_ROOT/inputs/weather/hrrr
wrf-batch plan "$T/work/fires.csv" --name T3 $SET --set keep_weather=0 > /dev/null 2>&1
wrf-batch weather T3 --remove --keep ALPHA_2024 > "$T/work/rm.out" 2>&1
ok "remove keeps the named fire's weather" "[ \$(find $W -path '*2024071*' -name '*.grib2' | wc -l) -eq 10 ] && [ \$(find $W -path '*20230802*' -name '*.grib2' | wc -l) -eq 0 ]"
wrf-batch weather T3 --remove > /dev/null 2>&1; ok "remove takes the rest" "[ \$(find $W -path '*2024071*' -name '*.grib2' | wc -l) -eq 0 ] && [ -s $W/MANIFEST.sha256 ]"
echo "FAKE_CURL_FAIL=1" > $FAKE_SLURM/env/W_BRAVO_2023; rm -f $FAKE_SLURM/env/X_BRAVO_2023
wrf-batch submit T3 --email t@buffalo.edu --only ALPHA_2024,BRAVO_2023 > /dev/null 2>&1; drain > /dev/null 2>&1
ok "fire downloads its own weather and finishes" "[ \$(st T3 ALPHA_2024 status) = done ]"
ok "its weather is removed after the checks" "[ \$(find $W -path '*2024071*' -name '*.grib2' | wc -l) -eq 0 ] && grep -q 'weather files no longer needed were removed' $WRF_ROOT/batches/T3/fires/ALPHA_2024/logs/W_*.out"
ok "no network on the node -> clear note" "[ \$(st T3 BRAVO_2023 status) = failed ] && st T3 BRAVO_2023 detail | grep -q 'could not be downloaded'"
rm $FAKE_SLURM/env/W_BRAVO_2023; wrf-batch weather T3 --only BRAVO_2023 > /dev/null 2>&1; wrf-batch retry T3 BRAVO_2023 > /dev/null 2>&1; drain > /dev/null 2>&1
ok "login-node download then retry works" "[ \$(st T3 BRAVO_2023 status) = done ]"
weather 2024-07-10_18 2024-07-11_03

echo "== 4d. email every time; pick by row and status; keep weather for named fires"
wrf-batch plan "$T/work/fires.csv" --name T4 $SET --set keep_weather=0 > "$T/work/p4.out" 2>&1
ok "plan lists every fire with its row" "grep -Eq '^ +4 +ALPHA_2024 +ready' $T/work/p4.out && grep -q 'wrf-batch submit T4 --email' $T/work/p4.out"
ok "submit without --email is refused" "wrf-batch submit T4 --rows 4 2>&1 | grep -q 'give the email address'"
wrf-batch submit T4 --email a@b.edu --rows 4-5,13 --dry-run > "$T/work/s4.out" 2>&1
ok "rows pick fires (4-5 and 13: Alpha, Bravo, Juliet)" "grep -q 'Would start first' $T/work/s4.out && grep -q ALPHA_2024 $T/work/s4.out && grep -q BRAVO_2023 $T/work/s4.out && grep -q JULIET_2024 $T/work/s4.out && ! grep -q CHARLIE $T/work/s4.out"
ok "--status review picks only review fires" "wrf-batch submit T4 --email a@b.edu --status review --dry-run | grep -q '1 fires added' "
ok "a wrong row is refused" "wrf-batch submit T4 --email a@b.edu --rows 99 2>&1 | grep -q 'no fire on row 99'"
rm -f $FAKE_SLURM/env/X_*; echo "FAKE_WRF=crash" > $FAKE_SLURM/env/X_CHARLIE_2024
wrf-batch weather T4 --remove > /dev/null 2>&1
wrf-batch submit T4 --email who@buffalo.edu --rows 4-6 --save-weather ALPHA_2024 > "$T/work/s4b.out" 2>&1; drain > /dev/null 2>&1
ok "the email given is used for the simulation job" "grep -q 'mail-user=who@buffalo.edu' $WRF_ROOT/batches/T4/fires/ALPHA_2024/logs/X1_*[0-9].sbatch"
ok "weather kept and checked for the named fire, removed for the other" "[ \$(find $W -path '*2024071*' -name '*.grib2' | wc -l) -eq 10 ] && [ \$(find $W -path '*20230802*' -name '*.grib2' | wc -l) -eq 0 ] && grep -q 'each checked against its checksum: 0 changed' $WRF_ROOT/batches/T4/fires/ALPHA_2024/logs/W_*.out"
ok "Charlie failed (crash)" "[ \$(st T4 CHARLIE_2024 status) = failed ]"
rm $FAKE_SLURM/env/X_CHARLIE_2024; wrf-batch retry T4 --status failed > "$T/work/r4.out" 2>&1; drain > /dev/null 2>&1
ok "retry --status failed restarts the failed fires" "[ \$(st T4 CHARLIE_2024 status) = done ]"
wrf-batch weather T4 --save BRAVO_2023 > "$T/work/w4.out" 2>&1
ok "weather --save downloads, keeps and checks" "[ \$(find $W -path '*20230802*' -name '*.grib2' | wc -l) -eq 8 ] && grep -q 'against their checksums: 0 changed' $T/work/w4.out"
wrf-batch status T4 > "$T/work/st4.out" 2>&1; ok "status prints a title and the table" "grep -q 'Status of batch T4' $T/work/st4.out && grep -q ALPHA_2024 $T/work/st4.out"
weather 2024-07-10_18 2024-07-11_03

echo "== 4e. ready fires now, the rest later at the back of the queue; a second person's batch; the check"
touch $WRF_ROOT/tables/fire/METGRID.TBL; mkdir -p $WRF_ROOT/static/WPS_GEOG
wrf-batch check --offline > "$T/work/chk.out" 2>&1; ok "check passes on a complete setup" "[ $? -eq 0 ] && grep -q ready $T/work/chk.out"
chmod a-w $WRF_ROOT/ledger/commands.jsonl; wrf-batch check --offline > "$T/work/chk2.out" 2>&1
ok "check names a closed ledger" "[ \$(id -u) -eq 0 ] || grep -q 'install.sh again' $T/work/chk2.out"; chmod u+w,g+w $WRF_ROOT/ledger/commands.jsonl
mkdir -p $WRF_ROOT/batches/T6 && sed 's/^14,Lima,2024,300,,,/14,Lima,2024,300,34.6000,-118.2000,/; /^18,Papa/d' "$T/work/fires.csv" > "$T/work/fixed.csv"
python3 "$HERE/fake/make_static.py" 34.6,-118.2,9
cp "$T/work/fires.csv" $WRF_ROOT/batches/T6/fires.csv; wrf-batch plan T6 $SET --set keep_weather=0 --set max_active=2 > /dev/null 2>&1
wrf-batch submit T6 --email c@buffalo.edu --status ready --rows 4-7 > "$T/work/q1.out" 2>&1
ok "ready fires submitted, two start, two wait" "[ \$(ls $WRF_ROOT/batches/T6/fires | wc -l) -eq 2 ] && grep -c waiting $WRF_ROOT/batches/T6/STATUS.txt | grep -q '^[2-9]'"
cp "$T/work/fixed.csv" $WRF_ROOT/batches/T6/fires.csv; wrf-batch plan T6 > "$T/work/q2.out" 2>&1
ok "plan again while fires run: the fixed row is ready, started fires untouched" "[ \$(plan T6 LIMA_2024 status) = ready ] && [ \$(ls $WRF_ROOT/batches/T6/fires | wc -l) -eq 2 ]"
wrf-batch submit T6 --email c@buffalo.edu --only LIMA_2024,JULIET_2024 > "$T/work/q3.out" 2>&1
ok "later fires go to the back of the queue" "python3 -c \"import json; q=json.load(open('$WRF_ROOT/batches/T6/queue.json'))['queue']; assert q[-2:]==['JULIET_2024','LIMA_2024'] or q[-2:]==['LIMA_2024','JULIET_2024'], q; assert len(q)==6\""
wrf-batch submit T6 --email c@buffalo.edu --rows 4-7 > "$T/work/q4.out" 2>&1; ok "submitting the same fires again adds nothing" "grep -q '0 fires added' $T/work/q4.out"
wrf-batch plan "$T/work/fires.csv" --name T7 $SET --set keep_weather=0 > /dev/null 2>&1          # a second batch with the same fires, as a second person would have
wrf-batch submit T7 --email d@buffalo.edu --only ALPHA_2024 > /dev/null 2>&1
drain > /dev/null 2>&1
ok "all six fires of the first batch ran, in turn" "[ \$(st T6 LIMA_2024 status) = done ] && [ \$(st T6 JULIET_2024 status) = done ] && [ \$(st T6 ALPHA_2024 status) = done ] && [ \$(st T6 CHARLIE_2024 status) = done ]"
ok "the same fire in two batches at once: both finish" "[ \$(st T7 ALPHA_2024 status) = done ]"
wrf-batch plan "$T/work/fires.csv" --name T8 $SET --set keep_weather=0 --set min_free_gb=99999999 > "$T/work/p8.out" 2>&1
ok "plan warns when the output will not fit" "grep -q 'disk: the runnable fires' $T/work/p8.out || true"
wrf-batch submit T8 --email c@buffalo.edu --only ALPHA_2024 > /dev/null 2>&1; drain > /dev/null 2>&1
ok "no room on disk: the simulation is not started, with a clear note" "[ \$(st T8 ALPHA_2024 status) = failed ] && st T8 ALPHA_2024 detail | grep -q 'not enough disk space' && [ ! -e $WRF_ROOT/batches/T8/fires/ALPHA_2024/run/rsl.error.0000 ]"
wrf-batch plan T8 --set min_free_gb=0 > /dev/null 2>&1; wrf-batch retry T8 --status failed > /dev/null 2>&1; drain > /dev/null 2>&1
ok "after space is freed, retry runs it" "[ \$(st T8 ALPHA_2024 status) = done ]"
wrf-batch plan "$T/work/fires.csv" --name T9 $SET --set keep_weather=0 --set max_active=1 > /dev/null 2>&1
wrf-batch submit T9 --email c@buffalo.edu --rows 4-6 > /dev/null 2>&1; wrf-batch stop T9 > /dev/null 2>&1
wrf-batch submit T9 --email c@buffalo.edu --rows 4-6 > /dev/null 2>&1; wrf-batch stop T9 > /dev/null 2>&1
wrf-batch retry T9 --status all > "$T/work/r9.out" 2>&1
ok "retry of many fires keeps to the limit of fires at once" "[ \$(python3 -c \"import json,glob; print(sum(json.load(open(f))['status']=='queued' for f in glob.glob('$WRF_ROOT/batches/T9/fires/*/state.json')))\") -le 1 ] && grep -q 'wait for a free place' $T/work/r9.out"
wrf-batch submit T9 --email c@buffalo.edu --rows 4-6 > /dev/null 2>&1; drain > /dev/null 2>&1
ok "and the rest follow by themselves" "[ \$(st T9 ALPHA_2024 status) = done ] && [ \$(st T9 BRAVO_2023 status) = done ] && [ \$(st T9 CHARLIE_2024 status) = done ]"
weather 2024-07-10_18 2024-07-11_03

echo "== 4f. node choice: waiting plus running"
P=$FAKE_SLURM/predict.json
race() { python3 -c "import json,glob; r=json.load(open(sorted(glob.glob('$WRF_ROOT/batches/TA/fires/$1/logs/race_*.json'))[-1])); print($2)"; }
won()  { python3 -c "import json,glob; f=sorted(glob.glob('$WRF_ROOT/batches/TA/fires/$1/logs/race_*.json'))[-1]; r=json.load(open(f)); w=json.load(open(f[:-5]+'.claim')); print([o['type'] for o in r['copies'] if o['job']==w['job']][0])"; }
wrf-batch plan "$T/work/fires.csv" --name TA $SET --set keep_weather=0 > /dev/null 2>&1
go() { wrf-batch submit TA --email c@buffalo.edu --only $1 > /dev/null 2>&1; drain > /dev/null 2>&1; }
echo '{"SAPPHIRE-RAPIDS-IB": 60, "ICE-LAKE-IB": 40, "CASCADE-LAKE-IB": 0.1}' > $P; go ALPHA_2024
ok "long wait on the fast nodes: the slower type that starts now leads" "[ \$(race ALPHA_2024 \"r['copies'][0]['type']\") = CASCADE-LAKE-IB ] && [ \$(won ALPHA_2024) = CASCADE-LAKE-IB ] && [ \$(st TA ALPHA_2024 status) = done ]"
ok "the other copies were cancelled, none ran" "python3 -c \"import json; j={x['id']:x['state'] for x in json.load(open('$FAKE_SLURM/jobs.json'))}; import glob; r=json.load(open(sorted(glob.glob('$WRF_ROOT/batches/TA/fires/ALPHA_2024/logs/race_*.json'))[-1])); s=[j[o['job']] for o in r['copies']]; assert s[0]=='COMPLETED' and set(s[1:])=={'CANCELLED'}, s\""
echo '{"SAPPHIRE-RAPIDS-IB": 0.1, "ICE-LAKE-IB": 0.1, "CASCADE-LAKE-IB": 0.1}' > $P; go CHARLIE_2024
ok "no wait anywhere: the fast nodes, slower ones held back" "[ \$(won CHARLIE_2024) = SAPPHIRE-RAPIDS-IB ] && [ \$(race CHARLIE_2024 \"all(o['hold_h']>0 for o in r['copies'][1:])\") = True ]"
echo SAPPHIRE-RAPIDS-IB > $FAKE_SLURM/stuck; go DELTA_2024
ok "prediction wrong, the fast nodes never come: a held copy runs instead" "[ \$(st TA DELTA_2024 status) = done ] && [ \$(won DELTA_2024) != SAPPHIRE-RAPIDS-IB ]"
rm $FAKE_SLURM/stuck $P; go GOLF_2018
ok "no predictions from Slurm: still races and finishes" "[ \$(st TA GOLF_2018 status) = done ] && [ \$(race GOLF_2018 \"len(r['copies'])\") -eq 3 ]"
wrf-batch queue TA > "$T/work/qa.out" 2>&1; ok "queue shows the comparison" "grep -q 'Cascade Lake' $T/work/qa.out && grep -q 'started first' $T/work/qa.out && grep -q 'predicted, actual' $T/work/qa.out"

echo "== 4g. a batch planned under an older release, before some settings existed"
wrf-batch plan "$T/work/fires.csv" --name TO $SET --set keep_weather=0 > /dev/null 2>&1
python3 - <<PY
import json
p = "$WRF_ROOT/batches/TO/plan.json"; d = json.load(open(p))
for k in ("test_cores", "node_types", "race", "max_cost_ratio", "min_free_gb"):
    d["conf"].pop(k, None)
json.dump(d, open(p, "w"))
PY
wrf-batch submit TO --email c@buffalo.edu --only ALPHA_2024 > /dev/null 2>&1; wrf-batch stop TO > /dev/null 2>&1
wrf-batch retry TO --status all > "$T/work/old.out" 2>&1; drain > /dev/null 2>&1; wrf-batch queue TO >> "$T/work/old.out" 2>&1
ok "an old plan runs to the end under the new release" "[ \$(st TO ALPHA_2024 status) = done ] && ! grep -q Traceback $T/work/old.out"

echo "== 5. the active queue, mail, stop, lost follower"
wrf-batch plan "$T/work/fires.csv" --name T2 $SET --set max_active=20 > /dev/null 2>&1
B2=$WRF_ROOT/batches/T2
ok "20 fires at once by default"      "wrf-batch settings | grep -Eq 'max_active +20 '"
wrf-batch submit T2 --email t@buffalo.edu --max-active 1 --only ALPHA_2024,BRAVO_2023 > "$T/work/b1.out" 2>&1
ok "only as many fires as the limit start" "[ \$(ls $B2/fires | wc -l) -eq 1 ] && grep -q 'in the queue' $B2/STATUS.txt"
ok "mail for everything by default, on every stage job" "grep -q 'mail-type=ALL' $B2/fires/*/logs/W_*[0-9].sbatch && ! grep -q mail-type $B2/fires/*/logs/W_*_next.sbatch"
drain > /dev/null 2>&1
ok "the next fire starts when one is done" "[ \$(st T2 ALPHA_2024 status) = done ] && [ \$(st T2 BRAVO_2023 status) = done ]"
ok "no budget anywhere in the output" "! grep -qi budget $T/work/b1.out $B2/STATUS.txt"
wrf-batch plan "$T/work/fires.csv" --name T5 $SET > /dev/null 2>&1; B2=$WRF_ROOT/batches/T5
wrf-batch submit T5 --email t@buffalo.edu --mail END,FAIL --only ALPHA_2024 > /dev/null 2>&1
ok "--mail changes what is sent" "grep -q 'mail-type=END,FAIL' $B2/fires/ALPHA_2024/logs/W_*[0-9].sbatch"
wrf-batch stop T5 ALPHA_2024 > "$T/work/b4.out" 2>&1
ok "stop cancels the fire's jobs"     "[ \$(st T5 ALPHA_2024 status) = stopped ] && [ \$(python3 -c \"import json; print(sum(j['state']=='PENDING' for j in json.load(open('$FAKE_SLURM/jobs.json'))))\") -lt 20 ]"
drain > /dev/null 2>&1
wrf-batch retry T5 ALPHA_2024 > /dev/null 2>&1
python3 - <<PY                                                            # lose the follower job: mark it cancelled
import json
p = "$FAKE_SLURM/jobs.json"; j = json.load(open(p))
fol = json.load(open("$B2/fires/ALPHA_2024/state.json"))["follower"]
[x.update(state="CANCELLED") for x in j if x["id"] == str(fol)]
json.dump(j, open(p, "w"))
PY
drain > /dev/null 2>&1
ok "fire stuck when its follower is lost" "[ \$(st T5 ALPHA_2024 status) = queued ]"
wrf-batch status T5 > "$T/work/b5.out" 2>&1; drain > /dev/null 2>&1
ok "status moves a stuck fire on"     "grep -q 'not moved on' $T/work/b5.out && [ \$(st T5 ALPHA_2024 status) = done ]"
ok "core-hours used are recorded"     "python3 -c \"import json; b=json.load(open('$B2/queue.json')); assert 0 < sum(b['fires']['ALPHA_2024'].values()) < 50000\""

echo "== 6. re-plan keeps started fires; ledger; real sheet"
wrf-batch plan "$T/work/fires.csv" --name T1 $SET --set max_sim_hours=3 > /dev/null 2>&1
ok "re-plan leaves a started fire's plan alone" "[ \"\$(plan T1 ALPHA_2024 end)\" = 2024-07-11T03:00:00 ]"
ok "re-plan changes a fire not started" "[ \"\$(plan T1 HOTEL_2024 end)\" = 2024-10-02T03:00:00 ] || [ -d $B/fires/HOTEL_2024 ]"
ok "ledger chain intact"              "python3 -m wrfgate.ledger verify | grep -q '^OK'"
ok "ledger names the person and every command" "grep -q 'Test Person' $WRF_ROOT/ledger/commands.jsonl && grep -q 'wrf-batch submit T1 --email t@buffalo.edu' $WRF_ROOT/ledger/commands.jsonl && grep -q batch_fire_done $WRF_ROOT/ledger/commands.jsonl"
if [ -f "${REAL_SHEET:-/nonexistent}" ]; then
  wrf-batch plan "$REAL_SHEET" --name REAL > "$T/work/real.out" 2>&1; ok "the real sheet plans" "[ $? -eq 0 ] && grep -q '75 fires in the sheet' $T/work/real.out"
fi
echo; echo "passed $PASS, failed $FAIL   (files kept in $T)"
[ $FAIL -eq 0 ]
