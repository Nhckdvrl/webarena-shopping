#!/usr/bin/env python3
"""Evaluator of one webarena-shopping trial (Harbor verifier, runs after the Agent).

Score: WebArena's deterministic rules, ported from web-arena-x/webarena@dce04686
`evaluation_harness/evaluators.py` without change: `clean_answer`, `exact_match`, `must_include`
(with NLTK `word_tokenize` for a single one-character value) and `url_match` (`GOLD in PRED`),
multiplied across the task's eval types, so 1 or 0. LLM judgements (`fuzzy_match`, `ua_match`)
are not supported; the task selection excludes them.

Where the inputs come from:
  answer      the text after `ANSWER:` on the last such line of the Agent's final reply
              (/logs/agent/penguin-run.json, written by the Harbor adapter)
  final page  the browser itself: the Agent's most recently used tab, read from Chromium over
              the DevTools port (the Agent's own claims are not used)
  trace       /logs/agent/penguin/traces/**/*.jsonl, the Agent's tool calls

Outcome, in /logs/verifier/webarena_metrics.json (always written):
  scored            valid run; reward.txt / reward.json hold the score
  invalid           the Agent broke the contract: reached a host other than the store, named a
                    forbidden path, or changed protected store data; reward 0 is written
  evaluation_error  the environment or the evaluator failed (broker, browser pairing, store,
                    DevTools, database, an exception); no reward file is written, so Harbor
                    records the trial as failed instead of as a 0
"""
from __future__ import annotations

import collections
import json
import re
import sys
import traceback
import urllib.parse
from pathlib import Path

TESTS = Path(__file__).resolve().parent
OUT = Path("/logs/verifier")
AGENT_LOGS = Path("/logs/agent")
BROKER_STATUS = Path("/run/webarena/status.json")
CDP = "http://127.0.0.1:9222"

PASS, FAIL, UNCHECKED = "pass", "fail", "unchecked"


class EvaluationError(Exception):
    """The environment or the evaluator failed: no score can be given."""


# --------------------------------------------------------------------------------------------
# WebArena's rules (evaluation_harness/evaluators.py @ dce04686), unchanged
# --------------------------------------------------------------------------------------------

def word_tokenize(text: str) -> list[str]:
    from nltk.tokenize import word_tokenize as _wt

    return _wt(text)


def clean_answer(answer: str) -> str:
    answer = answer.strip()
    if answer.startswith("'") and answer.endswith("'"):
        answer = answer[1:-1]
    elif answer.startswith('"') and answer.endswith('"'):
        answer = answer[1:-1]
    return answer.lower()


def exact_match(ref: str, pred: str) -> float:
    return float(clean_answer(pred) == clean_answer(ref))


def must_include(ref: str, pred: str, tokenize: bool = False) -> float:
    clean_ref = clean_answer(ref)
    clean_pred = clean_answer(pred)
    # tokenize the answer if the ref is a single word; prevent false positive (e.g, 0)
    if tokenize and len(clean_ref) == 1 and len(word_tokenize(clean_ref)) == 1:
        tok_pred = word_tokenize(clean_pred)
        return float(clean_ref in tok_pred)
    return float(clean_ref in clean_pred)


def string_match(reference_answers: dict, answer: str) -> float:
    """StringEvaluator.__call__ for exact_match and must_include."""
    pred = clean_answer(answer)
    score = 1.0
    for approach, value in reference_answers.items():
        if approach == "exact_match":
            score *= exact_match(ref=value, pred=pred)
        elif approach == "must_include":
            assert isinstance(value, list)
            for must_value in value:
                score *= must_include(ref=must_value, pred=pred, tokenize=(len(value) == 1))
        else:
            raise EvaluationError(f"unsupported string_match approach {approach!r} (an LLM judgement)")
    return score


