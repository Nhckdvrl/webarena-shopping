#!/bin/sh
# Entry point of the store container. The image (shopping_final_0712) is used unchanged; this
# script only configures the fresh container it runs in, as reset-shopping.sh of the 2026-11
# experiment did, and signs the customer in:
#
#   1. scheduled maintenance off: cron stays out of Supervisor (it cleans carts mid-run);
#   2. nginx on port 7770: the store shares the Agent container's network namespace and serves
#      http://localhost:7770, the base URL WebArena's tasks and the learned SkillWeaver APIs use;
#   3. Supervisor starts the store; MySQL is awaited; the base URL is set and the cache flushed
#      (WebArena's environment_docker/README.md);
#   4. WebArena's public test customer (browser_env/env_config.py) signs in over HTTP, as
#      WebArena's auto_login.py does in a browser, and only the session cookies are handed to the
#      Agent container through the shared /handoff volume. The password stays in this container.
set -eu
SITE=http://localhost:7770
LOG=/var/log/webarena-site.log
log() { echo "[site] $(date -u +%H:%M:%S) $*" | tee -a "$LOG"; }

if [ -f /etc/supervisor.d/cron.ini ]; then
  mv /etc/supervisor.d/cron.ini /etc/supervisor.d/cron.disabled
fi
test -f /etc/supervisor.d/cron.disabled
log "cron left out of Supervisor"

changed=0
for f in $(grep -rlE 'listen[[:space:]]+(\[::\]:)?80([[:space:];]|$)' /etc/nginx 2>/dev/null); do
  sed -i -E 's/listen([[:space:]]+)80([[:space:];])/listen\17770\2/; s/listen([[:space:]]+)\[::\]:80([[:space:];])/listen\1[::]:7770\2/' "$f"
  changed=$((changed + 1))
done
log "nginx listens on 7770 ($changed file(s))"

supervisord -n -j /supervisord.pid &
SUP=$!

i=0
until mysql -u magentouser -pMyPassword magentodb -e 'select 1' >/dev/null 2>&1; do
  i=$((i + 1)); [ $i -lt 180 ] || { log "MySQL did not come up"; exit 3; }
  sleep 2
done
log "MySQL up"
/var/www/magento2/bin/magento setup:store-config:set --base-url="$SITE" >>"$LOG" 2>&1
mysql -u magentouser -pMyPassword magentodb -e "UPDATE core_config_data SET value='$SITE/' WHERE path = 'web/secure/base_url';"
/var/www/magento2/bin/magento cache:flush >>"$LOG" 2>&1
log "base URL $SITE, cache flushed"

i=0
until [ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$SITE/" || true)" = 200 ]; do
  i=$((i + 1)); [ $i -lt 180 ] || { log "the store did not answer 200"; exit 4; }
  sleep 2
done
if supervisorctl status 2>/dev/null | grep -q '^cron[[:space:]]'; then
  log "cron is still configured"; exit 5
fi
log "store up"

# Sign the customer in and hand over the session cookies.
JAR=/tmp/customer.jar
rm -f "$JAR"
FORM_KEY=$(curl -s -c "$JAR" -b "$JAR" "$SITE/customer/account/login/" \
  | grep -o 'name="form_key" type="hidden" value="[^"]*"' | head -1 | sed 's/.*value="//;s/"//')
[ -n "$FORM_KEY" ] || { log "no form_key on the login page"; exit 6; }
curl -s -c "$JAR" -b "$JAR" -o /dev/null -L \
  --data-urlencode "form_key=$FORM_KEY" \
  --data-urlencode "login[username]=emma.lopez@gmail.com" \
  --data-urlencode "login[password]=Password.123" \
  --data-urlencode "send=" \
  "$SITE/customer/account/loginPost/"
if ! curl -s -c "$JAR" -b "$JAR" "$SITE/customer/account/" | grep -q "My Account"; then
  log "the customer sign-in did not reach the account page"; exit 7
fi
mkdir -p /handoff
awk 'BEGIN { printf "[" ; n = 0 }
  /^#HttpOnly_/ { http = "true"; sub(/^#HttpOnly_/, "") ; ok = 1 }
  !/^#/ && NF >= 7 { if (!ok) http = "false";
    printf "%s{\"name\":\"%s\",\"value\":\"%s\",\"domain\":\"%s\",\"path\":\"%s\",\"httpOnly\":%s,\"secure\":false,\"sameSite\":\"Lax\"}", (n++ ? "," : ""), $6, $7, $1, $3, http }
  { ok = 0 }
  END { print "]" }' "$JAR" > /handoff/session.json.tmp
mv /handoff/session.json.tmp /handoff/session.json
rm -f "$JAR"
log "customer signed in; $(grep -o '"name"' /handoff/session.json | wc -l) session cookies handed over"

wait "$SUP"
