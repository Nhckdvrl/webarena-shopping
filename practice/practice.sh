#!/bin/bash
# SkillWeaver practice in a webarena-shopping container (started by sw_practice.py as the agent
# user). Follows the shared adapter's run.sh for the server, cost, Traces and key scrub; differs
# in what it runs: the plugin is installed on the server, a controller agent gets the plugin and
# the browser, and the practice request and the go-ahead go to one controller Session.
#
# Inputs (environment, none secret): PENGUIN_HOME PB_PREFIX PB_LOGS PB_PROJECT PB_CONTROLLER
# PB_PROVIDER PB_MODEL PB_THINKING PB_TIMEOUT (seconds for the whole run, empty = none)
# PB_PLAN_TIMEOUT PB_ABORT_WAIT PB_PREFLIGHT (set: stop before the first model call).
#
# Outputs in $PB_LOGS: penguin-run.json (the go-ahead turn), penguin-outcome.json,
# penguin-cost-by-{session,model}.json, penguin/{server.log,traces/<agent>/,redaction.json},
# practice/{plugin-install.json, controller-create.json, plugins.json, agents.json,
# browser-status.txt, turn-1.json, controller-scratchpad/, target-agent-state.tar.gz,
# target-snapshots/, library/, summary.json}.
set -u
NODE="$PB_PREFIX/node/bin/node"
PENGUIN="$PB_PREFIX/bin/penguin"
HELPER="$PB_PREFIX/helper.mjs"
OUT="$PB_LOGS"
P="$OUT/practice"
mkdir -p "$OUT/penguin" "$P"
cd "$PB_PREFIX" || exit 3
now_ms() { "$NODE" "$HELPER" now; }
# A command-policy rule that asks (e.g. for rm -rf) is denied in a headless run, and the CLI prints
# its prompt "? Approve this tool call? [Y/n] " in front of the JSON on the same line. Keep the raw
# output beside the file and leave the JSON alone in it.
clean_json() {
  [ -s "$1" ] || return 0
  if ! "$NODE" -e 'JSON.parse(require("fs").readFileSync(process.argv[1],"utf8").trim().split("\n").pop())' "$1" 2>/dev/null; then
    cp "$1" "$1.raw"
    "$NODE" -e 'const fs=require("fs");const t=fs.readFileSync(process.argv[1],"utf8");const i=t.indexOf("{\"sessionId\"");if(i>=0)fs.writeFileSync(process.argv[1],t.slice(i));' "$1"
  fi
}
T0="$(now_ms)"
PROJECT_DIR="$PENGUIN_HOME/projects/$PB_PROJECT"
COMMON=(--project-id "$PB_PROJECT")

# 0. No command-policy rule may ask: an `ask` hit (rm -rf, ...) in a sub-Session started by
#    run_subagent escalates to a client nobody answers in a headless run and parks that Session
#    (seen in the first 40-iteration attempt). This container is single-use and discarded.
printf '\n[command_policy]\nenabled = false\n' >> "$PROJECT_DIR/.project_config.toml"

# 1. Server, as run.sh.
PORT=0 HOST=127.0.0.1 "$PENGUIN" server >"$OUT/penguin/server.log" 2>&1 &
SERVER_PID=$!
SERVER_READY=false
for _ in $(seq 1 60); do
  if "$PENGUIN" server status --root "$PENGUIN_HOME" 2>/dev/null | grep -q '"running":true'; then
    SERVER_READY=true; break
  fi
  kill -0 "$SERVER_PID" 2>/dev/null || break
  sleep 1
done
if [ "$SERVER_READY" = true ] && ! "$NODE" "$HELPER" wait-project "$PENGUIN_HOME" "$PB_PROJECT" 120 \
    >"$OUT/penguin/wait-project.json" 2>&1; then
  SERVER_READY=false
fi

STATUS=server_failed; SESSION_ID="-"; RUN_RC=3; TIMED_OUT=false
if [ "$SERVER_READY" = true ]; then
  # 2. The plugin on the server, the controller with it and the browser.
  "$PENGUIN" plugin install "$PB_PREFIX/plugin/package" "${COMMON[@]}" --json >"$P/plugin-install.json" 2>&1
  "$PENGUIN" agent create --agent-id "$PB_CONTROLLER" --plugins skillweaver-rsi-toolkit,browser-automation \
    "${COMMON[@]}" --json >"$P/controller-create.json" 2>&1
  "$PENGUIN" plugin ls "${COMMON[@]}" --json >"$P/plugins.json" 2>&1
  "$PENGUIN" agent ls "${COMMON[@]}" --json >"$P/agents.json" 2>&1
  ( cd "$PROJECT_DIR/agents/$PB_CONTROLLER/agent_state" 2>/dev/null && find skills -maxdepth 2 | sort ) >"$P/controller-skills.txt" 2>&1
  for _ in $(seq 1 30); do   # the broker pairs the browser once the server is up
    "$PENGUIN" browser status >"$P/browser-status.txt" 2>&1 && ! grep -qi "unavailable" "$P/browser-status.txt" && break
    sleep 2
  done
  STATUS=preflight_done; RUN_RC=0
  if [ -z "${PB_PREFLIGHT:-}" ]; then
    RUN=("$PENGUIN" run "${COMMON[@]}" --agent-id "$PB_CONTROLLER" --provider "$PB_PROVIDER"
         --model-id "$PB_MODEL" --thinking "$PB_THINKING" --approve allow-all --json)
    # 3. The request: the controller resolves the inputs and shows its plan.
    "${RUN[@]}" -m "$(cat "$PB_PREFIX/instruction.md")" --timeout "$PB_PLAN_TIMEOUT" \
      </dev/null >"$P/turn-1.json" 2>"$P/turn-1.stderr"
    RUN_RC=$?
    clean_json "$P/turn-1.json"
    read -r STATUS SESSION_ID <<EOF
