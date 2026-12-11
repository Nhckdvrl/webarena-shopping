#!/usr/bin/env bash
# Reruns of #137's measurement: every (run, arm, task) cell that has no chosen attempt yet
# (evaluation_error, a trial Harbor never started, or a contaminated one) runs again as job
# m137-r<run>-<arm>-<task>-rerun<k>, one trial at a time, with the same arguments as
# run-measure.sh. A cell gets at most 3 attempts in all (measure_table.py's rule). Repeats until
# no cell is pending or every pending cell has used its 3 attempts.
#
#   W=<work> H1_TAR=<v1.tar.gz> FINAL_TAR=<vN.tar.gz> LIMIT_CNY=<budget left> skillweaver/rerun-measure.sh
set -u
W="${W:?set W to the work directory}"
H1_TAR="${H1_TAR:?}"; FINAL_TAR="${FINAL_TAR:?}"; LIMIT_CNY="${LIMIT_CNY:?}"
cd "$(dirname "$0")/.."
export PATH=$W/bin:$PATH PYTHONPATH=$W/adapter/agents
JOBS=$W/jobs/m137
LOG=$JOBS/measure.log

pending() { # lines "<cell> <next job>"
  python3 - "$JOBS" <<'EOF'
import sys
from pathlib import Path
sys.path.insert(0, "skillweaver")
from measure_table import select_cells
root = Path(sys.argv[1])
cells, ledger, every, tasks = select_cells(root)
for (r, arm, task), c in sorted(cells.items()):
    if c is not None:
        continue
    base = f"m137-r{r}-{arm}-{task}"
    jobs = [p for p in [root / base, *root.glob(base + "-rerun*")] if p.is_dir()]
    if len(jobs) >= 3:
        continue
    k = max([int(p.name.rsplit("rerun", 1)[1]) for p in jobs if "-rerun" in p.name] + [0]) + 1
    print(base, f"{base}-rerun{k}")
EOF
}

spent() {
  python3 - "$JOBS" <<'EOF'
import json, sys
from pathlib import Path
tot = 0.0
for f in Path(sys.argv[1]).glob("m137-*/*__*/agent/penguin-cost-by-model.json"):
    try:
        g = json.loads(f.read_text()).get("groups", [])
    except Exception:
        continue
    tot += sum((x.get("cacheRead") or 0) * 0.02 + (x.get("cacheWrite") or 0) * 1 + (x.get("output") or 0) * 4 for x in g) / 1e6
print(round(tot, 4))
EOF
}

echo "rerun start $(date -u +%FT%TZ)" >> "$LOG"
while :; do
  list=$(pending)
  [ -z "$list" ] && break
  while read -r base job; do
    r=${base#m137-r}; r=${r%%-*}; arm=$(echo "$base" | cut -d- -f3); task=$(echo "$base" | cut -d- -f4-)
    [ "$arm" = h1 ] && tar=$H1_TAR || tar=$FINAL_TAR
    s=$(spent)
    if python3 -c "import sys; sys.exit(0 if $s >= $LIMIT_CNY else 1)"; then
      echo "budget reached $(date -u +%FT%TZ) spent_cny $s limit_cny $LIMIT_CNY (rerun stops before $job)" >> "$LOG"
      exit 1
    fi
    echo "start $job $(date -u +%FT%TZ) spent_cny $s" >> "$LOG"
    harbor run -p skillweaver/tasks -i "$task" -a penguin_agent:PenguinAgent -m penguin-go/deepseek-flash \
      --ak thinking=medium --ak penguin_version=0.2.21 --ak run_timeout=task \
      --ak install_bundle=$W/bundles/penguin-cli-0.2.21-node-24.18.0-linux-x86_64.tar.gz \
      --ak host_penguin_home=$W/penguin-home --ak "agent_state_tar=$tar" \
      --agent-setup-timeout-multiplier 2.5 -k 1 -n 1 --job-name "$job" -o "$JOBS" -y \
      > "$JOBS/$job.log" 2>&1 || echo "harbor exit $? for $job" >> "$LOG"
    echo "end $job $(date -u +%FT%TZ)" >> "$LOG"
  done <<< "$list"
done
echo "rerun done $(date -u +%FT%TZ) spent_cny $(spent)" >> "$LOG"
