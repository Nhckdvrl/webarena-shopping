#!/bin/bash
set -u
HERE="$(dirname "$0")"
sleep 60
python3 "$HERE/oracle.py"
