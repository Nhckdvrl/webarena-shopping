#!/usr/bin/env bash
# After the three parallel test runs: the train run (10 tasks, N=3, so the concurrency stays at 3),
# then one rerun of every trial that ended in evaluation_error or without a verifier record (an
# environment fault, not a score), each in a job named <run>-retry, N=3.
#
#   W=<work> scripts/run-followup.sh        (waits for "baseline done" in $W/jobs/baseline.log)
set -u
W="${W:?set W to the work directory}"
cd "$(dirname "$0")/.."
export PATH=$W/bin:$PATH JOBS_DIR=$W/jobs ADAPTER_DIR=$W/adapter/agents \
  PENGUIN_BUNDLE=$W/bundles/penguin-cli-0.2.21-node-24.18.0-linux-x86_64.tar.gz \
  PENGUIN_HOST_HOME=$W/penguin-home
LOG=$JOBS_DIR/baseline.log
balance() {
  ( set -a; . "$HOME/.secrets/penguin-go.env"; set +a
    printf 'header = "Authorization: Bearer %s"\n' "$PENGUIN_GO_API_KEY" |
      curl -sS --max-time 20 -K - https://go.penguin.ooo/api/me/by-key |
      python3 -c 'import json,sys; print(json.load(sys.stdin)["balance"]["amount"])' ) 2>/dev/null
}
until grep -q "^baseline done" "$LOG"; do sleep 60; done
grep -q "^guard: budget reached" "$LOG" && { echo "followup: budget guard fired, not continuing" >> "$LOG"; exit 1; }

TRAIN=(shopping-283 shopping-298 shopping-319 shopping-324 shopping-329 shopping-351 shopping-358
       shopping-384 shopping-386 shopping-387)
echo "base-train-r1 start $(date -u +%FT%TZ) balance_cny $(balance) N 3" >> "$LOG"
N=3 scripts/run-job.sh base-train-r1 penguin tasks "${TRAIN[@]}"
echo "base-train-r1 end $(date -u +%FT%TZ) balance_cny $(balance)" >> "$LOG"

for run in base-test-r1 base-test-r2 base-test-r3 base-train-r1; do
  tasks=$(cd "$JOBS_DIR/$run" && for d in shopping-*/; do
    m="$d/verifier/webarena_metrics.json"
    if [ ! -f "$m" ] || python3 -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1])).get("status")=="evaluation_error" else 1)' "$m"
    then echo "${d%%__*}"; fi; done | sort -u)
  [ -z "$tasks" ] && continue
  echo "$run-retry start $(date -u +%FT%TZ) balance_cny $(balance) tasks $(echo $tasks)" >> "$LOG"
  N=3 scripts/run-job.sh "$run-retry" penguin tasks $tasks
  echo "$run-retry end $(date -u +%FT%TZ) balance_cny $(balance)" >> "$LOG"
done
echo "followup done $(date -u +%FT%TZ) balance_cny $(balance)" >> "$LOG"
