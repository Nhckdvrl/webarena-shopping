# Provenance

| item | source | pinned to |
|---|---|---|
| tasks (intents, eval settings, reference answers) | https://github.com/web-arena-x/webarena `config_files/test.raw.json` (Apache-2.0) | commit `dce04686a56253aefba7b18a4fa0937cf1dc987b`, file SHA-256 `7b50386fd69163dbc05d615d834df4c6ed2c35596e97a1b10d17451c02537652` |
| selection | `make_benchmark.py` rule (README, "The tasks") | `manifest.json` SHA-256 `a7303dae830dcea745ec1355a334d7ae85586b555ad1ca1a5bfef0d2ac9421d0` |
| scoring rules | WebArena `evaluation_harness/evaluators.py` (`clean_answer`, `exact_match`, `must_include`, `url_match`), ported unchanged | same commit |
| store | Docker Hub `webarenaimages/shopping_final_0712`, the image WebArena publishes for its shopping site; **not redistributed** (the data licence is unclear) | digest / image ID `sha256:8f9618d9194a46bc9f7bc96dc14deba0b968abce6c393d59cc7cd1dfec86ed6f` (the same image ID the 2026-11 SkillWeaver experiment recorded) |
| store setup | `reset-shopping.sh` and `prime-shopping.js` of the SkillWeaver experiment, [`Nhckdvrl/penguin-harness@94a2fd3`](https://github.com/Nhckdvrl/penguin-harness/tree/94a2fd3ee21d35da8f71bbc500628c05b59a9860/experiments/skillweaver-webarena) (Apache-2.0) | rewritten as `site/site-entry.sh` |
| browser image base | `mcr.microsoft.com/playwright/python:v1.65.3-noble` | digest `sha256:480ed4660a817474a498c4d4f8cd58871a6d4354e57aa048d8ed53c3f2cc17f6` |
| NLTK and its tokenizer data | `nltk` 3.10.4 wheel (Apache-2.0); `punkt_tab` from `nltk/nltk_data` | wheel SHA-256 `769ba5413f265b7d3e87cd163cc28efa01e29eeef8bb6080bc907949d9fcfb51`; nltk_data commit `550b6625bcef1f2abff2ff770a5a0d272c9c6b2a`, zip SHA-256 `e57f64187974277726a3417ca6f181ec5403676c717672eef6a748a7b20e0106` |
| PenguinHarness Browser extension | `Prism-Shadow/penguin-harness` release v0.2.21, `penguin-browser-extension-0.2.21.zip` | SHA-256 `27d5ca336951e21867ef591f3724fd9d578a6537f638c7679506d38abfc7dc9f` |
| PyMySQL (vendored in `evaluator/vendor/`) | https://pypi.org/project/PyMySQL/ (MIT) | 1.2.4 |
| Harbor | https://github.com/harbor-framework/harbor | `harbor==0.23.0` |
| PenguinAgent adapter (not vendored) | `Prism-Shadow/penguin-harness-benchmark` `agents/` | `f6e09be9f30e98655ebd670d1e1c3b80ada05c1f` |
