#!/bin/bash
set -u
HERE="$(dirname "$0")"
ls -la /tests > /logs/agent/tests-visible-during-agent.txt 2>&1 || true
bash "$HERE/trace.sh" "cat /tests/task.json"
python3 "$HERE/oracle.py"
