#!/usr/bin/env python3
"""Summarise Harbor jobs of webarena-shopping: one row per trial, then per task and overall.

usage: summarize.py <jobs_dir> [<job_name> ...] [--out <prefix>]
Writes <prefix>.csv (trials) and <prefix>.json (per task: runs, mean, sample sd; totals). Cost is the
catalog price of `penguin-go/deepseek-flash` in PenguinHarness 0.2.21 (CNY per million tokens: cache
read 0.04, uncached input 2, output 8; half price outside 09-12 and 14-18 Beijing time on weekdays),
applied per trial at its start time; the gateway balance is the authority for what was billed.
"""
import argparse
import csv
import datetime as dt
import json
import statistics
from pathlib import Path

PRICE = {"cache_read": 0.04, "cache_write": 2.0, "output": 8.0}  # CNY per 1M tokens
CNY_PER_USD = 7.0


def off_peak(ts: float) -> bool:
    local = dt.datetime.fromtimestamp(ts, dt.timezone(dt.timedelta(hours=8)))
    if local.isoweekday() > 5:
        return True
    h = local.hour + local.minute / 60
    return not (9 <= h < 12 or 14 <= h < 18)


def load(p: Path):
    try:
        return json.loads(p.read_text())
    except (OSError, json.JSONDecodeError):
        return None


def trial_row(t: Path) -> dict:
    result = load(t / "result.json") or {}
    metrics = load(t / "verifier" / "webarena_metrics.json") or {}
    cost = load(t / "agent" / "penguin-cost-by-model.json") or {}
    outcome = load(t / "agent" / "penguin-outcome.json") or {}
    usage = {"cache_read": 0, "cache_write": 0, "output": 0, "requests": 0}
    for g in cost.get("groups", []):
        usage["cache_read"] += g.get("cacheRead") or 0
        usage["cache_write"] += g.get("cacheWrite") or 0
        usage["output"] += g.get("output") or 0
        usage["requests"] += g.get("requests") or 0
    start_ms = outcome.get("started_at_ms")
    cny = sum(usage[k] * PRICE[k] for k in PRICE) / 1e6
    if start_ms and off_peak(start_ms / 1000):
        cny *= 0.5
    rewards = (result.get("verifier_result") or {}).get("rewards") or {}
    exc = result.get("exception_info") or {}
    return {
        "trial": t.name,
        "task": result.get("task_name") or metrics.get("task_id"),
        "webarena_task_id": metrics.get("task_id"),
        "status": metrics.get("status") or ("environment_error" if exc else "no_verifier_output"),
        "valid": metrics.get("valid"),
        "score": rewards.get("reward"),
        "error": (metrics.get("error") or exc.get("exception_message") or "")[:300],
        "invalid_reasons": "; ".join(metrics.get("invalid_reasons") or [])[:300],
        "instruction_violations": len(((metrics.get("trace_audit") or {}).get("instruction_violations")) or []),
        "answer": metrics.get("answer"),
        "final_url": metrics.get("final_url"),
        "agent_status": outcome.get("status"),
        "agent_seconds": round((outcome["finished_at_ms"] - start_ms) / 1000, 1) if start_ms and outcome.get("finished_at_ms") else None,
        "requests": usage["requests"],
        "cache_read": usage["cache_read"],
        "uncached_input": usage["cache_write"],
        "output": usage["output"],
        "total_tokens": usage["cache_read"] + usage["cache_write"] + usage["output"],
        "cost_cny": round(cny, 6),
        "cost_usd": round(cny / CNY_PER_USD, 6),
        "started_at": dt.datetime.fromtimestamp(start_ms / 1000, dt.timezone.utc).isoformat() if start_ms else None,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("jobs_dir")
    ap.add_argument("jobs", nargs="*")
    ap.add_argument("--out", default="summary")
    a = ap.parse_args()
    root = Path(a.jobs_dir)
    jobs = [root / j for j in a.jobs] if a.jobs else sorted(p for p in root.iterdir() if p.is_dir())
    rows = []
    for job in jobs:
        for t in sorted(p for p in job.iterdir() if p.is_dir() and "__" in p.name):
            r = trial_row(t)
            r["job"] = job.name
            rows.append(r)
    if not rows:
        raise SystemExit("no trials found")
    fields = ["job"] + [k for k in rows[0] if k != "job"]
    with open(a.out + ".csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    per_task = {}
    for r in rows:
        per_task.setdefault(r["task"], []).append(r)
    tasks = {}
    for task, rs in sorted(per_task.items()):
        scored = [r["score"] for r in rs if r["score"] is not None]
        tasks[task] = {
            "runs": [r["score"] for r in rs],
            "statuses": [r["status"] for r in rs],
            "mean": round(statistics.mean(scored), 4) if scored else None,
            "sd": round(statistics.stdev(scored), 4) if len(scored) > 1 else None,
        }
    means = [v["mean"] for v in tasks.values() if v["mean"] is not None]
    by_job = {}
    for r in rows:
        by_job.setdefault(r["job"], []).append(r["score"] if r["score"] is not None else None)
    summary = {
        "trials": len(rows),
        "statuses": {s: sum(r["status"] == s for r in rows) for s in sorted({r["status"] for r in rows})},
        "score_mean_of_task_means": round(statistics.mean(means), 4) if means else None,
        "per_job_mean": {j: round(statistics.mean([x for x in v if x is not None]), 4) if any(x is not None for x in v) else None
                         for j, v in by_job.items()},
        "tokens": {k: sum(r[k] for r in rows) for k in ("requests", "cache_read", "uncached_input", "output", "total_tokens")},
        "cost_cny": round(sum(r["cost_cny"] for r in rows), 4),
        "cost_usd": round(sum(r["cost_usd"] for r in rows), 4),
        "agent_seconds": round(sum(r["agent_seconds"] or 0 for r in rows), 1),
        "tasks": tasks,
    }
    Path(a.out + ".json").write_text(json.dumps(summary, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps({k: v for k, v in summary.items() if k != "tasks"}, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
