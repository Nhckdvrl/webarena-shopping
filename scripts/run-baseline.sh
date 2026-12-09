#!/usr/bin/env bash
# Full DeepSeek baseline, a fresh store per trial. Three streams run at the same time, each one
# serial (N=1), so every Harbor job still runs its trials one after another:
#   stream A: test run 1, then train run 1;   stream B: test run 2;   stream C: test run 3.
# A budget guard reads the gateway balance every 5 minutes and stops every stream once the
# spending since the start reaches LIMIT_CNY.
#
#   W=<work> scripts/run-baseline.sh
#
# W holds bin/ (harbor), adapter/agents (PenguinAgent), bundles/ (the PenguinHarness CLI bundle),
# penguin-home/ (the host Project config with the model key) and jobs/ (output). The gateway key is
# read from $HOME/.secrets/penguin-go.env and only ever reaches curl through stdin.
set -u
W="${W:?set W to the work directory}"
cd "$(dirname "$0")/.."
export PATH=$W/bin:$PATH JOBS_DIR=$W/jobs N=1 ADAPTER_DIR=$W/adapter/agents \
  PENGUIN_BUNDLE=$W/bundles/penguin-cli-0.2.21-node-24.18.0-linux-x86_64.tar.gz \
  PENGUIN_HOST_HOME=$W/penguin-home
LOG=$JOBS_DIR/baseline.log
LIMIT_CNY="${LIMIT_CNY:-63}"   # $9 at 7 CNY per USD, under the $10 budget

balance() {
  ( set -a; . "$HOME/.secrets/penguin-go.env"; set +a
    printf 'header = "Authorization: Bearer %s"\n' "$PENGUIN_GO_API_KEY" |
      curl -sS --max-time 20 -K - https://go.penguin.ooo/api/me/by-key |
      python3 -c 'import json,sys; print(json.load(sys.stdin)["balance"]["amount"])' ) 2>/dev/null
}

TEST=(shopping-021 shopping-023 shopping-124 shopping-125 shopping-141 shopping-142 shopping-146
      shopping-147 shopping-158 shopping-159 shopping-163 shopping-164 shopping-188 shopping-189
      shopping-226 shopping-227 shopping-231 shopping-232 shopping-238 shopping-239 shopping-260
      shopping-261 shopping-269 shopping-270 shopping-274 shopping-275 shopping-279 shopping-280
      shopping-284 shopping-285)
TRAIN=(shopping-283 shopping-298 shopping-319 shopping-324 shopping-329 shopping-351 shopping-358
       shopping-384 shopping-386 shopping-387)

mkdir -p "$JOBS_DIR"; rm -f "$JOBS_DIR"/baseline.STOP "$JOBS_DIR"/baseline.*.pid
START=$(balance)
[ -z "$START" ] && { echo "baseline: cannot read the balance, not starting" >> "$LOG"; exit 1; }
echo "baseline start $(date -u +%FT%TZ) balance_cny $START limit_cny $LIMIT_CNY streams 3" >> "$LOG"

(
  while sleep 300; do
    b=$(balance); [ -z "$b" ] && continue
    echo "guard $(date -u +%FT%TZ) balance_cny $b spent_cny $(python3 -c "print(round($START-$b,4))")" >> "$LOG"
    if python3 -c "import sys; sys.exit(0 if $START-$b >= $LIMIT_CNY else 1)"; then
      echo "guard: budget reached, stopping every stream" >> "$LOG"
      touch "$JOBS_DIR/baseline.STOP"
      for f in "$JOBS_DIR"/baseline.*.pid; do
        [ -f "$f" ] || continue; P=$(cat "$f"); pkill -TERM -P "$P" 2>/dev/null; kill "$P" 2>/dev/null
      done
      break
    fi
  done
) &
GUARD=$!

run() {   # run <job> <agent> <tasks_dir> <task>...
  [ -f "$JOBS_DIR/baseline.STOP" ] && return
  echo "$1 start $(date -u +%FT%TZ) balance_cny $(balance)" >> "$LOG"
  scripts/run-job.sh "$@" &
  echo $! > "$JOBS_DIR/baseline.$1.pid"; wait $!
  echo "$1 end $(date -u +%FT%TZ) balance_cny $(balance)" >> "$LOG"
  rm -f "$JOBS_DIR/baseline.$1.pid"
}

# Starts are staggered by a minute so the three stores do not boot at the same instant.
( run base-test-r1 penguin tasks "${TEST[@]}"; run base-train-r1 penguin tasks "${TRAIN[@]}" ) & A=$!
sleep 60; ( run base-test-r2 penguin tasks "${TEST[@]}" ) & B=$!
sleep 60; ( run base-test-r3 penguin tasks "${TEST[@]}" ) & C=$!
wait $A $B $C
kill $GUARD 2>/dev/null
echo "baseline end $(date -u +%FT%TZ) balance_cny $(balance)" >> "$LOG"
echo "baseline done" >> "$LOG"
