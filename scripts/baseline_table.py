#!/usr/bin/env python3
"""The baseline's result tables: each (run, task) slot takes the run's own trial, or, when that trial
ended in evaluation_error (an environment fault, not a score), the first scored trial of the same task
in `<run>-retry`. Every trial, retried or not, still counts towards tokens, cost and time.

usage: baseline_table.py <jobs_dir> --out <prefix> [--test-runs base-test-r1 ...] [--train-runs base-train-r1]
Writes <prefix>.json and <prefix>.md (per-task scores per run, per-run means, mean ± sample SD).
"""
import argparse
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from summarize import trial_row  # noqa: E402


def trials(job: Path) -> list[dict]:
    if not job.is_dir():
        return []
    rows = []
    for t in sorted(p for p in job.iterdir() if p.is_dir() and "__" in p.name):
        r = trial_row(t)
        r["job"] = job.name
        r["task"] = t.name.split("__")[0]  # also for a trial still running, before Harbor names it
        rows.append(r)
    return rows


def slots(root: Path, run: str) -> tuple[dict, list[dict]]:
    own, retry = trials(root / run), trials(root / f"{run}-retry")
    chosen = {}
    for r in own:
        chosen[r["task"]] = r
    for task, r in list(chosen.items()):
        if r["status"] == "scored":
            continue
        for x in sorted((x for x in retry if x["task"] == task), key=lambda x: x["started_at"] or ""):
            if x["status"] == "scored":
                chosen[task] = dict(x, retried_from=r["trial"])
                break
    return chosen, own + retry


def sd(xs):
    return round(statistics.stdev(xs), 4) if len(xs) > 1 else None


def split_table(root: Path, runs: list[str]) -> dict:
    per_run, all_rows = {}, []
    for run in runs:
        chosen, rows = slots(root, run)
        per_run[run] = chosen
        all_rows += rows
    tasks = sorted({t for c in per_run.values() for t in c})
    table = {}
    for t in tasks:
        scores = [per_run[r].get(t, {}).get("score") for r in runs]
        got = [s for s in scores if s is not None]
        table[t] = {"scores": scores, "mean": round(statistics.mean(got), 4) if got else None, "sd": sd(got),
                    "retried": [bool(per_run[r].get(t, {}).get("retried_from")) for r in runs]}
    run_means = {}
    for r in runs:
        got = [per_run[r][t]["score"] for t in tasks if t in per_run[r] and per_run[r][t]["score"] is not None]
        run_means[r] = {"mean": round(statistics.mean(got), 4) if got else None, "scored": len(got), "slots": len(tasks)}
    means = [v["mean"] for v in run_means.values() if v["mean"] is not None]
    errors = [{"job": x["job"], "trial": x["trial"], "error": x["error"], "agent_status": x["agent_status"]}
              for x in all_rows if x["status"] != "scored"]
    tok = {k: sum(x[k] for x in all_rows) for k in ("requests", "cache_read", "uncached_input", "output", "total_tokens")}
    secs = [x["agent_seconds"] for x in all_rows if x["agent_seconds"]]
    return {
        "runs": runs,
        "tasks": table,
        "run_means": run_means,
        "mean_of_run_means": round(statistics.mean(means), 4) if means else None,
        "sd_of_run_means": sd(means),
        "trials": len(all_rows),
        "evaluation_errors": errors,
        "agent_status": {s: sum(x["agent_status"] == s for x in all_rows) for s in sorted({str(x["agent_status"]) for x in all_rows})},
        "tokens": tok,
        "cost_cny": round(sum(x["cost_cny"] for x in all_rows), 4),
        "cost_usd": round(sum(x["cost_usd"] for x in all_rows), 4),
        "agent_seconds": {"sum": round(sum(secs), 1), "median": round(statistics.median(secs), 1) if secs else None,
                          "max": max(secs) if secs else None},
    }


def md(name: str, s: dict) -> str:
    runs = s["runs"]
    short = [r.rsplit("-", 1)[-1] for r in runs]
    lines = [f"### {name}", "", "| task | " + " | ".join(short) + " | mean | SD |", "|---|" + "---|" * (len(runs) + 2)]
    for t, v in s["tasks"].items():
        cells = []
        for score, retried in zip(v["scores"], v["retried"]):
            c = "E" if score is None else f"{score:g}"
            cells.append(c + ("*" if retried else ""))
        sdv = "–" if v["sd"] is None else f"{v['sd']:.2f}"
        mean = "–" if v["mean"] is None else f"{v['mean']:.2f}"
        lines.append(f"| {t} | " + " | ".join(cells) + f" | {mean} | {sdv} |")
    lines.append("| **run mean** | " + " | ".join(
        "–" if s["run_means"][r]["mean"] is None else f"**{s['run_means'][r]['mean']:.4f}**" for r in runs) + " | | |")
    lines += ["", "`*` the run's own trial ended in evaluation_error; the slot holds the rerun's score. `E` no scored trial.", ""]
    if s["sd_of_run_means"] is not None:
        lines.append(f"Mean over runs {s['mean_of_run_means']:.4f} ± {s['sd_of_run_means']:.4f} (sample SD of the run means).")
    elif s["mean_of_run_means"] is not None:
        lines.append(f"Mean {s['mean_of_run_means']:.4f}.")
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("jobs_dir")
    ap.add_argument("--out", required=True)
    ap.add_argument("--test-runs", nargs="+", default=["base-test-r1", "base-test-r2", "base-test-r3"])
    ap.add_argument("--train-runs", nargs="+", default=["base-train-r1"])
    a = ap.parse_args()
    root = Path(a.jobs_dir)
    out = {"test": split_table(root, a.test_runs), "train": split_table(root, a.train_runs)}
    Path(a.out + ".json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    Path(a.out + ".md").write_text(md("Test (30 tasks × 3 runs)", out["test"]) + "\n" + md("Train (10 tasks × 1 run)", out["train"]))
    for k, v in out.items():
        print(k, json.dumps({x: v[x] for x in ("run_means", "mean_of_run_means", "sd_of_run_means", "trials",
                                                "tokens", "cost_cny", "agent_seconds", "agent_status")}))
        print("  errors:", len(v["evaluation_errors"]))


if __name__ == "__main__":
    main()
