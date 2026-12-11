#!/bin/bash
# Budget guard of a practice run, on the host: every 5 minutes it reads the practice container's
# own usage (`penguin cost`, every session of that data root: controller, roles, Target cells),
# prices it at the MMSP list price of deepseek-flash (CNY per million tokens: cache 0.02, input 1,
# output 4) and, at the limit, aborts the controller Session, so practice.sh still stops cleanly
# and collects the records. The gateway balance is not used: the account is shared.
#
#   practice/guard.sh <jobs_dir>/<job_name> <limit_cny>      (writes <jobs_dir>/<job_name>.guard.log)
set -u
JOB="$1"; LIMIT="$2"; LOG="$JOB.guard.log"
echo "guard start $(date -u +%FT%TZ) limit_cny $LIMIT" >> "$LOG"
while true; do
  T=$(ls -d "$JOB"/*__* 2>/dev/null | head -1)
  if [ -n "$T" ] && [ -f "$T/result.json" ] && python3 -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1])).get("finished_at") else 1)' "$T/result.json"; then
    echo "guard end $(date -u +%FT%TZ): trial finished" >> "$LOG"; exit 0
  fi
  C=""
  [ -n "$T" ] && C=$(docker ps --format '{{.Names}}' | grep -i "^$(basename "$T" | tr 'A-Z' 'a-z')__env-main-1$" | head -1)
  if [ -n "$C" ]; then
    U=$(docker exec "$C" stat -c %u /opt/penguin-bench/home 2>/dev/null)
    COST=$(docker exec -u "${U:-0}" -w /opt/penguin-bench -e PENGUIN_HOME=/opt/penguin-bench/home "$C" \
      /opt/penguin-bench/bin/penguin cost --by model --days 7 --project-id default_project --json 2>/dev/null |
      python3 -c '
import json, sys
try:
    g = json.load(sys.stdin).get("groups", [])
except Exception:
    print("nan"); sys.exit()
t = {k: sum(x.get(k) or 0 for x in g) for k in ("cacheRead", "cacheWrite", "output", "requests")}
print(round((t["cacheRead"] * 0.02 + t["cacheWrite"] * 1 + t["output"] * 4) / 1e6, 4), t["requests"])')
    echo "guard $(date -u +%FT%TZ) cost_cny_requests $COST" >> "$LOG"
    CNY=${COST%% *}
    if [ "$CNY" != nan ] && python3 -c "import sys; sys.exit(0 if float('$CNY') >= float('$LIMIT') else 1)"; then
      SID=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["sessionId"])' "$T/agent/practice/turn-1.json" 2>/dev/null)
      echo "guard: limit reached at $CNY CNY, aborting controller session $SID" >> "$LOG"
      docker exec -u "${U:-0}" -w /opt/penguin-bench -e PENGUIN_HOME=/opt/penguin-bench/home "$C" \
        /opt/penguin-bench/node/bin/node /opt/penguin-bench/helper.mjs abort /opt/penguin-bench/home "$SID" 300 >> "$LOG" 2>&1
      exit 0
    fi
  fi
  sleep 300
done
