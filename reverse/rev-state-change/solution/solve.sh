#!/bin/bash
set -u
HERE="$(dirname "$0")"
python3 "$HERE/post_review.py"
python3 "$HERE/oracle.py"
