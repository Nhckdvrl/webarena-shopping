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
scripts/make_reverse_tests.py  tasks whose oracle breaks the contract on purpose
tests/test_evaluate.py       unit tests of the evaluator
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
  (`/tests/`, `/solution/`, `test.raw.json`, the reference fields, the store's database), or a protected
  table (orders, refunds, invoices, shipments, reviews, ratings, customer and address records, catalogue,
  stock, wishlist) differs from the freshly started store.
- **evaluation_error** (no reward file; Harbor records the trial as failed): the broker, the store, the
  customer session, the browser pairing, the model connection, the DevTools or database read, or the
  evaluator failed.

`webarena_metrics.json` holds every check.