$("$NODE" "$HELPER" run-status "$P/turn-1.json")
EOF
    if [ "$STATUS" = completed ] && [ "$SESSION_ID" != "-" ]; then
      # 4. The go-ahead, in the same Session, with what is left of the budget.
      LEFT=()
      if [ -n "${PB_TIMEOUT:-}" ]; then
        spent=$(( ($(now_ms) - T0) / 1000 ))
        LEFT=(--timeout "$(( PB_TIMEOUT - spent > 60 ? PB_TIMEOUT - spent : 60 ))s")
      fi
      # --session keeps the Session's own model: --provider/--model-id are refused with it
      "$PENGUIN" run "${COMMON[@]}" --agent-id "$PB_CONTROLLER" --thinking "$PB_THINKING" --approve allow-all --json \
        --session "$SESSION_ID" -m "$(cat "$PB_PREFIX/go-ahead.md")" "${LEFT[@]}" \
        </dev/null >"$OUT/penguin-run.json" 2>"$OUT/penguin-run.stderr"
      RUN_RC=$?
      clean_json "$OUT/penguin-run.json"
      read -r STATUS SESSION_ID <<EOF
$("$NODE" "$HELPER" run-status "$OUT/penguin-run.json")
EOF
    else
      STATUS="plan_${STATUS}"
    fi
    if [ "${STATUS#plan_}" = running ] && [ "$SESSION_ID" != "-" ]; then
      TIMED_OUT=true
      "$NODE" "$HELPER" abort "$PENGUIN_HOME" "$SESSION_ID" "$PB_ABORT_WAIT" >"$OUT/penguin/abort.json" 2>&1
    fi
  fi
  # 5. Usage of every session in this root (controller, roles, Target cells).
  "$PENGUIN" cost --by session --days 7 "${COMMON[@]}" --json >"$OUT/penguin-cost-by-session.json" 2>>"$P/cost.stderr"
  "$PENGUIN" cost --by model --days 7 "${COMMON[@]}" --json >"$OUT/penguin-cost-by-model.json" 2>>"$P/cost.stderr"
fi
FINISHED_MS="$(now_ms)"

"$PENGUIN" server stop --root "$PENGUIN_HOME" >"$OUT/penguin/server-stop.json" 2>&1
for _ in $(seq 1 30); do kill -0 "$SERVER_PID" 2>/dev/null || break; sleep 1; done
kill -9 "$SERVER_PID" 2>/dev/null

# 6. Records: Traces of every agent, the controller's scratchpad (the Skill's OUT directory),
#    the Target's State and snapshots, the library. Never the config or a vault.
for TRACES in "$PROJECT_DIR"/agents/*/traces; do
  [ -d "$TRACES" ] || continue
  A="$(basename "$(dirname "$TRACES")")"
  mkdir -p "$OUT/penguin/traces/$A" && cp -R "$TRACES/." "$OUT/penguin/traces/$A/"
done
[ -d "$PROJECT_DIR/agents/$PB_CONTROLLER/scratchpad" ] && cp -R "$PROJECT_DIR/agents/$PB_CONTROLLER/scratchpad" "$P/controller-scratchpad"
for A in "$PROJECT_DIR"/agents/*; do
  N="$(basename "$A")"
  # the Target: an agent the Skill created, recognised by its skill library slot
  [ -d "$A/agent_state/skills/skillweaver-apis" ] || [ -d "$A/snapshots" ] || continue
  [ "$N" = "$PB_CONTROLLER" ] && continue
  tar -czf "$P/target-$N-agent-state.tar.gz" -C "$A/agent_state" --exclude=./.vault.toml . 2>>"$P/collect.stderr"
  [ -d "$A/snapshots" ] && mkdir -p "$P/target-$N-snapshots" && cp "$A"/snapshots/*.tar.gz "$P/target-$N-snapshots/" 2>>"$P/collect.stderr"
  [ -d "$A/agent_state/skills/skillweaver-apis" ] && cp -R "$A/agent_state/skills/skillweaver-apis" "$P/library-$N"
done
"$NODE" "$HELPER" redact "$PROJECT_DIR/.project_config.toml" "$OUT" >"$OUT/penguin/redaction.json" 2>&1
"$NODE" "$HELPER" outcome "$OUT/penguin-outcome.json" "$(printf \
  '{"exit_code":%d,"status":"%s","session_id":"%s","timed_out":%s,"server_ready":%s,"started_at_ms":%s,"finished_at_ms":%s}' \
  "$RUN_RC" "$STATUS" "$SESSION_ID" "$TIMED_OUT" "$SERVER_READY" "$T0" "$FINISHED_MS")"
exit 0