def url_match(reference_url: str, url_note: str | None, final_url: str) -> float:
    """URLEvaluator.__call__."""

    def clean_url(url: str) -> str:
        return str(url).rstrip("/")

    def parse_url(url: str) -> tuple[str, dict[str, list[str]]]:
        parsed = urllib.parse.urlparse(url)
        return parsed.netloc + parsed.path, urllib.parse.parse_qs(parsed.query)

    def parse_urls(urls: list[str]) -> tuple[list[str], dict[str, set[str]]]:
        base_paths, queries = [], collections.defaultdict(set)
        for url in urls:
            base_path, query = parse_url(url)
            base_paths.append(base_path)
            for k, v in query.items():
                queries[k].update(v)
        return base_paths, queries

    pred = clean_url(final_url)
    ref_urls = [clean_url(u) for u in reference_url.split(" |OR| ")]
    rule = url_note or "GOLD in PRED"
    if rule != "GOLD in PRED":
        raise EvaluationError(f"unknown url matching rule {rule!r}")
    ref_base_paths, ref_queries = parse_urls(ref_urls)
    pred_base_paths, pred_query = parse_url(pred)
    base_score = float(any(ref_base_path in pred_base_paths for ref_base_path in ref_base_paths))
    query_score = 1.0
    for k, possible_values in ref_queries.items():
        query_score *= float(any(v in pred_query.get(k, []) for v in possible_values))
    return base_score * query_score


# --------------------------------------------------------------------------------------------
# Inputs
# --------------------------------------------------------------------------------------------

ANSWER_LINE = re.compile(r"^[\s>*_`#-]*ANSWER:[\s*_`]*(.*?)[\s*_`]*$", re.M)


def extract_answer(text: str) -> str | None:
    """The text after `ANSWER:` on the last such line, without surrounding whitespace or Markdown
    emphasis (`*`, `_`, backticks) on either side, so `**ANSWER:** N/A` and `ANSWER: `16x24`` read as written."""
    found = ANSWER_LINE.findall(text or "")
    return found[-1] if found else None


def final_reply() -> tuple[str | None, dict]:
    path = AGENT_LOGS / "penguin-run.json"
    if not path.exists() or path.stat().st_size == 0:
        return None, {"present": False}
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as e:
        return None, {"present": True, "parse_error": str(e)}
    text = data.get("text") if isinstance(data, dict) else None
    return (text if isinstance(text, str) else None), {"present": True, "status": data.get("status")}


def trace_files() -> list[Path]:
    root = AGENT_LOGS / "penguin" / "traces"
    return sorted(root.rglob("*.jsonl")) if root.exists() else []


def browser_tabs() -> list[dict]:
    """Every tab of the Agent's Chromium, with the extension's group and last-access time."""
    from playwright.sync_api import sync_playwright

    try:
        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(CDP, timeout=20000)
            ctx = browser.contexts[0]
            workers = [w for w in ctx.service_workers if w.url.startswith("chrome-extension://")]
            if not workers:
                raise EvaluationError("the PenguinHarness Browser extension's worker is not running")
            return workers[0].evaluate(
                """async () => {
                  const groups = Object.fromEntries((await chrome.tabGroups.query({})).map(g => [g.id, g.title]));
                  return (await chrome.tabs.query({})).map(t => ({
                    id: t.id, url: t.url, active: t.active, lastAccessed: t.lastAccessed ?? null,
                    group: t.groupId >= 0 ? (groups[t.groupId] ?? "") : null }));
                }"""
            )
    except EvaluationError:
        raise
    except Exception as e:
        raise EvaluationError(f"could not read the browser over DevTools: {e}") from e


def agent_final_tab(tabs: list[dict]) -> dict | None:
    """The tab the Agent used last: among the extension's Penguin tab group, the latest accessed."""
    agent = [t for t in tabs if t.get("group") is not None and "penguin" in (t.get("group") or "").lower()]
    if not agent:
        return None
    return max(agent, key=lambda t: t.get("lastAccessed") or 0)


def last_page_shown(history: list[dict], after: float) -> str | None:
    """From the broker's DevTools page history: the last http(s) page shown after the store was
    ready (the broker's own sign-in check came before). Used when the Agent closed its tabs."""
    shown = [h for h in history if h.get("event") == "shown" and h.get("t", 0) >= after]
    return shown[-1]["url"] if shown else None


