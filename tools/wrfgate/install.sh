#!/bin/bash
# Install this copy of wrfgate as a read-only release and point 'current' at it.
#   bash install.sh [VERSION]      VERSION defaults to YYYY.MM.DD-<git hash or time>
# Never overwrites a release; old releases stay, so running jobs keep the code they started with.
set -eu
WRF_ROOT=${WRF_ROOT:-/projects/academic/negarkhodoe/wrf}
SRC=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
H=$(git -C "$SRC" rev-parse --short HEAD 2>/dev/null || date +%H%M%S)
VER=${1:-$(date +%Y.%m.%d)-$H}
P=$WRF_ROOT/pipeline; R=$P/releases/$VER
[[ -e $R ]] && { echo "release $VER already exists at $R; pass another version name" >&2; exit 1; }
mkdir -p "$P/releases" "$WRF_ROOT"/{fires,batches,ledger/shell,people,setaside,inputs/weather/hrrr}
mkdir "$R"
cp -r "$SRC"/bin "$SRC"/lib "$SRC"/templates "$SRC"/examples "$SRC"/tests "$SRC"/setup.sh "$SRC"/install.sh "$SRC"/arrange_ccr.sbatch "$SRC"/SKILL.md "$SRC"/SKILL_errors.md "$SRC"/README.md "$R"/
find "$R" -name __pycache__ -prune -exec rm -rf {} +
echo "$VER" > "$R/VERSION"
{ echo "release: $VER"; echo "installed: $(date -Is) by $USER on $(hostname)"; echo "from: $SRC"; echo "files:"; (cd "$R" && find . -type f ! -name MANIFEST.txt -print0 | sort -z | xargs -0 sha256sum | sed 's/^/  /'); } > "$R/MANIFEST.txt"
chmod -R a-w,a+rX "$R"; chmod a+x "$R"/bin/wrf-* "$R"/bin/legacy/*
ln -sfn "releases/$VER" "$P/current"
chgrp -R "$(stat -c %G "$WRF_ROOT")" "$WRF_ROOT/fires" "$WRF_ROOT/ledger" "$WRF_ROOT/people" "$WRF_ROOT/setaside" 2>/dev/null || true
chgrp "$(stat -c %G "$WRF_ROOT")" "$WRF_ROOT/batches" "$WRF_ROOT/inputs" "$WRF_ROOT/inputs/weather" "$WRF_ROOT/inputs/weather/hrrr" 2>/dev/null || true
chmod g+rwxs "$WRF_ROOT/fires" "$WRF_ROOT/ledger" "$WRF_ROOT/ledger/shell" "$WRF_ROOT/people" "$WRF_ROOT/setaside"
chmod g+rwxs "$WRF_ROOT/batches" "$WRF_ROOT/inputs/weather/hrrr" 2>/dev/null || true
# open what is shared to the group (only what this user owns can be changed; the rest is reported by: wrf-batch check)
find "$WRF_ROOT/inputs/weather/hrrr" -user "$USER" -type d -exec chmod g+rwxs {} + 2>/dev/null || true
find "$WRF_ROOT/inputs/weather/hrrr" -maxdepth 1 -user "$USER" -type f -exec chmod g+rw {} + 2>/dev/null || true
find "$WRF_ROOT/ledger" -user "$USER" -type f -exec chmod g+rw {} + 2>/dev/null || true
find "$WRF_ROOT/ledger" "$WRF_ROOT/people" "$WRF_ROOT/batches" -maxdepth 0 -user "$USER" -exec chmod g+rwxs {} + 2>/dev/null || true
[[ -f $WRF_ROOT/batch.conf ]] || printf '# Lab-wide settings for wrf-batch (key = value). Every key and its default: wrf-batch settings\n' > "$WRF_ROOT/batch.conf"
touch "$WRF_ROOT/ledger/commands.jsonl"; chmod g+rw "$WRF_ROOT/ledger/commands.jsonl"
source "$R/lib/wrfgate.sh"; python3 -m wrfgate.ledger log event=release_installed release="$VER" by="$USER" >/dev/null
echo "installed $R"
echo "current -> releases/$VER"
echo "add to ~/.bashrc:  source $P/current/setup.sh"
echo "then, once per person:  wrf-me --name 'Your Name' --email you@buffalo.edu"
echo "check you are ready:    wrf-batch check"
echo "run a sheet of fires:   mkdir $WRF_ROOT/batches/NAME, put the sheet in it, then: wrf-batch plan NAME"
