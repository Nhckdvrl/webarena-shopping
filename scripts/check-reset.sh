#!/usr/bin/env bash
# Reset check: start the store twice from the image, each time exactly as a trial does (site-entry.sh,
# including the customer sign-in), and compare checksums of the tables the tasks read and the
# contract protects. Writes the per-start checksums, the comparison, and the state baseline the
# evaluator uses (tests/contract.json `state_check`).
#
#   scripts/check-reset.sh <out_dir>
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${1:?usage: check-reset.sh <out_dir>}"
mkdir -p "$OUT"
IMAGE=shopping_final_0712
SQL_TABLES="SELECT table_name FROM information_schema.tables WHERE table_schema='magentodb' AND table_type='BASE TABLE' AND (
  table_name LIKE 'sales\\_order%' OR table_name LIKE 'sales\\_creditmemo%' OR table_name LIKE 'sales\\_invoice%' OR table_name LIKE 'sales\\_shipment%'
  OR table_name LIKE 'review%' OR table_name LIKE 'rating%'
  OR table_name IN ('customer_entity','customer_address_entity','customer_entity_varchar','customer_entity_int','customer_address_entity_varchar','customer_address_entity_int')
  OR table_name LIKE 'catalog\\_product\\_entity%' OR table_name LIKE 'catalog\\_category\\_entity%' OR table_name = 'catalog_category_product'
  OR table_name = 'cataloginventory_stock_item' OR table_name LIKE 'wishlist%' OR table_name = 'newsletter_subscriber'
) ORDER BY table_name"

checksums() { # <container> <file>
  local c=$1 f=$2
  tables=$(docker exec "$c" mysql -N -u magentouser -pMyPassword magentodb -e "$SQL_TABLES" 2>/dev/null | paste -sd, -)
  docker exec "$c" mysql -N -u magentouser -pMyPassword magentodb -e "CHECKSUM TABLE $tables EXTENDED" 2>/dev/null \
    | awk '{sub(/^magentodb\./, "", $1); print $1, $2}' > "$f"
}

for i in 1 2; do
  c=wa136-reset-$i
  docker rm -f "$c" >/dev/null 2>&1 || true
  s=$(date +%s)
  docker run -d --name "$c" -v "$REPO/site:/webarena-site:ro" "$IMAGE" sh /webarena-site/site-entry.sh >/dev/null
  for _ in $(seq 1 360); do
    docker exec "$c" test -f /handoff/session.json 2>/dev/null && break
    if ! docker ps --format '{{.Names}}' | grep -qx "$c"; then docker logs "$c" | tail -20; exit 3; fi
    sleep 5
  done
  docker exec "$c" test -f /handoff/session.json
  echo "start $i: store up and customer signed in after $(( $(date +%s) - s )) s"
  docker exec "$c" cat /var/log/webarena-site.log > "$OUT/site-entry-$i.log"
  checksums "$c" "$OUT/checksums-$i.txt"
  docker rm -f "$c" >/dev/null
done

python3 - "$OUT" <<'EOF'
import json, sys
from pathlib import Path
out = Path(sys.argv[1])
a = dict(l.split() for l in (out / "checksums-1.txt").read_text().splitlines() if l.strip())
b = dict(l.split() for l in (out / "checksums-2.txt").read_text().splitlines() if l.strip())
same = sorted(t for t in a if a[t] == b.get(t))
diff = sorted(t for t in set(a) | set(b) if a.get(t) != b.get(t))
report = {"tables": len(a), "identical": len(same), "different": diff}
(out / "comparison.json").write_text(json.dumps(report, indent=1) + "\n")
baseline = {"db": {"host": "127.0.0.1", "port": 3306, "user": "magentouser", "password": "MyPassword",
                   "database": "magentodb"},
            "baseline": {t: int(a[t]) for t in same if a[t] != "NULL"}}
(out / "state-baseline.json").write_text(json.dumps(baseline, indent=1) + "\n")
print(json.dumps(report))
EOF
