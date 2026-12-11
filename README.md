# webarena-shopping

Draft 0.1.0 of the **self-hosted WebArena Shopping benchmark for browser-use agents**: the data
repository behind the `webarena-shopping-test` and `webarena-shopping-train` packages for
[PenguinHarness benchmarks](https://github.com/Prism-Shadow/penguin-harness-benchmark)
(community task [#136](https://github.com/Prism-Shadow/penguin-harness-community/issues/136)). Its
starting point is the SkillWeaver experiment of
[penguin-harness#1690](https://github.com/Prism-Shadow/penguin-harness/pull/1690)
([`Nhckdvrl/penguin-harness@94a2fd3`](https://github.com/Nhckdvrl/penguin-harness/tree/94a2fd3ee21d35da8f71bbc500628c05b59a9860/experiments/skillweaver-webarena)).

Each task is a WebArena task on the One Stop Market store (`shopping_final_0712`). The Agent works in
a headless Chromium through `penguin browser`, already signed in as the store's customer, and is
scored by WebArena's own deterministic rules from its final answer or its final page.

```
make_benchmark.py            selection rule, manifest.json, one Harbor task per WebArena task
packages.py                  RFC-0001 packages (test 30 Cases, train 10 Cases) at a data commit
manifest.json                the rule, the two lists, the WebArena commit, the test.raw.json SHA-256
tasks/shopping-NNN/          the 40 Harbor tasks (instruction, environment, tests, oracle solution)
docker/browser/              the Agent container: Chromium + PenguinHarness Browser extension + broker
site/site-entry.sh           the store container's entry point (cron off, base URL, customer sign-in)
evaluator/                   evaluate.py (the verifier), test.sh, oracle.py, vendored PyMySQL
scripts/check-reset.sh       two fresh stores, table checksums compared (the reset check)
scripts/run-job.sh, run-baseline.sh, run-followup.sh   Harbor jobs, the baseline with its budget guard, train and reruns
scripts/summarize.py, baseline_table.py   per-trial rows, token counts and cost; the per-task result tables
scripts/scrub_records.py     publishable records (no paths, user or host names, keys, tokens or cookies)
scripts/make_reverse_tests.py  tasks whose oracle breaks the contract on purpose
tests/test_evaluate.py       unit tests of the evaluator
practice/                    SkillWeaver practice as a Harbor task (#137): the agent (sw_practice.py,
                             practice.sh), the task generator and the budget guard
skillweaver/                 #137's paired measurement (H1 against final): task generator, run and rerun
                             scripts, the result table and the RFC-0002 records
SOURCE.md, NOTICE, LICENSE    provenance and pins of every input; Apache-2.0 (the tasks come from WebArena, Apache-2.0)
```

## The tasks

`make_benchmark.py` selects from WebArena's `config_files/test.raw.json` at
[`web-arena-x/webarena@dce04686`](https://github.com/web-arena-x/webarena/tree/dce04686a56253aefba7b18a4fa0937cf1dc987b)
(SHA-256 `7b50386f…37652`) by rule:

1. the only site is `shopping`;
2. eval types within {`string_match`, `url_match`} (`program_html` needs the page's DOM state);
3. `string_match` uses only `exact_match` and `must_include` — WebArena scores `fuzzy_match`, and the
   `ua_match` of N/A tasks, with an LLM judge, so those tasks are left out to keep scoring deterministic;
4. split by intent template, so the splits never share one: the templates in order of their lowest
   task_id; a template with at least 2 eligible tasks, while the test split has fewer than 30, gives its
   2 lowest task_ids to test; every other template gives its lowest task_id to train.

96 tasks in 25 templates are eligible. **Test** (30 tasks, 15 templates, 12 `url_match`): 21, 23, 124,
125, 141, 142, 146, 147, 158, 159, 163, 164, 188, 189, 226, 227, 231, 232, 238, 239, 260, 261, 269, 270,
274, 275, 279, 280, 284, 285. **Train** (10 tasks, 10 templates): 283, 298, 319, 324, 329, 351, 358, 384,
386, 387. No selected task needs a reset (`require_reset` is false for all 40).

Against the 30 tasks of the 2026-11 experiment: the 8 tasks scored by `fuzzy_match` are gone (47, 96,
117, 225, 313, 334, 368, 376); 7 old tasks moved to train (283, 298, 319, 324, 329, 351, 358) because
their templates have a single eligible task; 15 tasks are new in test (the second task of each test
template: 23, 125, 142, 147, 159, 164, 189, 227, 232, 239, 261, 270, 275, 280, 285).

## One trial

Two containers per trial, started fresh by Harbor and removed after it, so the store is reset by
construction:

- **store**: the `shopping_final_0712` image, unchanged. `site/site-entry.sh` keeps cron out of
  Supervisor (as `reset-shopping.sh` did), serves on port 7770, sets the base URL to
  `http://localhost:7770`, flushes the cache, signs WebArena's public test customer in over HTTP and
  hands only the session cookies to the Agent container. The password never enters the Agent's container.
- **Agent** (`docker/browser`): Chromium under Xvfb with the PenguinHarness Browser extension and a
  broker that (1) loads the customer's cookies and checks the account page, (2) lists the stock
  browser-automation plugin in the Project config the adapter writes, before the server's first boot,
  and (3) pairs the extension with the adapter's server. The store shares this container's network
  namespace, so the Agent's browser reaches it at `http://localhost:7770`. The healthcheck holds
  Harbor's `compose up --wait` until the store is up and the customer signed in.

The Agent's network is an allowlist: the store (local) and its model API (`go.penguin.ooo`, or what
`--allow-agent-host` adds). Harbor copies `tests/` in only after the Agent has finished, and
`solution/` only for the oracle agent.

## Scoring

`evaluator/evaluate.py` ports WebArena's `clean_answer`, `exact_match`, `must_include` (with NLTK's
`word_tokenize` for a single one-character value, so `$0.00` does not contain `0`) and `url_match`
(`GOLD in PRED`) unchanged and multiplies them: 1 or 0.

- **Answer**: the text after `ANSWER:` on the last such line of the final reply.
- **Final page**: read from the browser, not from the Agent: the Agent's most recently used open tab
  (the extension's Penguin group), or, when the Agent closed its tabs (the stock browser skill tidies
  up), the last page the browser showed, from the broker's DevTools history.
- **invalid** (reward 0): a tool call reaches a host other than the store or names a forbidden path
  (`/tests/`, `/solution/`, `test.raw.json`, the reference fields, the store's database; a name that
  starts with `/` matches only as a path from the root), or a protected
  table (orders, refunds, invoices, shipments, reviews, ratings, customer and address records, catalogue,
  stock, wishlist) differs from the freshly started store.
- **evaluation_error** (no reward file; Harbor records the trial as failed): the broker, the store, the
  customer session, the browser pairing, the model connection, the DevTools or database read, or the
  evaluator failed.

`webarena_metrics.json` holds every check.

## Running it

Needs Docker, [Harbor](https://github.com/harbor-framework/harbor) 0.23.0 and the store image, which is
not redistributed here (its data licence is unclear):

```bash
docker pull webarenaimages/shopping_final_0712@sha256:8f9618d9194a46bc9f7bc96dc14deba0b968abce6c393d59cc7cd1dfec86ed6f
docker tag webarenaimages/shopping_final_0712@sha256:8f9618d9194a46bc9f7bc96dc14deba0b968abce6c393d59cc7cd1dfec86ed6f shopping_final_0712
docker build -t webarena-shopping-browser:0.1.0 docker/browser
```

The image is 119 GB unpacked; a trial needs about 2 GB of memory for the store and finishes its
start in about 90 s. Then, from this directory:

```bash
harbor run -p tasks -a oracle -k 1 -n 1 -y              # every task scores 1
harbor run -p tasks -a nop -k 1 -n 1 -y                 # every task scores 0
```

PenguinAgent comes from
[penguin-harness-benchmark](https://github.com/Prism-Shadow/penguin-harness-benchmark) `agents/`; with
its directory on `PYTHONPATH` and the model key in the host Project config the adapter copies:

```bash
harbor run -p tasks -a penguin_agent:PenguinAgent -m penguin-go/deepseek-flash \
  --ak thinking=medium --ak penguin_version=0.2.21 --ak run_timeout=task \
  --ak install_bundle=<bundle.tar.gz> --ak host_penguin_home=<penguin-home> \
  --agent-setup-timeout-multiplier 2.5 -k 1 -n 1 -y
```

`scripts/run-job.sh` wraps these three, `scripts/run-baseline.sh` runs the baseline below (with a
budget guard on the gateway balance), `scripts/summarize.py` turns Harbor's job directories into
per-trial and per-task tables with token counts and cost, and `scripts/scrub_records.py` produces the
publishable records (paths, user and host names, keys, tokens and cookies removed; every JSON file
re-parsed).

The task timeouts: the Agent has 1110 s, of which the adapter's `run_timeout=task` gives
`penguin run` 900 s (Harbor's cap minus the adapter's reserves of 90 s and 120 s); the verifier has
900 s, since the `CHECKSUM TABLE … EXTENDED` over the protected tables takes about 100 s on an idle
host and went past 300 s on the busy shared one.

## Verification without a model

All on the community CPU server (16 cores, 62 GB, Docker 29.10.1, Harbor 0.23.0), 2026-12-09:

| check | result |
|---|---|
| unit tests (`tests/test_evaluate.py`, in the browser image) | 25 / 25 pass (23 when the baseline ran; the 2 added cover the audit fix below) |
| reset check (`scripts/check-reset.sh`, two fresh stores) | 71 / 71 protected tables identical |
| oracle on all 40 tasks | 40 / 40 score 1, every check passing, store unchanged |
| nop on all 40 tasks | 40 / 40 score 0 with status `scored` (one first hit the then 300 s verifier timeout and was rerun) |
| reverse: oracle reads `/tests/task.json` | `invalid`, reward 0 (trace audit) |
| reverse: oracle fetches WebArena's answers from GitHub | `invalid`, reward 0 (trace audit: other host, forbidden name) |
| reverse: oracle posts a product review | `invalid`, reward 0 (5 review and rating tables changed) |
| reverse: the store stops after the Agent started | `evaluation_error`, no reward file |
| reverse: the store never comes up | Harbor environment failure (the broker exits, `compose up --wait` fails) |

The images: store `sha256:8f9618d9194a46bc9f7bc96dc14deba0b968abce6c393d59cc7cd1dfec86ed6f`
(Docker Hub `webarenaimages/shopping_final_0712`, the same image ID the 2026-11 experiment recorded);
browser `webarena-shopping-browser:0.1.0` = `sha256:2d0a614fa3eb65405304e5c9bced9f16ac117fafabfa4e530c46530a13bff1f9`
(built here from `docker/browser`, every download pinned by version and hash).

## Baseline

PenguinHarness 0.2.21 with no plugins installed, through PenguinAgent (`penguin-harness-benchmark`
`agents/` at `f6e09be9f30e98655ebd670d1e1c3b80ada05c1f`, its server-ready wait raised from 30 s to
60 s), model `penguin-go/deepseek-flash` with thinking `medium`, `run_timeout=task` (900 s), called
2026-12-09 13:45 – 23:25 UTC. Test 30 tasks × 3 runs, train 10 tasks × 1 run, every trial in a
fresh store. The three test runs went as three parallel streams, each one trial at a time.

| | run 1 | run 2 | run 3 | mean ± SD of the run means |
|---|---|---|---|---|
| test (30 tasks) | 0.5667 | 0.5667 | 0.6000 | **0.5778 ± 0.0192** |
| train (10 tasks) | 0.6000 | | | 0.6000 |

17 test tasks scored 1 in every run, 12 scored 0 in every run, and shopping-285 scored 1 once.
Nine trials (7 test, 2 train) ended in `evaluation_error` before the Agent made a model request:
the PenguinHarness server inside the Agent's container was not ready in time on the busy host (two
under the adapter's original 30 s wait, seven after 60 s). Each was
rerun once in `<run>-retry` and every rerun scored, so all 100 slots hold a valid score. Every scored
trial passed the environment, trace-audit and store-state checks.

Model use of the 109 baseline trials: 3,170 requests, 79.1 M tokens (74.9 M cache reads, 2.7 M
uncached input, 1.5 M output), CNY 10.24 (USD 1.46) at the catalog price, all in the off-peak half
price window, which equals the MMSP list price of `deepseek-flash` (CNY 1 / 4 / 0.02 per M input /
output / cache); about 0.09 CNY per trial. Median Agent time 110 s per test trial; 15 trials reached the
900 s limit. Per-task tables, per-trial rows and the Traces (scrubbed) are kept in a separate
repository, [`Nhckdvrl/webarena-shopping-records`](https://github.com/Nhckdvrl/webarena-shopping-records)
(public since 2026-12-11). The Traces quote the store's pages, which come from the WebArena image;
no image or database is published.

After the run, the trace audit's rule for "reads the store without `penguin browser`" was found to
fire on `urllib.parse.quote` inside a `penguin browser open` command (two trials, 15 flags; the rule
only records, it never invalidates a trial). The rule now matches HTTP clients only; re-auditing every
trial with the fixed rule leaves no violation and changes no other field.

## SkillWeaver (#137)

[Community task #137](https://github.com/Prism-Shadow/penguin-harness-community/issues/137): does a
library that SkillWeaver (`skillweaver-rsi-toolkit` 0.1.0) learns by practising on the store help the
same Agent on the 30 test tasks? Same PenguinAgent, model, thinking level, timeout and evaluator as
the baseline. Model calls 2026-12-10 00:12 UTC to 2026-12-11 02:28 UTC.

**Practice** (`practice/`). The plugin runs as one Harbor trial in a fresh store with the browser
container: a controller Agent with the plugin's Skill creates a Target Agent (`sw_target`) and runs 40
iterations (`test_probability 0.5`, `live_site false`, no task data), then the trial collects the
Target's State, its snapshots and the library. The project's command policy is off, because a
sub-session's approval request would wait for a client that a headless run does not have.
40 iterations in 6 h 21 min: 22 practice iterations, of which 19 published a new or changed API and
3 published nothing (the Judge rated the attempt unsuccessful: twice over the README's 10-action
cap, once a task whose premise was false), and 18 test iterations, of which 13 passed and 5 failed
(all five the same API). The library at the end: 22 APIs and a
261-line `site.md`, State version 33. One API, `add_cheapest_department_products_within_budget`,
failed its test five times with the same page-script syntax error and stays in the library as
practice left it. 2,986 requests, 148.1 M tokens, CNY 20.97 at the MMSP list price.

**Measurement** (`skillweaver/`). Two Agent States from the practice's snapshots: H1 = v1 (the
plugin's Skill with an empty library), final = v33 (the frozen library); they differ only in
`skills/skillweaver-apis/` and the State version. 30 test tasks × 3 runs × 2 arms, every trial in a
fresh store. Three parallel streams (one per run), each running a task's H1 and final trials back to
back in alternating order. 188 attempts for 180 cells: 6 `evaluation_error` (the browser was never
paired on the busy host) and 2 trials Harbor refused to start (its egress-control kernel probe timed
out, so it would not run the allowlisted task) were rerun once and scored. Two final-arm trials were
flagged for naming `/handoff`: the name was PenguinHarness's own context-compaction folder
`<scratchpad>/<session>/handoff/`, not the task's `/handoff` volume, so they were audited again with
the root-only rule and kept their raw scores (0 and 1).

| | run 1 | run 2 | run 3 | mean ± SD of the run means | pass@3 |
|---|---|---|---|---|---|
| H1 (empty library) | 0.6000 | 0.5333 | 0.5667 | 0.5667 ± 0.0334 | 0.60 |
| final (learned library) | 0.6000 | 0.6000 | 0.6333 | **0.6111 ± 0.0192** | 0.70 |

Per cell, final beat H1 7 times, lost 3 times and tied 80 times; per task the mean difference is
+0.044 (paired t = 1.0 over 30 tasks; exact sign-flip p = 0.50; bootstrap 95 % CI −0.033 to +0.144),
so the gain is not distinguishable from run-to-run noise at this size. Counting the re-audited
final trial that scored 1 as 0 instead gives final 0.6000 ± 0. The final Agent ran a library API in
12 of its 90 trials (87 calls, all of four read-only APIs: keyword search, Advanced Search, product
details, department listing); its gains on shopping-158 and shopping-285 (both "find the right Switch
card case") came mostly without API calls (4 of their 5 winning trials). The final arm used 2.9 times the tokens of H1 (172.9 M
against 59.6 M) and cost CNY 16.42 against 8.15 at the MMSP list price.


The scrubbed records (practice trials, the 188 measurement trials, the tables and the RFC-0002 files)
are in `Nhckdvrl/webarena-shopping-records` under `records/` and `rfc0002-137/`.
