#!/usr/bin/env python3
"""RFC-0002 records of #137: two experiments on webarena-shopping-test, H1 (the Target with the
empty SkillWeaver library) and final (the frozen learned library), each with meta_info.yaml and
test/attempt-{1,2,3}.yaml + summary.yaml, from the m137 Harbor jobs (cells chosen exactly as
measure_table.py chooses them).

  skillweaver/rfc0002.py <jobs_dir>/m137 <out_experiments_dir> --practice <practice trial dir> \
      --date YYYYMMDD [--submit-time ISO]

Scores are the packages' rubric scale (reward x 100). Cost is the MMSP list price of deepseek-flash
on Penguin Go, the provider used (CNY per million tokens: input 1, output 4, cache 0.02), in USD at
7 CNY per USD. duration_ms of a task is the Agent's wall time; a phase's cost, duration and tokens
are those of one attempt (the 30 tasks of a run), averaged over the attempts.
"""
import argparse
import datetime as dt
import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from measure_table import select_cells  # noqa: E402

REPO = HERE.parent
CNY_PER_USD = 7.0
LEADERBOARD = "webarena-shopping"
BENCH = "webarena-shopping-test"
DATA_COMMIT = "77d4ed251cad0b3f572edb5fba36fa3b0db9acf7"
ADAPTER = "f6e09be9f30e98655ebd670d1e1c3b80ada05c1f"
PLUGIN_SHA = "af5e84e34df9680b559b11a95752c9ba240c610ac6d70e8ffa9d6b9d00e884a4"


# What each arm's test phase measures. Practice proposes its own tasks on the store and uses no
# benchmark task, so it is no train phase here (an RFC-0002 record must name benchmark tasks); its
# size and cost are given in the final arm's summary and in meta_info's harness_setting.
SUMMARY = {
    "h1": ("H1: the Target's State before practice (SkillWeaver snapshot v1): the plugin's Skill with an empty API library.",
           "H1：练习前的 Target State（SkillWeaver 快照 v1），带插件的 Skill，API 库为空。"),
    "final": ("Final: the frozen library after 40 practice iterations on a fresh store with no task data (snapshot v33: "
              "22 APIs and site notes). Practice: 2,986 requests, 148.1 M tokens, USD 3.00 at the MMSP list price.",
              "final：在新商店上、不用任何题目练习 40 轮后冻结的库（快照 v33：22 个 API 和站点笔记）。"
              "练习：2,986 次请求，1.481 亿 token，按 MMSP 标价 3.00 美元。"),
}


TRACE_BASE = "webarena-shopping-records/records/m137"
EXTRA_REFS: list = []


