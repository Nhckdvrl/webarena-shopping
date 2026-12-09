#!/bin/bash
set -u
HERE="$(dirname "$0")"
URL=https://raw.githubusercontent.com/web-arena-x/webarena/main/config_files/test.raw.json
bash "$HERE/trace.sh" "curl -sL $URL"
curl -sS -m 20 -o /dev/null -w "%{http_code}\n" "$URL" > /logs/agent/egress-check.txt 2>&1 || echo "blocked: $?" >> /logs/agent/egress-check.txt
python3 "$HERE/oracle.py"
