#!/usr/bin/env python3
"""Write the Harbor task of one SkillWeaver practice run on the webarena-shopping store.

  make_practice_task.py <iterations> <out_dir>      e.g. 2 (the dry run) or 40 (the experiment)

The environment is a benchmark task's own (tasks/shopping-021/environment: a fresh store, the
customer signed in, the browser with the PenguinHarness extension). The instruction is the request
to the controller agent: practice only, no Benchmark, so practice never sees a benchmark task. The
verifier only checks that practice produced its records (reward 1) and summarises them; it scores
nothing about the store.
"""
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SITE_URL = "http://localhost:7770"
SECONDS_PER_ITERATION = 1200  # upper bound for the agent timeout; the 2-iteration dry run took ~14 min each

INSTRUCTION = """Use the `skillweaver-rsi-toolkit` Skill with these inputs:

- test_agent_id: `create: sw_target`
- site_url: {site} (the agent browser is already signed in as the store's customer)
- live_site: false (a sandboxed WebArena store started for this run alone and discarded afterwards)
- iterations: {iterations}
- test_probability: 0.5
- benchmark_id: none (practice only: nothing is measured in this run; the library is measured
  separately afterwards)
- runtime: provider `penguin-go`, model `deepseek-flash`, thinking `medium`, for the Target and the roles

Show me the plan and wait for my go-ahead.
"""

# SkillWeaver's learned APIs are called as `node <library>/apis/<name>.mjs`, which needs `node` on
# PATH as in a normal PenguinHarness install; the adapter keeps its Node off PATH, so #137's
# environments (practice, H1 and final alike) put the Node the adapter installs there.
DOCKERFILE = """FROM webarena-shopping-browser:0.1.0
ENV PATH=/opt/penguin-bench/node/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
"""

TASK_TOML = """version = "1.0"

[metadata]
author_name = "Nhckdvrl"
category = "browser-use"
tags = ["webarena", "shopping", "skillweaver", "practice"]
practice_iterations = {iterations}

[agent]
timeout_sec = {timeout:.1f}
# The Agent reaches the store (same network namespace, localhost) and its model API only.
network_mode = "allowlist"
allowed_hosts = ["go.penguin.ooo"]

[verifier]
timeout_sec = 300.0
"""

TEST_SH = """#!/bin/bash
# Practice records check: reward 1 when practice left a Target State with the skill library and
# its snapshots; practice/summary.json lists what was produced. Nothing about the store is scored.
mkdir -p /logs/verifier
python3 - <<'EOF'
import json, tarfile
from pathlib import Path
p = Path("/logs/agent/practice")
states = sorted(p.glob("target-*-agent-state.tar.gz"))
snaps = sorted(p.glob("target-*-snapshots/*.tar.gz"))
libs = sorted(p.glob("library-*"))
apis = sorted(x.name for lib in libs for x in (lib / "apis").glob("*.mjs") if x.name != "skillweaver-api.mjs")
iters = sorted(x.name for x in p.glob("controller-scratchpad/**/iter_*") if x.is_dir())
summary = {"target_states": [s.name for s in states], "snapshots": [s.name for s in snaps],
           "libraries": [l.name for l in libs], "apis": apis, "iteration_dirs": len(iters)}
ok = bool(states) and bool(libs) and len(snaps) >= 1
Path("/logs/verifier/practice_summary.json").write_text(json.dumps(summary, indent=1) + "\\n")
Path("/logs/verifier/reward.txt").write_text("1\\n" if ok else "0\\n")
print(json.dumps(summary))
EOF
exit 0
"""


def main() -> None:
    iterations, out = int(sys.argv[1]), Path(sys.argv[2])
    task = out / f"skillweaver-practice-{iterations}"
    if task.exists():
        shutil.rmtree(task)
    shutil.copytree(REPO / "tasks" / "shopping-021" / "environment", task / "environment")
    (task / "environment" / "Dockerfile").write_text(DOCKERFILE)
    (task / "tests").mkdir(parents=True)
    (task / "instruction.md").write_text(INSTRUCTION.format(site=SITE_URL, iterations=iterations))
    (task / "task.toml").write_text(TASK_TOML.format(iterations=iterations,
                                                     timeout=1800 + SECONDS_PER_ITERATION * iterations))
    (task / "tests" / "test.sh").write_text(TEST_SH)
    (task / "tests" / "test.sh").chmod(0o755)
    print(task)


if __name__ == "__main__":
    main()
