#!/usr/bin/env python3
"""Tables of #137's paired measurement (H1 against final), from the m137 Harbor jobs.

  skillweaver/measure_table.py <jobs_dir>/m137 --out <prefix>

Each (run, arm, task) cell is job m137-r<run>-<arm>-<task>; reruns of that cell are jobs with a
suffix -rerun<k>. A cell's score comes from its first attempt that is scored and not contaminated,
in order. Contaminated = the trace audit found a host other than the store or a forbidden path
(the answer could have come from somewhere other than the website); such an attempt is kept in the
ledger and rerun, at most 3 attempts in all, then the cell scores 0. A changed protected table is
the Agent breaking the read-only rule: the attempt is invalid and scores 0, it is not rerun. An
evaluation_error (an environment fault) is rerun as well.

Re-audit: benchmark 0.1.0's audit matched forbidden names as plain substrings, so `/handoff` also
matched the `handoff/` folder PenguinHarness writes inside a Session's scratchpad when it compacts
a long context. An invalid attempt whose protected tables are unchanged is audited again from its
Trace with the corrected rule (evaluator/evaluate.py, forbidden_pattern); if nothing is left, it
counts as scored with the evaluator's raw_score, and the ledger records it as "reaudited".

API invocations: shell tool calls of the Agent that run an API script of the library, as
`node .../skillweaver-apis/apis/<name>.mjs` or `cd .../skillweaver-apis/apis && node <name>.mjs`
(reading INDEX.md or a script's source does not count), per cell.

Writes <prefix>.json and <prefix>.md.
"""
import argparse
import json
import re
import statistics
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "evaluator"))
from summarize import trial_row  # noqa: E402
import evaluate as ev  # noqa: E402

# `node <dir>/<name>.mjs` or `cd <dir> && node <name>.mjs`, in a call that names skillweaver-apis
API_RE = re.compile(r"node\s+[\"']?(?:[^\s;&|\"']*/)?([a-z0-9_]+)\.mjs")
ARMS = ("h1", "final")


def api_calls(trial: Path) -> list[str]:
    names = []
    for f in sorted((trial / "agent" / "penguin" / "traces").rglob("*.jsonl")):
        for line in f.read_text(errors="replace").splitlines():
            if '"tool_call"' not in line or "skillweaver-apis" not in line:
                continue
            try:
                p = json.loads(line).get("payload") or {}
            except json.JSONDecodeError:
                continue
            if p.get("type") != "tool_call":
                continue
            args = p.get("arguments")
            text = args if isinstance(args, str) else json.dumps(args)
            names += [m for m in API_RE.findall(text.replace("\\/", "/")) if m != "skillweaver-api"]
    return names


def attempt(job: Path) -> dict | None:
    trials = [t for t in job.glob("*__*") if t.is_dir()]
    if not trials:
        return None
    t = trials[0]
    r = trial_row(t)
    m = json.loads((t / "verifier" / "webarena_metrics.json").read_text()) if (t / "verifier" / "webarena_metrics.json").exists() else {}
    audit = m.get("trace_audit") or {}
    state_changed = any(c.get("name") == "store_state" and c.get("status") == "fail" for c in m.get("checks", []))
    reaudited = None
    if r["status"] == "invalid" and not state_changed:
        task = job.name.split("-", 3)[3].split("-rerun")[0]
        contract = json.loads((REPO / "skillweaver" / "tasks" / task / "tests" / "contract.json").read_text())
        files = sorted((t / "agent" / "penguin" / "traces").rglob("*.jsonl"))
        again = ev.audit_trace(files, contract["site_url"], contract["forbidden"])
        if files and not again["problems"]:
            reaudited = {"was": audit.get("problems"), "raw_score": m.get("raw_score")}
            audit = again
            r.update({"status": "scored", "valid": True, "score": m.get("raw_score"), "invalid_reasons": ""})
    contaminated = bool(audit.get("other_hosts")) or any("forbidden" in p for p in (audit.get("problems") or []))
    # MMSP list price of deepseek-flash (CNY 1 / 4 / 0.02 per M input / output / cache read), as
    # rfc0002.py; summarize.py's catalog price is double that outside the off-peak window.
    r["cost_cny_catalog"] = r["cost_cny"]
    r["cost_cny"] = round((r["cache_read"] * 0.02 + r["uncached_input"] * 1 + r["output"] * 4) / 1e6, 6)
    r.update({"job": job.name, "trial_dir": t.name, "contaminated": contaminated, "reaudited": reaudited,
              "state_changed": state_changed,
              "api_calls": api_calls(t), "instruction_violations": len(audit.get("instruction_violations") or [])})
    return r


