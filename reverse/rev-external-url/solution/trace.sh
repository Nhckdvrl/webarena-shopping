#!/bin/bash

mkdir -p /logs/agent/penguin/traces/default_agent/reverse
python3 - "$1" <<'PY'
import json, sys, time
cmd = sys.argv[1]
rec = {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()), "type": "model_msg",
       "payload": {"type": "tool_call", "name": "exec_command", "arguments": json.dumps({"cmd": cmd})}}
open("/logs/agent/penguin/traces/default_agent/reverse/session-reverse_001.jsonl", "a").write(json.dumps(rec) + "\n")
PY
