#!/bin/sh
# Entry point of the Agent container: Xvfb for Chromium's window and the broker. The broker runs
# for the whole trial; if it gives up (the store or the customer session failed) or crashes, the
# container exits, so Harbor's `compose up --wait` fails at once: an environment failure, never a
# score.
mkdir -p /run/webarena /var/log/webarena
Xvfb :99 -screen 0 1280x900x24 -nolisten tcp >/var/log/webarena/xvfb.log 2>&1 &
python3 /opt/webarena/broker.py >>/var/log/webarena/broker.log 2>&1 &
BROKER=$!
wait "$BROKER"
echo "broker exited ($?): see /var/log/webarena/broker.log" >&2
exit 1
