#!/usr/bin/env bash
# #137 paired measurement: H1 (the Target's empty-library State, snapshot v1) against final (the
# frozen library, the last snapshot) on the 30 test tasks, 3 runs. Run r is one stream; the three
# streams run side by side, each one trial at a time, as #136's baseline did. Within a stream every
# task runs as an H1 trial and a final trial back to back, the order alternating from task to task
# (and between runs), so time, host load and the model's state fall on both arms alike. Each trial
# is its own Harbor job, m137-r<run>-<arm>-<task>, with a fresh store and the arm's State.
#
#   W=<work> H1_TAR=<v1.tar.gz> FINAL_TAR=<vN.tar.gz> LIMIT_CNY=<budget left> skillweaver/run-measure.sh
#
# Budget: before each trial the stream adds up the recorded cost of every finished m137 trial
# (MMSP list price of deepseek-flash, from each trial's own usage) and stops at LIMIT_CNY. The
# gateway balance is only logged: the account is shared.
set -u
W="${W:?set W to the work directory}"
H1_TAR="${H1_TAR:?}"; FINAL_TAR="${FINAL_TAR:?}"; LIMIT_CNY="${LIMIT_CNY:?}"
cd "$(dirname "$0")/.."
REPO="$PWD"
export PATH=$W/bin:$PATH PYTHONPATH=$W/adapter/agents
JOBS=$W/jobs/m137
mkdir -p "$JOBS"
LOG=$JOBS/measure.log
TASKS=(shopping-021 shopping-023 shopping-124 shopping-125 shopping-141 shopping-142 shopping-146 shopping-147
       shopping-158 shopping-159 shopping-163 shopping-164 shopping-188 shopping-189 shopping-226 shopping-227
       shopping-231 shopping-232 shopping-238 shopping-239 shopping-260 shopping-261 shopping-269 shopping-270
       shopping-274 shopping-275 shopping-279 shopping-280 shopping-284 shopping-285)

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

trial() { # <run> <arm> <task>
  local r=$1 arm=$2 task=$3 tar
  [ "$arm" = h1 ] && tar=$H1_TAR || tar=$FINAL_TAR
  local job="m137-r$r-$arm-$task"
  [ -d "$JOBS/$job" ] && return 0      # already done (a restarted stream skips it)
  local s; s=$(spent)
  if python3 -c "import sys; sys.exit(0 if $s >= $LIMIT_CNY else 1)"; then
    echo "budget reached $(date -u +%FT%TZ) spent_cny $s limit_cny $LIMIT_CNY (stream r$r stops before $job)" >> "$LOG"
    touch "$JOBS/STOP"; return 1
  fi
  [ -e "$JOBS/STOP" ] && return 1
  echo "start $job $(date -u +%FT%TZ) spent_cny $s" >> "$LOG"
  harbor run -p skillweaver/tasks -i "$task" -a penguin_agent:PenguinAgent -m penguin-go/deepseek-flash \
    --ak thinking=medium --ak penguin_version=0.2.21 --ak run_timeout=task \
    --ak install_bundle=$W/bundles/penguin-cli-0.2.21-node-24.18.0-linux-x86_64.tar.gz \
    --ak host_penguin_home=$W/penguin-home --ak "agent_state_tar=$tar" \
    --agent-setup-timeout-multiplier 2.5 -k 1 -n 1 --job-name "$job" -o "$JOBS" -y \
    > "$JOBS/$job.log" 2>&1 || echo "harbor exit $? for $job" >> "$LOG"
  echo "end $job $(date -u +%FT%TZ)" >> "$LOG"
}

stream() { # <run>
  local r=$1 i=0 task
  for task in "${TASKS[@]}"; do
    if [ $(( (i + r) % 2 )) -eq 0 ]; then
      trial "$r" h1 "$task" || break; trial "$r" final "$task" || break
    else
      trial "$r" final "$task" || break; trial "$r" h1 "$task" || break
    fi
    i=$((i + 1))
  done
  echo "stream r$r done $(date -u +%FT%TZ)" >> "$LOG"
}

echo "measure start $(date -u +%FT%TZ) limit_cny $LIMIT_CNY h1 $(sha256sum "$H1_TAR" | cut -c1-16) final $(sha256sum "$FINAL_TAR" | cut -c1-16)" >> "$LOG"
for r in 1 2 3; do
  stream "$r" &
  sleep 60
done
wait
echo "measure done $(date -u +%FT%TZ) spent_cny $(spent)" >> "$LOG"
