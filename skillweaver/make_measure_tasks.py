#!/usr/bin/env python3
"""Write the 30 test tasks as #137 measures them: each benchmark task unchanged (instruction,
tests, evaluator, compose file, timeouts) except its Agent image, which puts the Node that the
adapter installs on PATH. SkillWeaver's learned APIs are called as `node <library>/apis/<name>.mjs`,
as in a normal PenguinHarness install; the benchmark image keeps the adapter's Node off PATH. Both
H1 and final run on these tasks, so the two arms differ only in their Agent State.

  skillweaver/make_measure_tasks.py <out_dir>        (writes <out_dir>/shopping-NNN/, 30 tasks)
"""
import json
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DOCKERFILE = """FROM webarena-shopping-browser:0.1.0
# SkillWeaver's APIs run as `node ...`: the Node the adapter installs, on PATH for H1 and final alike.
ENV PATH=/opt/penguin-bench/node/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
"""


def main() -> None:
    out = Path(sys.argv[1])
    manifest = json.loads((REPO / "manifest.json").read_text())
    tests = [c["task"] for c in manifest["cases"] if c["split"] == "test"]
    assert len(tests) == 30, len(tests)
    for name in tests:
        dst = out / name
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(REPO / "tasks" / name, dst)
        (dst / "environment" / "Dockerfile").write_text(DOCKERFILE)
    print(f"{len(tests)} tasks in {out}")


if __name__ == "__main__":
    main()
