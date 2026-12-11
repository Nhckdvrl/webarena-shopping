#!/bin/bash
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
Path("/logs/verifier/practice_summary.json").write_text(json.dumps(summary, indent=1) + "\n")
Path("/logs/verifier/reward.txt").write_text("1\n" if ok else "0\n")
print(json.dumps(summary))
EOF
exit 0
