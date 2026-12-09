#!/bin/sh
# Healthy once the broker has the store up, the customer signed in and Chromium ready.
# A broker failure keeps the container unhealthy, so Harbor's `compose up --wait` fails before
# the Agent starts: an environment failure, never a score.
[ -f /run/webarena/failed ] && exit 1
[ -f /run/webarena/ready ]
