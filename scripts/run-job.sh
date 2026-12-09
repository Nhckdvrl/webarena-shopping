#!/usr/bin/env bash
# Run one Harbor job of webarena-shopping trials, each in a fresh store.
#
#   scripts/run-job.sh <job_name> <oracle|nop|penguin> <tasks_dir> <task_glob>...
#
# N (default 1) trials run at once; the baseline runs serially (N=1).
# penguin: PenguinAgent with the experiment's fixed settings; reads ADAPTER_DIR, PENGUIN_BUNDLE and
# PENGUIN_HOST_HOME from the environment (the model key stays in the host PenguinHarness config).
# Output: $JOBS_DIR/<job_name>/ (Harbor's layout) and $JOBS_DIR/<job_name>.log.
set -euo pipefail
JOB="$1"; AGENT="$2"; TASKS="$3"; shift 3
JOBS_DIR="${JOBS_DIR:?set JOBS_DIR}"
mkdir -p "$JOBS_DIR"
INCLUDES=()
for g in "$@"; do INCLUDES+=(-i "$g"); done
case "$AGENT" in
  oracle|nop) AGENT_ARGS=(-a "$AGENT") ;;
  penguin)
    export PYTHONPATH="${ADAPTER_DIR:?set ADAPTER_DIR}"
    AGENT_ARGS=(-a penguin_agent:PenguinAgent -m penguin-go/deepseek-flash
      --ak thinking=medium --ak penguin_version=0.2.21 --ak run_timeout=task
      --ak "install_bundle=${PENGUIN_BUNDLE:?set PENGUIN_BUNDLE}"
      --ak "host_penguin_home=${PENGUIN_HOST_HOME:?set PENGUIN_HOST_HOME}"
      --agent-setup-timeout-multiplier 2.5) ;;
  *) echo "agent must be oracle, nop or penguin" >&2; exit 2 ;;
esac
{
  echo "job $JOB agent $AGENT tasks $* start $(date -u +%FT%TZ)"
  s=$(date +%s)
  harbor run -p "$TASKS" "${INCLUDES[@]}" "${AGENT_ARGS[@]}" -k 1 -n "${N:-1}" \
    --job-name "$JOB" -o "$JOBS_DIR" -y || echo "harbor exit $?"
  echo "job $JOB end $(date -u +%FT%TZ) seconds $(( $(date +%s) - s ))"
} >> "$JOBS_DIR/$JOB.log" 2>&1
echo "$JOB done" >> "$JOBS_DIR/$JOB.log"