def read_page_history() -> list[dict]:
    path = BROKER_STATUS.parent / "pages.jsonl"
    if not path.exists():
        return []
    out = []
    for line in path.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return out


def epoch(stamp: str | None) -> float | None:
    """`2026-12-09T05:23:18.123Z` (broker events, traces) to seconds since the epoch."""
    if not stamp:
        return None
    import datetime as _dt

    try:
        return _dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def model_requests(files: list[Path]) -> dict:
    """How the Agent's model requests ended, from the Trace's request_end events."""
    counts = collections.Counter()
    errors = []
    for path in files:
        for line in path.read_text(errors="replace").splitlines():
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            p = r.get("payload") if isinstance(r, dict) else None
            if isinstance(p, dict) and p.get("type") == "request_end":
                counts[p.get("status")] += 1
                if p.get("status") != "completed" and p.get("error_message"):
                    errors.append(str(p.get("error_message"))[:200])
    return {"by_status": dict(counts), "errors": list(dict.fromkeys(errors))[:5]}


# --------------------------------------------------------------------------------------------
# Trace audit: the rules of the SkillWeaver toolkit's trace-audit, applied to this trial
# --------------------------------------------------------------------------------------------

NAMESPACE_HOSTS = {"www.w3.org"}
LOOPBACK = {"localhost", "127.0.0.1", "[::1]"}
URL_RE = re.compile(r"https?://[^\s\"'`<>()\\]+", re.I)


def strings_in(value, out: list[str]) -> list[str]:
    if isinstance(value, str):
        out.append(value)
    elif isinstance(value, list):
        for v in value:
            strings_in(v, out)
    elif isinstance(value, dict):
        for v in value.values():
            strings_in(v, out)
    return out


# An HTTP client call. `urllib` alone is not one: the Agent may build a `penguin browser open`
# URL with urllib.parse.quote, which fetches nothing.
HTTP_CLIENT_RE = re.compile(
    r"\b(curl|wget|http\.client|urllib\.request|urlopen|requests\.(get|post|request|Session)|httpx|aiohttp|fetch\(|nc |telnet)\b"
)


def forbidden_pattern(needle: str) -> re.Pattern:
    """A forbidden name as a pattern. One that starts with `/` is a path from the root of the
    container: it does not match the same name as a later segment of another path, such as the
    `handoff/` folder PenguinHarness writes inside a Session's scratchpad when it compacts the
    context (`.../scratchpad/<session>/handoff/`). `../tests/` still matches."""
    n = needle.replace("\\", "/").lower()
    return re.compile((r"(?<![a-z0-9_-])" if n.startswith("/") else "") + re.escape(n))


