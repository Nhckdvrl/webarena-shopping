#!/bin/bash
# Harbor verifier entry point: score this trial. evaluate.py writes webarena_metrics.json always,
# and reward.txt / reward.json only for a scored (or invalid) run; an evaluation error leaves no
# reward file, so Harbor records the trial as failed rather than as a 0.
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json
python3 /tests/evaluate.py
exit 0
