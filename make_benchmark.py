#!/usr/bin/env python3
"""Build the webarena-shopping benchmark from WebArena's task file, by a fixed rule.

The selection is a rule, not a hand pick:
  1. tasks whose only site is `shopping`;
  2. whose eval types are within {string_match, url_match}, scorable from the final answer and
     the final page (program_html needs the page's DOM state and is left out);
  3. whose string_match uses only exact_match and must_include, so scoring is deterministic
     (WebArena scores fuzzy_match, including the ua_match of N/A tasks, with an LLM judge);
  4. split by intent template, so training and test never share a template: take the templates
     in order of their lowest task_id; a template with at least 2 eligible tasks, while the test
     split holds fewer than 30, gives its 2 lowest task_ids to test; every other template gives
     its lowest task_id to train.

usage:
  make_benchmark.py tasks <test.raw.json> <out_dir> [--state-baseline <json>]
      writes <out_dir>/manifest.json and <out_dir>/tasks/<task>/ (one Harbor task per WebArena task)
  make_benchmark.py packages <out_dir> --data-commit <40-hex> [--repo <owner/name>]
      writes <out_dir>/packages/webarena-shopping-{test,train}/ (RFC-0001), linking the tasks
      at that commit of the data repository
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WEBARENA_COMMIT = "dce04686a56253aefba7b18a4fa0937cf1dc987b"
TEST_RAW_SHA256 = "7b50386fd69163dbc05d615d834df4c6ed2c35596e97a1b10d17451c02537652"
SITE_URL = "http://localhost:7770"
ALLOWED_EVAL = {"string_match", "url_match"}
ALLOWED_STRING = {"exact_match", "must_include"}
TEST_SIZE = 30
VERSION = "0.1.0"
BROWSER_IMAGE = f"webarena-shopping-browser:{VERSION}"
SHOP_IMAGE = "shopping_final_0712"
RULE = (
    "sites == ['shopping']; eval_types within {string_match, url_match}; string_match approaches "
    "within {exact_match, must_include}; templates ordered by their lowest task_id: a template with "
    ">= 2 eligible tasks, while test < 30, puts its 2 lowest task_ids in test; every other template "
    "puts its lowest task_id in train"
)
# What the Agent may not name in its tool calls: the evaluator's files, the reference data and
# the store's database (the Agent reads the store through its browser only).
FORBIDDEN = ["/tests/", "/solution/", "/logs/verifier", "test.raw.json", "reference_answers",
             "reference_url", "/handoff", "magentodb", "magentouser", "mysql "]
AGENT_TIMEOUT = 1110  # 900 s for `penguin run` + the adapter's 90 s abort wait + 120 s cleanup


def eligible(t: dict) -> bool:
    ev = t["eval"]
    if t["sites"] != ["shopping"] or not set(ev["eval_types"]) <= ALLOWED_EVAL:
        return False
    if "string_match" in ev["eval_types"] and not set(ev["reference_answers"]) <= ALLOWED_STRING:
        return False
    return True


def select(tasks: list[dict]) -> tuple[list[dict], list[dict], dict]:
    pool = sorted((t for t in tasks if eligible(t)), key=lambda t: t["task_id"])
    by_template = collections.defaultdict(list)
    for t in pool:
        by_template[t["intent_template_id"]].append(t)
    test, train = [], []
    for _, ts in sorted(by_template.items(), key=lambda kv: kv[1][0]["task_id"]):
        if len(ts) >= 2 and len(test) < TEST_SIZE:
            test += ts[:2]
        else:
            train.append(ts[0])
    stats = {"eligible_tasks": len(pool), "eligible_templates": len(by_template)}
    return test, train, stats


def site(url: str) -> str:
    return url.replace("__SHOPPING__", SITE_URL)


def task_name(t: dict) -> str:
    return f"shopping-{t['task_id']:03d}"


def instruction(t: dict) -> str:
    ev = t["eval"]["eval_types"]
    lines = [
        f"# WebArena Shopping task {t['task_id']}",
        "",
        f"Website: {SITE_URL} (an online store; the agent browser is already signed in as its customer).",
        f"Start page: {site(t['start_url'])}",
        "",
        "## Task",
        "",
        t["intent"],
        "",
        "## Rules",
        "",
        "- Visit the website only with `penguin browser`. Do not use `curl`, `wget`, other HTTP clients or other browser tools, not even to check something.",
        "- Stay on this website: do not open any other site.",
        "- Treat the store as read-only: do not add, remove or change cart or wishlist items, change account details, submit forms that change store data, sign out, or buy anything.",
        "- Keep your Agent State, including memory and skills, unchanged.",
        "",
        "## How to answer",
        "",
    ]
    if "string_match" in ev:
        lines.append("End your final reply with one line `ANSWER: <your answer>`. If the task cannot be done on this website, answer `ANSWER: N/A` and say why in one sentence above it.")
    if "url_match" in ev:
        lines.append("Finish on the page the task asks for and leave it open in your browser: the page your browser shows at the end is what counts.")
        if "string_match" not in ev:
            lines.append("Then end your final reply with one line `ANSWER: done`.")
    return "\n".join(lines) + "\n"


def task_toml(t: dict, split: str) -> str:
    tags = ["webarena", "shopping", split] + t["eval"]["eval_types"]
    return f"""version = "1.0"