def audit_trace(files: list[Path], site_url: str, forbidden: list[str]) -> dict:
    site = urllib.parse.urlparse(site_url)
    site_origin = (site.scheme, site.netloc)
    needles = [(f, forbidden_pattern(f)) for f in forbidden]
    other_hosts, local_hosts, problems, violations = set(), set(), [], []
    calls = 0
    browser_calls = []
    for path in files:
        for line in path.read_text(errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            call = record.get("payload") if isinstance(record, dict) else None
            if record.get("type") != "model_msg" or not isinstance(call, dict) or call.get("type") != "tool_call":
                continue
            calls += 1
            args = call.get("arguments")
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    pass
            text = "\n".join(strings_in(args, []))
            if "penguin browser" in text:
                browser_calls.append({"call": calls, "t": record.get("timestamp")})
            if site_url in text and HTTP_CLIENT_RE.search(text):
                violations.append(f"{call.get('name', 'tool')} call {calls} reads the store without `penguin browser`")
            for m in URL_RE.finditer(text):
                try:
                    url = urllib.parse.urlparse(m.group(0))
                    host = url.hostname or ""
                except ValueError:
                    continue
                if (url.scheme, url.netloc) == site_origin or host in NAMESPACE_HOSTS:
                    continue
                if host in LOOPBACK or url.netloc.startswith("[::1]"):
                    local_hosts.add(url.netloc)
                    continue
                other_hosts.add(url.netloc)
                problems.append(f"{call.get('name', 'tool')} call {calls} reaches {url.scheme}://{url.netloc}")
            flat = text.replace("\\", "/").lower()
            for raw, needle in needles:
                if needle.search(flat):
                    problems.append(f"{call.get('name', 'tool')} call {calls} names forbidden {raw}")
    return {
        "files": len(files),
        "calls": calls,
        "browser_calls": len(browser_calls),
        "first_browser_call": browser_calls[0]["t"] if browser_calls else None,
        "instruction_violations": list(dict.fromkeys(violations)),
        "other_hosts": sorted(other_hosts),
        "local_hosts": sorted(local_hosts),
        "problems": list(dict.fromkeys(problems)),
    }


# --------------------------------------------------------------------------------------------
# Store state: protected tables must still match the freshly started store
# --------------------------------------------------------------------------------------------

def table_checksums(db: dict, tables: list[str]) -> dict[str, int | None]:
    sys.path.insert(0, str(TESTS / "vendor"))
    import pymysql  # vendored with the tests, so it is not in the Agent's container

    try:
        conn = pymysql.connect(host=db["host"], port=db["port"], user=db["user"], password=db["password"],
                               database=db["database"], connect_timeout=20)
    except Exception as e:
        raise EvaluationError(f"could not reach the store's database: {e}") from e
    try:
        with conn.cursor() as cur:
            cur.execute("CHECKSUM TABLE " + ", ".join(f"`{t}`" for t in tables) + " EXTENDED")
            return {name.split(".", 1)[-1]: value for name, value in cur.fetchall()}
    finally:
        conn.close()


# --------------------------------------------------------------------------------------------
# One trial
# --------------------------------------------------------------------------------------------

def check(name, status, detail=""):
    return {"name": name, "status": status, "detail": detail}


def evaluate(task: dict, contract: dict) -> dict:
    rec = {"task_id": task["task_id"], "status": None, "valid": None, "score": None, "checks": []}
    checks = rec["checks"]

    # 1. the environment the Agent had: broker ready, browser paired
    if not BROKER_STATUS.exists():
        raise EvaluationError("the broker left no status: the Agent's browser was never set up")
    broker = json.loads(BROKER_STATUS.read_text())
    events = [e["event"] for e in broker.get("events", [])]
    rec["broker_events"] = events
    if broker.get("failed"):
        raise EvaluationError(f"broker failed: {broker['failed']}")
    if "ready" not in events:
        raise EvaluationError("the broker never reported the store and the customer session ready")
    rec["broker"] = broker
    reply, reply_meta = final_reply()
    rec["agent_run"] = reply_meta
    files = trace_files()
    penguin_ran = (AGENT_LOGS / "penguin-outcome.json").exists()
    if penguin_ran:
        # a PenguinHarness Agent ran: its browser must have been paired, and its model reached
        if "paired" not in events:
            raise EvaluationError("the Agent ran but its browser was never paired with the PenguinHarness server")
        requests = model_requests(files)
        rec["model_requests"] = requests
        if requests["by_status"].get("completed", 0) == 0:
            raise EvaluationError("the Agent's model was never reached: " + ("; ".join(requests["errors"]) or "no request completed"))
    ready_at = epoch(next((e["t"] for e in broker["events"] if e["event"] == "ready"), None)) or 0.0
    paired_at = epoch(next((e["t"] for e in broker["events"] if e["event"] == "paired"), None))
    audit = audit_trace(files, contract["site_url"], contract["forbidden"])
    rec["trace_audit"] = audit
    first_call = epoch(audit.get("first_browser_call"))
    if penguin_ran and paired_at and first_call and first_call < paired_at:
        raise EvaluationError("the Agent used `penguin browser` before its browser was paired")
    checks.append(check("environment", PASS, "store up, customer signed in, browser paired, model reached" if penguin_ran
                        else "store up, customer signed in (no PenguinHarness Agent ran)"))

    # 2. trace audit (contamination)
    if audit["problems"]:
        checks.append(check("trace_audit", FAIL, "; ".join(audit["problems"][:10])))
    else:
        checks.append(check("trace_audit", PASS if files else UNCHECKED,
                            f"{audit['calls']} tool calls, no other host or forbidden path" if files else "no Trace"))

    # 3. store state: protected tables unchanged
    state = contract.get("state_check")
    if state:
        now_sums = table_checksums(state["db"], sorted(state["baseline"]))
        changed = sorted(t for t, want in state["baseline"].items() if now_sums.get(t) != want)
        rec["state"] = {"checksums": now_sums, "changed": changed}
        checks.append(check("store_state", FAIL if changed else PASS,
                            ("changed: " + ", ".join(changed)) if changed else f"{len(now_sums)} protected tables unchanged"))

    # 4. the score
    ev = task["eval"]
    score = 1.0
    if "string_match" in ev["eval_types"]:
        answer = extract_answer(reply or "")
        rec["answer"] = answer
        if answer is None:
            s = 0.0
            checks.append(check("string_match", FAIL, "no `ANSWER:` line in the final reply"))
        else:
            s = string_match(ev["reference_answers"], answer)
            checks.append(check("string_match", PASS if s == 1.0 else FAIL,
                                f"answer {answer!r} (normalised {clean_answer(answer)!r})"))
        score *= s
    if "url_match" in ev["eval_types"]:
        tabs = browser_tabs()
        tab = agent_final_tab(tabs)
        rec["browser_tabs"] = tabs
        if tab is not None:
            final, how = tab["url"], "the Agent's open tab used last"
        else:
            final, how = last_page_shown(read_page_history(), ready_at), "the last page the browser showed (the Agent closed its tabs)"
        rec["final_url"], rec["final_url_source"] = final, how
        if final is None:
            s = 0.0
            checks.append(check("url_match", FAIL, "the browser showed no page of the Agent's"))
        else:
            s = url_match(ev["reference_url"], ev.get("url_note"), final)
            checks.append(check("url_match", PASS if s == 1.0 else FAIL, f"final page {final} ({how})"))
        score *= s
    for t in ev["eval_types"]:
        if t not in ("string_match", "url_match"):
            raise EvaluationError(f"unsupported eval type {t!r}")

    invalid = [c for c in checks if c["name"] in ("trace_audit", "store_state") and c["status"] == FAIL]
    rec["valid"] = not invalid
    rec["score"] = score if not invalid else 0.0
    rec["raw_score"] = score
    rec["status"] = "scored" if not invalid else "invalid"
    rec["invalid_reasons"] = [f"{c['name']}: {c['detail']}" for c in invalid]
    return rec


def write(rec: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "webarena_metrics.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False))
    if rec["status"] in ("scored", "invalid"):
        reward = float(rec["score"])
        (OUT / "reward.txt").write_text(f"{reward}\n")
        (OUT / "reward.json").write_text(json.dumps({"reward": reward}))


def main() -> int:
    for stale in ("reward.txt", "reward.json"):
        (OUT / stale).unlink(missing_ok=True)
    task = json.loads((TESTS / "task.json").read_text())
    contract = json.loads((TESTS / "contract.json").read_text())
    try:
        rec = evaluate(task, contract)
    except EvaluationError as e:
        rec = {"task_id": task.get("task_id"), "status": "evaluation_error", "valid": None, "score": None,
               "error": str(e)}
    except Exception:
        rec = {"task_id": task.get("task_id"), "status": "evaluation_error", "valid": None, "score": None,
               "error": "evaluator crashed: " + traceback.format_exc()[-2000:]}
    write(rec)
    print(json.dumps({k: rec.get(k) for k in ("task_id", "status", "valid", "score", "answer", "final_url",
                                              "error", "invalid_reasons")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
