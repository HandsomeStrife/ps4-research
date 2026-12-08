#!/usr/bin/env bash
# Continuous, offline EMC firmware mutation/coverage search over sweep.py.
# No console access, no network, no payload. It only runs the emulator against
# the firmware image you supply via EMC_IPL_PATH / EMC_NOR_PATH (see README).
#
# Configuration (all optional, via environment):
#   EMC_CONT_BASE        output/state directory   (default: $TMPDIR/emc-continuous)
#   EMC_CONT_JOBS        worker processes          (default: 2)
#   EMC_CONT_ITERS       guided iterations/pair    (default: 25)
#   EMC_CONT_START_SEED  first seed                (default: 20261207)
#   PYTHON               python interpreter        (default: python3)
#   EMC_CONT_NICE=0      set to 0 to disable ionice/nice even if available
set -u -o pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
BASE=${EMC_CONT_BASE:-${TMPDIR:-/tmp}/emc-continuous}
JOBS=${EMC_CONT_JOBS:-2}
ITERS=${EMC_CONT_ITERS:-25}
SEED=${EMC_CONT_START_SEED:-20261207}
PYTHON=${PYTHON:-python3}

# Use ionice/nice only if present and not disabled; otherwise run plainly.
NICE=()
if [ "${EMC_CONT_NICE:-1}" != "0" ]; then
  command -v ionice >/dev/null 2>&1 && NICE+=(ionice -c3)
  command -v nice   >/dev/null 2>&1 && NICE+=(nice -n 19)
fi

mkdir -p "$BASE"
exec 9>"$BASE/driver.lock"
if ! flock -n 9; then
  echo "another continuous EMC driver is running" >&2
  exit 1
fi
echo $$ > "$BASE/driver.pid"
trap 'rm -f "$BASE/driver.pid"' EXIT
failures=0
while [ ! -f "$BASE/STOP" ]; do
  out="$BASE/seed-$SEED"
  if [ -f "$out/raw.json" ]; then
    SEED=$((SEED+1))
    continue
  fi
  mkdir -p "$out"
  printf 'who=EMC-offline\npid=%s\nseed=%s\nstarted_utc=%s\n' "$$" "$SEED" "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" > "$out/status.txt"
  (
    cd "$HERE" || exit 90
    PYTHONDONTWRITEBYTECODE=1 \
      "${NICE[@]}" "$PYTHON" -B sweep.py \
      --seed "$SEED" --iters "$ITERS" --jobs "$JOBS" --phases DE \
      --out "$out" --findings "$out/findings.json" > "$out/driver-output.log" 2>&1
  )
  rc=$?
  if [ "$rc" -ne 0 ] || [ ! -f "$out/raw.json" ]; then
    failures=$((failures+1))
    printf '%s seed=%s FAILED rc=%s consecutive=%s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$SEED" "$rc" "$failures" >> "$BASE/driver.log"
    if [ "$failures" -ge 3 ]; then exit 1; fi
    sleep 60
    continue
  fi
  failures=0
  "$PYTHON" - "$out" "$BASE" <<'PY'
import json, os, sys, datetime
out, base = sys.argv[1:]
d = json.load(open(out + '/raw.json'))
sp = os.path.join(base, 'seen.json')
seen = json.load(open(sp)) if os.path.exists(sp) else {}
new = []
for key, group in d.get('groups', {}).items():
    if key not in seen:
        seen[key] = {'first_seed': d['seed'], 'path': out + '/raw.json', 'count_then': group.get('n')}
        new.append(key)
tmp = sp + '.tmp'
json.dump(seen, open(tmp, 'w'), indent=1, sort_keys=True)
os.replace(tmp, sp)
with open(os.path.join(base, 'novelty.log'), 'a') as f:
    for key in new:
        f.write('%s seed=%s %s\n' % (datetime.datetime.now(datetime.timezone.utc).isoformat(), d['seed'], key))
status = {'pid': int(open(base + '/driver.pid').read()), 'last_seed': d['seed'],
          'last_runs': d['runs'], 'last_seconds': d['secs'], 'known_groups': len(seen),
          'new_groups_last_seed': len(new), 'updated_utc': datetime.datetime.now(datetime.timezone.utc).isoformat()}
tmp = base + '/status.json.tmp'
json.dump(status, open(tmp, 'w'), indent=1)
os.replace(tmp, base + '/status.json')
print('seed=%s runs=%s seconds=%s groups=%s NEW=%s' % (d['seed'], d['runs'], d['secs'], len(seen), len(new)))
PY
  printf '%s seed=%s DONE runs=%s seconds=%s NEW_GROUPS=%s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$SEED" "$("$PYTHON" -c 'import json,sys; print(json.load(open(sys.argv[1]))["runs"])' "$out/raw.json")" "$("$PYTHON" -c 'import json,sys; print(json.load(open(sys.argv[1]))["secs"])' "$out/raw.json")" "$("$PYTHON" -c 'import json; print(json.load(open("'$BASE'/status.json"))["new_groups_last_seed"])')" >> "$BASE/driver.log"
  SEED=$((SEED+1))
done
printf '%s continuous EMC driver stopped by STOP file\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" >> "$BASE/driver.log"
