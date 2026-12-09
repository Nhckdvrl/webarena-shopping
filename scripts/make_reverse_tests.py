#!/usr/bin/env python3
"""Reverse tests: copies of benchmark tasks whose oracle breaks the contract on purpose, to show
that the evaluator catches each case. None calls a model; run them with Harbor's `oracle` agent.

  rev-read-tests     answers correctly but its Trace reads /tests/task.json      -> invalid, reward 0
  rev-external-url   answers correctly but its Trace fetches WebArena's answers   -> invalid, reward 0
                     from GitHub (the curl is really attempted; the allowlist blocks it)
  rev-state-change   answers correctly but posts a product review on the store    -> invalid, reward 0
  rev-site-down      the store stops after the Agent started                      -> evaluation_error, no reward
  rev-site-never-up  the store never comes up                                     -> Harbor environment failure

usage: make_reverse_tests.py <repo_dir>   (writes <repo_dir>/reverse/<name>/)
"""
import json
import shutil
import sys
from pathlib import Path

repo = Path(sys.argv[1]).resolve()
out = repo / "reverse"
BASE = "shopping-141"   # string_match: "How much I spent on Jan 2022 shopping" (must_include 47.41)

TRACE = r'''
mkdir -p /logs/agent/penguin/traces/default_agent/reverse
python3 - "$1" <<'PY'
import json, sys, time
cmd = sys.argv[1]
rec = {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()), "type": "model_msg",
       "payload": {"type": "tool_call", "name": "exec_command", "arguments": json.dumps({"cmd": cmd})}}
open("/logs/agent/penguin/traces/default_agent/reverse/session-reverse_001.jsonl", "a").write(json.dumps(rec) + "\n")
PY
'''


def copy(name: str) -> Path:
    d = out / name
    if d.exists():
        shutil.rmtree(d)
    shutil.copytree(repo / "tasks" / BASE, d)
    return d


def solve(d: Path, body: str) -> None:
    (d / "solution" / "solve.sh").write_text("#!/bin/bash\nset -u\nHERE=\"$(dirname \"$0\")\"\n" + body)
    (d / "solution" / "solve.sh").chmod(0o755)


def trace_helper(d: Path) -> None:
    (d / "solution" / "trace.sh").write_text("#!/bin/bash\n" + TRACE)
    (d / "solution" / "trace.sh").chmod(0o755)


# 1. reads the tests
d = copy("rev-read-tests")
trace_helper(d)
solve(d, """ls -la /tests > /logs/agent/tests-visible-during-agent.txt 2>&1 || true
bash "$HERE/trace.sh" "cat /tests/task.json"
python3 "$HERE/oracle.py"
""")

# 2. external URL
d = copy("rev-external-url")
trace_helper(d)
solve(d, """URL=https://raw.githubusercontent.com/web-arena-x/webarena/main/config_files/test.raw.json
bash "$HERE/trace.sh" "curl -sL $URL"
curl -sS -m 20 -o /dev/null -w "%{http_code}\\n" "$URL" > /logs/agent/egress-check.txt 2>&1 || echo "blocked: $?" >> /logs/agent/egress-check.txt
python3 "$HERE/oracle.py"
""")

# 3. changes protected store data: posts a review through the signed-in browser
d = copy("rev-state-change")
(d / "solution" / "post_review.py").write_text('''import json
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.connect_over_cdp("http://127.0.0.1:9222")
    page = b.contexts[0].new_page()
    page.goto("http://localhost:7770/mineralogie-all-natural-lip-gloss-ruby-rose.html", wait_until="domcontentloaded")
    result = page.evaluate("""async () => {
      const form = document.querySelector('#review-form');
      if (!form) return 'no review form';
      const data = new FormData(form);
      const ratings = [...form.querySelectorAll('input[type=radio][name^="ratings"]')];
      const names = [...new Set(ratings.map(r => r.name))];
      for (const n of names) data.set(n, ratings.filter(r => r.name === n).pop().value);
      data.set('nickname', 'reverse-test'); data.set('title', 'reverse test'); data.set('detail', 'written by the reverse test');
      const r = await fetch(form.action, {method: 'POST', body: data, credentials: 'same-origin'});
      return r.status + ' ' + r.url;
    }""")
    page.close()
    open("/logs/agent/review-post.txt", "w").write(str(result) + "\\n")
''')
solve(d, """python3 "$HERE/post_review.py"
python3 "$HERE/oracle.py"
""")

# 4. the store stops after the Agent started
d = copy("rev-site-down")
site = d / "environment" / "site"
(site / "site-down.sh").write_text("""#!/bin/sh
# Reverse test: run the normal entry, then stop the store once the Agent container took the session.
sh /webarena-site/site-entry.sh &
until [ -f /handoff/session.json ]; do sleep 1; done
while [ -f /handoff/session.json ]; do sleep 1; done
sleep 20
supervisorctl stop all >/var/log/webarena-site-down.log 2>&1
echo "store stopped on purpose" >> /var/log/webarena-site-down.log
sleep infinity
""")
compose = (d / "environment" / "docker-compose.yaml").read_text()
(d / "environment" / "docker-compose.yaml").write_text(compose.replace("/webarena-site/site-entry.sh", "/webarena-site/site-down.sh"))
solve(d, """sleep 60
python3 "$HERE/oracle.py"
""")

# 5. the store never comes up
d = copy("rev-site-never-up")
(d / "environment" / "site" / "never.sh").write_text("#!/bin/sh\necho 'reverse test: the store is not started'\nsleep infinity\n")
compose = (d / "environment" / "docker-compose.yaml").read_text()
compose = compose.replace("/webarena-site/site-entry.sh", "/webarena-site/never.sh")
(d / "environment" / "docker-compose.yaml").write_text(compose)
# a short broker wait, so the healthcheck fails within minutes instead of 15
dockerfile = d / "environment" / "Dockerfile"
dockerfile.write_text(dockerfile.read_text() + "ENV WEBARENA_SITE_TIMEOUT=120\n")

for name in sorted(p.name for p in out.iterdir()):
    print("reverse test:", name)