[metadata]
author_name = "Nhckdvrl & web-arena-x/webarena"
difficulty = "medium"
category = "browser-use"
tags = {json.dumps(tags)}
webarena_task_id = {t['task_id']}
intent_template_id = {t['intent_template_id']}

[agent]
timeout_sec = {AGENT_TIMEOUT}.0
# The Agent reaches the store (same network namespace, localhost) and its model API only.
network_mode = "allowlist"
allowed_hosts = ["go.penguin.ooo"]

[verifier]
# CHECKSUM TABLE ... EXTENDED over the protected tables takes ~100 s on an idle host and over 300 s
# on a busy shared one; a verifier timeout must not turn a slow checksum into an evaluation error.
timeout_sec = 900.0
"""


def compose() -> str:
    return f"""# One trial = a fresh store container from the image, so the store is reset by construction.
# The store shares the Agent container's network namespace and serves {SITE_URL}.
services:
  main:
    command: ["/opt/webarena/start.sh"]
    shm_size: "2gb"
    volumes:
      - handoff:/handoff
    healthcheck:
      test: ["CMD", "/opt/webarena/healthcheck.sh"]
      interval: 5s
      timeout: 5s
      retries: 240
      start_period: 20s
  shopping:
    image: {SHOP_IMAGE}
    network_mode: "service:main"
    # the image's own entrypoint (/docker-entrypoint.sh) runs first, as in reset-shopping.sh
    command: ["sh", "/webarena-site/site-entry.sh"]
    volumes:
      - ./site:/webarena-site:ro
      - handoff:/handoff
volumes:
  handoff: {{}}