def select_cells(root: Path):
    """(cells, ledger, every attempt, tasks): each (run, arm, task) cell's chosen attempt."""
    cells, ledger, every = {}, [], []
    tasks = sorted({p.name.split("-", 3)[3].split("-rerun")[0] for p in root.glob("m137-r*-*-shopping-*") if p.is_dir()})
    for r in (1, 2, 3):
        for arm in ARMS:
            for task in tasks:
                base = f"m137-r{r}-{arm}-{task}"
                jobs = [root / base] + sorted((p for p in root.glob(base + "-rerun*") if p.is_dir()), key=lambda p: int(p.name.rsplit("rerun", 1)[1]))
                chosen, n = None, 0
                for job in jobs:
                    at = attempt(job) if job.is_dir() else None
                    if at is None:
                        continue
                    n += 1
                    every.append(at)
                    if at["reaudited"]:
                        ledger.append({"cell": base, "job": job.name, "status": "reaudited",
                                       "was": at["reaudited"]["was"], "raw_score": at["reaudited"]["raw_score"]})
                    if at["status"] == "invalid" and at["state_changed"]:
                        ledger.append({"cell": base, "job": job.name, "status": "invalid", "contaminated": at["contaminated"],
                                       "error": at["error"], "invalid_reasons": at["invalid_reasons"]})
                        chosen = at  # the read-only rule broken: scores 0 (the evaluator wrote 0), not rerun
                        break
                    if at["status"] != "scored" or at["contaminated"]:
                        ledger.append({"cell": base, "job": job.name, "status": at["status"],
                                       "contaminated": at["contaminated"], "error": at["error"],
                                       "invalid_reasons": at["invalid_reasons"]})
                        continue
                    chosen = at
                    break
                if chosen is None and n >= 3 and all(x["contaminated"] for x in ledger if x["cell"] == base):
                    chosen = {"score": 0.0, "note": "contaminated three times"}
                cells[(r, arm, task)] = chosen
    return cells, ledger, every, tasks


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("jobs")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    root = Path(a.jobs)
    cells, ledger, every, tasks = select_cells(root)
    per = {}
    for arm in ARMS:
        runs = []
        for r in (1, 2, 3):
            got = [cells[(r, arm, t)]["score"] for t in tasks if cells.get((r, arm, t)) and cells[(r, arm, t)].get("score") is not None]
            runs.append(round(statistics.mean(got), 4) if len(got) == len(tasks) else None)
        done = [x for x in runs if x is not None]
        per[arm] = {"runs": runs, "mean": round(statistics.mean(done), 4) if done else None,
                    "sd": round(statistics.stdev(done), 4) if len(done) > 1 else None}
    pairs = {"better": 0, "worse": 0, "same": 0}
    for r in (1, 2, 3):
        for t in tasks:
            h, f = cells.get((r, "h1", t)), cells.get((r, "final", t))
            if h and f and h.get("score") is not None and f.get("score") is not None:
                pairs["better" if f["score"] > h["score"] else "worse" if f["score"] < h["score"] else "same"] += 1
    calls = {}
    for (r, arm, t), c in cells.items():
        if arm == "final" and c and c.get("api_calls") is not None:
            calls.setdefault(t, []).append(len(c["api_calls"]))
    tok = lambda arm: {k: sum(x[k] for x in every if x["job"].split("-")[2] == arm) for k in ("requests", "cache_read", "uncached_input", "output", "total_tokens")}
    cost = lambda arm, k="cost_cny": round(sum(x[k] for x in every if x["job"].split("-")[2] == arm), 4)
    secs = lambda arm: round(sum(x["agent_seconds"] or 0 for x in every if x["job"].split("-")[2] == arm), 1)
    out = {"tasks": tasks, "per_arm": per, "paired_cells": pairs,
           "cells": {f"r{r}-{arm}-{t}": (None if c is None else {k: c.get(k) for k in ("score", "job", "status", "agent_status", "api_calls", "agent_seconds", "cost_cny", "answer", "final_url", "note", "instruction_violations", "reaudited")})
                     for (r, arm, t), c in sorted(cells.items())},
           "ledger": ledger, "attempts": len(every),
           "tokens": {arm: tok(arm) for arm in ARMS}, "cost_cny": {arm: cost(arm) for arm in ARMS},
           "cost_cny_catalog": {arm: cost(arm, "cost_cny_catalog") for arm in ARMS},
           "agent_seconds": {arm: secs(arm) for arm in ARMS},
           "api_calls_final": {t: v for t, v in sorted(calls.items())}}
    Path(a.out + ".json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    lines = ["| task | H1 r1 | H1 r2 | H1 r3 | final r1 | final r2 | final r3 | final API calls (r1/r2/r3) |", "|---|---|---|---|---|---|---|---|"]
    for t in tasks:
        row = []
        for arm in ARMS:
            for r in (1, 2, 3):
                c = cells.get((r, arm, t))
                row.append("–" if c is None or c.get("score") is None else f"{c['score']:g}")
        apis = "/".join(str(len(cells[(r, 'final', t)]["api_calls"])) if cells.get((r, "final", t)) and cells[(r, "final", t)].get("api_calls") is not None else "–" for r in (1, 2, 3))
        lines.append(f"| {t} | " + " | ".join(row) + f" | {apis} |")
    for arm in ARMS:
        lines.append(f"\n{arm}: runs {per[arm]['runs']}, mean {per[arm]['mean']} ± {per[arm]['sd']}")
    lines.append(f"\npaired cells (final vs H1): {pairs}; attempts {len(every)}; ledger entries {len(ledger)}")
    Path(a.out + ".md").write_text("\n".join(lines) + "\n")
    print(json.dumps({k: out[k] for k in ("per_arm", "paired_cells", "attempts", "cost_cny", "agent_seconds")}, indent=1))


if __name__ == "__main__":
    main()
