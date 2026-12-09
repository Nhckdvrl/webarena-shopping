#!/bin/sh
# Reverse test: run the normal entry, then stop the store once the Agent container took the session.
sh /webarena-site/site-entry.sh &
until [ -f /handoff/session.json ]; do sleep 1; done
while [ -f /handoff/session.json ]; do sleep 1; done
sleep 20
supervisorctl stop all >/var/log/webarena-site-down.log 2>&1
echo "store stopped on purpose" >> /var/log/webarena-site-down.log
sleep infinity