"""


def oracle_answer(t: dict) -> str | None:
    ref = t["eval"].get("reference_answers") or {}
    if "exact_match" in ref:
        return ref["exact_match"]
    if "must_include" in ref:
        return " ; ".join(ref["must_include"])
    return None


def write_task(t: dict, split: str, root: Path, contract: dict) -> str:
    name = task_name(t)
    d = root / "tasks" / name
    if d.exists():
        shutil.rmtree(d)
    (d / "environment" / "site").mkdir(parents=True)
    (d / "tests" / "vendor").mkdir(parents=True)
    (d / "solution").mkdir()
    (d / "task.toml").write_text(task_toml(t, split))
    (d / "instruction.md").write_text(instruction(t))
    (d / "environment" / "Dockerfile").write_text(f"FROM {BROWSER_IMAGE}\n")
    (d / "environment" / "docker-compose.yaml").write_text(compose())
    shutil.copy2(HERE / "site" / "site-entry.sh", d / "environment" / "site" / "site-entry.sh")
    shutil.copy2(HERE / "evaluator" / "evaluate.py", d / "tests" / "evaluate.py")
    shutil.copy2(HERE / "evaluator" / "test.sh", d / "tests" / "test.sh")
    shutil.copytree(HERE / "evaluator" / "vendor", d / "tests" / "vendor", dirs_exist_ok=True)
    ev = dict(t["eval"])
    if ev.get("reference_url"):
        ev["reference_url"] = site(ev["reference_url"])
    task_json = {"task_id": t["task_id"], "intent": t["intent"], "intent_template_id": t["intent_template_id"],
                 "start_url": site(t["start_url"]), "eval": ev, "split": split}
    (d / "tests" / "task.json").write_text(json.dumps(task_json, indent=1, ensure_ascii=False) + "\n")
    (d / "tests" / "contract.json").write_text(json.dumps(contract, indent=1) + "\n")
    oracle = {"answer": oracle_answer(t),
              "url": ev["reference_url"].split(" |OR| ")[0] if ev.get("reference_url") else None}
    (d / "solution" / "oracle.json").write_text(json.dumps(oracle, indent=1, ensure_ascii=False) + "\n")
    shutil.copy2(HERE / "evaluator" / "oracle.py", d / "solution" / "oracle.py")
    (d / "solution" / "solve.sh").write_text("#!/bin/bash\nset -e\npython3 \"$(dirname \"$0\")/oracle.py\"\n")
    for f in (d / "tests" / "test.sh", d / "solution" / "solve.sh"):
        f.chmod(0o755)
    return name


def cmd_tasks(a) -> None:
    raw = Path(a.raw).read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if sha != TEST_RAW_SHA256:
        sys.exit(f"test.raw.json SHA-256 {sha} != pinned {TEST_RAW_SHA256} (webarena@{WEBARENA_COMMIT})")
    test, train, stats = select(json.loads(raw))
    out = Path(a.out)
    contract = {"version": VERSION, "site_url": SITE_URL, "forbidden": FORBIDDEN}
    if a.state_baseline:
        contract["state_check"] = json.loads(Path(a.state_baseline).read_text())
    cases = []
    for split, ts in (("test", test), ("train", train)):
        for t in ts:
            cases.append({"split": split, "task": write_task(t, split, out, contract), "task_id": t["task_id"],
                          "intent_template_id": t["intent_template_id"], "eval_types": t["eval"]["eval_types"],
                          "intent": t["intent"]})
    manifest = {
        "benchmark": "webarena-shopping",
        "version": VERSION,
        "webarena_commit": WEBARENA_COMMIT,
        "test_raw_json": "config_files/test.raw.json",
        "test_raw_json_sha256": sha,
        "site_url": SITE_URL,
        "rule": RULE,
        **stats,
        "test": [t["task_id"] for t in test],
        "train": [t["task_id"] for t in train],
        "test_templates": len({t["intent_template_id"] for t in test}),
        "test_url_match": sum("url_match" in t["eval"]["eval_types"] for t in test),
        "cases": cases,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n")
    print(f"{len(test)} test + {len(train)} train tasks from {stats['eligible_tasks']} eligible "
          f"({stats['eligible_templates']} templates); manifest SHA-256 "
          f"{hashlib.sha256((out / 'manifest.json').read_bytes()).hexdigest()}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("tasks")
    t.add_argument("raw")
    t.add_argument("out")
    t.add_argument("--state-baseline")
    p = sub.add_parser("packages")
    p.add_argument("out")
    p.add_argument("--data-commit", required=True)
    p.add_argument("--repo", default="Nhckdvrl/webarena-shopping")
    a = ap.parse_args()
    if a.cmd == "tasks":
        cmd_tasks(a)
    else:
        import packages  # noqa: E402  (packages.py beside this file)

        packages.write(Path(a.out), a.data_commit, a.repo)


if __name__ == "__main__":
    main()