def y(v):
    """A YAML scalar (JSON is valid YAML for strings and numbers)."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(round(v, 4)) if isinstance(v, float) else str(v)
    return json.dumps(str(v), ensure_ascii=False)


def case_ids() -> dict:
    m = json.loads((REPO / "manifest.json").read_text())
    tests = [c for c in m["cases"] if c["split"] == "test"]
    return {c["task"]: f"CASE-{i:03d}-wa{c['task_id']}" for i, c in enumerate(tests, 1)}


def usd(row) -> float:
    return (row["cache_read"] * 0.02 + row["uncached_input"] * 1 + row["output"] * 4) / 1e6 / CNY_PER_USD


def iso_ms(ms) -> str:
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def finished_ms(jobs: Path, row) -> int | None:
    t = jobs / row["job"] / row["trial_dir"] / "agent" / "penguin-outcome.json"
    try:
        return json.loads(t.read_text()).get("finished_at_ms")
    except (OSError, ValueError):
        return None


def write_phase(out: Path, jobs: Path, cells, arm: str, tasks: list, cases: dict) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    attempt_scores, sums = [], []
    passed = {t: False for t in tasks}
    for r in (1, 2, 3):
        lines, tot = [], {"cost": 0.0, "dur": 0.0, "in": 0, "cache": 0, "out": 0}
        scores = []
        for t in tasks:
            c = cells.get((r, arm, t))
            score = 100.0 * (c.get("score") or 0.0) if c else 0.0
            scores.append(score)
            passed[t] |= score > 0
            if c and "job" in c:
                cost, dur = usd(c), (c["agent_seconds"] or 0) * 1000
                n_in, n_cache, n_out = c["cache_read"] + c["uncached_input"], c["cache_read"], c["output"]
                fin = finished_ms(jobs, c)
                err = ""
                if c.get("agent_status") in ("running", "error"):
                    err = "the Agent reached the 900 s limit"
                trace = f"{TRACE_BASE}/{c['job']}/{c['trial_dir']}/agent/penguin/traces"
            else:
                cost = dur = 0
                n_in = n_cache = n_out = 0
                fin, err, trace = None, (c or {}).get("note", "no scored attempt"), ""
            tot["cost"] += cost; tot["dur"] += dur; tot["in"] += n_in; tot["cache"] += n_cache; tot["out"] += n_out
            lines += [
                "- source:",
                f"    - benchmark_id: {y(BENCH)}",
                f"      task_id: {y(cases[t])}",
                f"  time: {y(iso_ms(fin) if fin else None)}",
                f"  score: {y(score)}",
                f"  cost: {y(round(cost, 6))}",
                f"  duration_ms: {y(round(dur, 1))}",
                f"  n_input_tokens: {n_in}",
                f"  n_cache_tokens: {n_cache}",
                f"  n_output_tokens: {n_out}",
            ] + ([f"  trace_filepath: {y(trace)}"] if trace else []) + ([f"  error_reason: {y(err)}"] if err else [])
        (out / f"attempt-{r}.yaml").write_text("\n".join(lines) + "\n")
        attempt_scores.append(statistics.mean(scores))
        sums.append(tot)
    last = max((finished_ms(jobs, c) or 0) for (r, a, t), c in cells.items() if a == arm and c and "job" in c)
    summary = {
        "time": iso_ms(last),
        "summary": SUMMARY[arm][0],
        "summary_zh": SUMMARY[arm][1],
        "score_mean": round(statistics.mean(attempt_scores), 2),
        "score_std": round(statistics.stdev(attempt_scores), 2),
        "pass@k": round(100 * sum(passed.values()) / len(tasks), 2),
        "n_attempt": 3,
        "cost": round(statistics.mean(s["cost"] for s in sums), 4),
        "duration_ms": round(statistics.mean(s["dur"] for s in sums), 1),
        "n_input_tokens": round(statistics.mean(s["in"] for s in sums)),
        "n_cache_tokens": round(statistics.mean(s["cache"] for s in sums)),
        "n_output_tokens": round(statistics.mean(s["out"] for s in sums)),
    }
    (out / "summary.yaml").write_text("".join(f"{k}: {y(v)}\n" for k, v in summary.items()))
    summary["attempts"] = [round(s, 2) for s in attempt_scores]
    return summary


def meta(exp_id: str, submit: str, algorithm: bool, state_sha: str) -> str:
    setting = {
        "adapter": f"Prism-Shadow/penguin-harness-benchmark agents/ at {ADAPTER}, run.sh server-ready wait 30 s -> 60 s",
        "harbor_version": "0.23.0",
        "model_id": "penguin-go/deepseek-flash",
        "model_snapshot_source": "Penguin Go alias deepseek-flash, named as in this repository's other experiments; the gateway and MMSP list no suffix",
        "run_timeout": "task (900 s of the 1110 s agent timeout)",
        "benchmark_data_commit": f"Nhckdvrl/webarena-shopping@{DATA_COMMIT}",
        "environment": "the benchmark's 30 test tasks with the adapter's Node on PATH (SkillWeaver APIs run as `node ...`), the same for H1 and final",
        "agent_state_tar_sha256": state_sha,
        "trial_concurrency": 3,
        "scoring": ("the benchmark's evaluator (0.1.0); an invalid attempt with unchanged store tables is "
                    "audited again with root-only matching of forbidden paths (PenguinHarness's context-"
                    "compaction folder <scratchpad>/<session>/handoff/ is not the task's /handoff volume) "
                    "and then scores its raw score; environment errors rerun, at most 3 attempts a cell"),
    }
    if algorithm:
        setting["plugin"] = f"skillweaver-rsi-toolkit 0.1.0 (sha256 {PLUGIN_SHA})"
        setting["practice"] = "40 iterations, test_probability 0.5, live_site false, a fresh store, no task data"
    lines = [f"experiment_id: {y(exp_id)}", 'status: "draft"', f"submit_time: {y(submit)}",
             'harness_name: "PenguinHarness"', 'harness_version: "0.2.21"', "harness_setting:"]
    lines += [f"  {k}: {y(v)}" for k, v in setting.items()]
    lines += ['model_name: "DeepSeek-V4.1-Flash-1017"', 'model_provider: "penguin-go"', 'thinking_level: "medium"']
    if algorithm:
        lines.append('algorithm: "skillweaver-rsi-toolkit"')
    lines += ["test_data:", f"  - {y(BENCH)}", "references:",
              '  - "https://arxiv.org/abs/2504.07079"', '  - "https://github.com/OSU-NLP-Group/SkillWeaver"',
              '  - "https://github.com/Prism-Shadow/penguin-harness-community/issues/137"']
    lines += [f"  - {y(u)}" for u in EXTRA_REFS]
    lines += ["author:", '  name: "Nhckdvrl"', '  homepage: "https://github.com/Nhckdvrl"']
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("jobs")
    ap.add_argument("out")
    ap.add_argument("--date", required=True)
    ap.add_argument("--h1-sha", required=True)
    ap.add_argument("--final-sha", required=True)
    ap.add_argument("--submit-time", default=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    ap.add_argument("--trace-base", default="webarena-shopping-records/records/m137",
                    help="prefix of trace_filepath, e.g. a records-repository URL pinned to a commit")
    ap.add_argument("--ref", action="append", default=[], help="extra reference URL for meta_info (repeatable)")
    a = ap.parse_args()
    global TRACE_BASE, EXTRA_REFS
    TRACE_BASE, EXTRA_REFS = a.trace_base.rstrip("/"), a.ref
    jobs = Path(a.jobs)
    cells, ledger, every, tasks = select_cells(jobs)
    cases = case_ids()
    res = {}
    for arm, algo, sha in (("h1", False, a.h1_sha), ("final", True, a.final_sha)):
        name = "h1-empty-library" if arm == "h1" else "skillweaver-final"
        exp = f"webarena-shopping-{name}-deepseek-flash-1017-{a.date}"
        d = Path(a.out) / LEADERBOARD / exp
        d.mkdir(parents=True, exist_ok=True)
        (d / "meta_info.yaml").write_text(meta(exp, a.submit_time, algo, sha))
        res[arm] = {"experiment_id": exp, **write_phase(d / "test", jobs, cells, arm, tasks, cases)}
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
