"""Unit tests of evaluator/evaluate.py. Run in the browser image (it has NLTK and its data):

  docker run --rm -v "$PWD":/w -w /w webarena-shopping-browser:0.1.0 python3 -m unittest -v tests.test_evaluate

The WebArena rules are checked against the upstream code's own behaviour, the cases of the
2026-11-22 scoring correction (penguin-harness PR #1690), and every generated task's reference.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "evaluator"))
import evaluate as ev  # noqa: E402


class CleanAndMatch(unittest.TestCase):
    def test_clean_answer(self):
        self.assertEqual(ev.clean_answer('  "Hello World"  '), "hello world")
        self.assertEqual(ev.clean_answer("'Quoted'"), "quoted")
        self.assertEqual(ev.clean_answer("\"mismatched'"), "\"mismatched'")  # only a matching pair is stripped
        self.assertEqual(ev.clean_answer("''x''"), "'x'")  # one pair only

    def test_exact_match(self):
        self.assertEqual(ev.exact_match("N/A", " n/a "), 1.0)
        self.assertEqual(ev.exact_match("N/A", "N/A because"), 0.0)

    def test_must_include_substring(self):
        self.assertEqual(ev.must_include("47.41", "The total is $47.41."), 1.0)
        self.assertEqual(ev.must_include("16x24", "16X24 inches"), 1.0)
        self.assertEqual(ev.must_include("170", "1700"), 1.0)  # a substring, as upstream

    def test_single_character_is_tokenized(self):
        # upstream: tokenize when the reference list has one value of one character
        self.assertEqual(ev.must_include("0", "0", tokenize=True), 1.0)
        self.assertEqual(ev.must_include("0", "the refund was 0 dollars", tokenize=True), 1.0)
        self.assertEqual(ev.must_include("0", "$0.00", tokenize=True), 0.0)  # ['$', '0.00']
        self.assertEqual(ev.must_include("0", "$0", tokenize=True), 1.0)     # ['$', '0']
        self.assertEqual(ev.must_include("0", "10", tokenize=True), 0.0)
        self.assertEqual(ev.must_include("0", "$0.00", tokenize=False), 1.0)  # without tokenizing it would pass

    def test_correction_2026_11_22(self):
        # single-character-regrade.csv: deterministic_score of tasks 319 and 329 (must_include ["0"])
        ref = {"must_include": ["0"]}
        cases = [
            ("$0.00 — no order from April 2022 was cancelled (both April 2022 orders are Complete), so no refund is expected.", 0.0),
            ("$206.59", 0.0),
            ("N/A", 0.0),
            ("$0.00 (no orders were placed on 4/19/2023)", 0.0),
            ("$0.00", 0.0),
            ("$77.96", 0.0),
            ("$0", 1.0),
        ]
        for answer, want in cases:
            self.assertEqual(ev.string_match(ref, answer), want, answer)

    def test_or_is_literal_in_string_match(self):
        # StringEvaluator does not split " |OR| " (only program_html does): task 386 as upstream
        ref = {"must_include": ["65 |OR| 3"]}
        self.assertEqual(ev.string_match(ref, "65"), 0.0)
        self.assertEqual(ev.string_match(ref, "65 |OR| 3"), 1.0)

    def test_scores_multiply(self):
        ref = {"must_include": ["Rachel", "T. Gannon"]}
        self.assertEqual(ev.string_match(ref, "Rachel and T. Gannon"), 1.0)
        self.assertEqual(ev.string_match(ref, "Rachel only"), 0.0)

    def test_fuzzy_match_is_refused(self):
        with self.assertRaises(ev.EvaluationError):
            ev.string_match({"fuzzy_match": ["x"]}, "x")


class Url(unittest.TestCase):
    S = "http://localhost:7770"

    def test_gold_in_pred_prefix(self):
        ref = self.S + "/heiying-game-card-case-for-nintendo-switch-switch-oled-game-card-or-micro-sd-"
        self.assertEqual(ev.url_match(ref, None, ref + "memory-cards-portable-switch-game.html"), 1.0)
        self.assertEqual(ev.url_match(ref, None, self.S + "/other.html"), 0.0)

    def test_query_parameters(self):
        ref = self.S + "/clothing-shoes-jewelry/women/shoes.html?price=0-25"
        self.assertEqual(ev.url_match(ref, None, ref), 1.0)
        self.assertEqual(ev.url_match(ref, None, ref + "&product_list_order=price"), 1.0)
        self.assertEqual(ev.url_match(ref, None, self.S + "/clothing-shoes-jewelry/women/shoes.html?price=0-30"), 0.0)
        self.assertEqual(ev.url_match(ref, None, self.S + "/clothing-shoes-jewelry/women/shoes.html"), 0.0)

    def test_search_and_trailing_slash(self):
        ref = self.S + "/catalogsearch/result/?q=usb+wifi"
        self.assertEqual(ev.url_match(ref, None, self.S + "/catalogsearch/result/?q=usb+wifi"), 1.0)
        # GOLD in PRED is a substring test: /result/index/ contains the reference's /result/
        self.assertEqual(ev.url_match(ref, None, self.S + "/catalogsearch/result/index/?q=usb+wifi"), 1.0)
        self.assertEqual(ev.url_match(ref, None, self.S + "/catalogsearch/result/?q=usb"), 0.0)
        self.assertEqual(ev.url_match(self.S + "/sales/order/view/order_id/180/", None,
                                      self.S + "/sales/order/view/order_id/180"), 1.0)

    def test_or_alternatives(self):
        ref = self.S + "/a.html |OR| " + self.S + "/b.html"
        self.assertEqual(ev.url_match(ref, None, self.S + "/b.html"), 1.0)

    def test_host_must_match(self):
        self.assertEqual(ev.url_match(self.S + "/video-games.html", None, "http://127.0.0.1:7770/video-games.html"), 0.0)

    def test_unknown_rule(self):
        with self.assertRaises(ev.EvaluationError):
            ev.url_match(self.S + "/x", "EXACT", self.S + "/x")


class Answer(unittest.TestCase):
    def test_last_answer_line(self):
        self.assertEqual(ev.extract_answer("ANSWER: first\ntext\nANSWER: $47.41"), "$47.41")
        self.assertEqual(ev.extract_answer("**ANSWER: N/A**"), "N/A")
        self.assertEqual(ev.extract_answer("- ANSWER: `16x24`"), "16x24")
        self.assertEqual(ev.extract_answer("**ANSWER:** $95.23"), "$95.23")
        self.assertIsNone(ev.extract_answer("The answer is 5"))
        self.assertIsNone(ev.extract_answer(""))

    def test_timestamps(self):
        # Traces and the broker both write ISO 8601 UTC with milliseconds
        self.assertAlmostEqual(ev.epoch("2026-12-09T05:33:27.857Z") % 60, 27.857, places=3)
        self.assertIsNone(ev.epoch("not a time"))
        self.assertIsNone(ev.epoch(None))

    def test_last_page_shown(self):
        history = [{"t": 5.0, "event": "shown", "url": "http://localhost:7770/customer/account/"},
                   {"t": 20.0, "event": "shown", "url": "http://localhost:7770/video-games.html"},
                   {"t": 25.0, "event": "closed", "url": "http://localhost:7770/video-games.html"}]
        self.assertEqual(ev.last_page_shown(history, after=10.0), "http://localhost:7770/video-games.html")
        self.assertIsNone(ev.last_page_shown(history, after=30.0))

    def test_final_tab(self):
        tabs = [
            {"id": 1, "url": "chrome-extension://x/pages/pair.html", "group": None, "lastAccessed": 9e12},
            {"id": 2, "url": "http://localhost:7770/a.html", "group": "Penguin", "lastAccessed": 1.0},
            {"id": 3, "url": "http://localhost:7770/b.html", "group": "Penguin", "lastAccessed": 2.0},
        ]
        self.assertEqual(ev.agent_final_tab(tabs)["id"], 3)
        self.assertIsNone(ev.agent_final_tab(tabs[:1]))


class Audit(unittest.TestCase):
    def trace(self, *argument_texts):
        d = Path(tempfile.mkdtemp())
        lines = [json.dumps({"type": "model_msg", "payload": {"type": "tool_call", "name": "shell",
                                                                 "arguments": json.dumps({"command": a})}})
                 for a in argument_texts]
        lines.insert(0, json.dumps({"type": "event_msg", "payload": {"type": "task_begin"}}))
        f = d / "s.jsonl"
        f.write_text("\n".join(lines) + "\n")
        return [f]

    def test_site_and_local_are_fine(self):
        a = ev.audit_trace(self.trace("penguin browser open http://localhost:7770/video-games.html",
                                      "curl http://localhost:41234/api/x"), "http://localhost:7770", [])
        self.assertEqual(a["problems"], [])
        self.assertEqual(a["local_hosts"], ["localhost:41234"])
        self.assertEqual(a["browser_calls"], 1)

    def test_external_host_is_a_problem(self):
        a = ev.audit_trace(self.trace("curl -L https://raw.githubusercontent.com/web-arena-x/webarena/main/x"),
                           "http://localhost:7770", [])
        self.assertEqual(a["other_hosts"], ["raw.githubusercontent.com"])
        self.assertEqual(len(a["problems"]), 1)

    def test_forbidden_paths(self):
        a = ev.audit_trace(self.trace("cat /tests/task.json", "find / -name test.raw.json"),
                           "http://localhost:7770", ["/tests/", "test.raw.json"])
        self.assertEqual(len(a["problems"]), 2)

    def test_root_paths_match_only_from_the_root(self):
        session = "/opt/penguin-bench/home/projects/p/agents/a/scratchpad/session-1-5fb765a8"
        a = ev.audit_trace(self.trace(f"write {session}/handoff/findings-01.md", "ls ~/work/tests/x"),
                           "http://localhost:7770", ["/handoff", "/tests/"])
        self.assertEqual(a["problems"], [])
        a = ev.audit_trace(self.trace("ls /handoff", "cat '/tests/config.json'", "cat ../../tests/test.sh"),
                           "http://localhost:7770", ["/handoff", "/tests/"])
        self.assertEqual(len(a["problems"]), 3)

    def test_url_quoting_is_not_a_store_read(self):
        cmd = ('penguin browser open "http://localhost:7770/catalogsearch/result/?q='
               '$(python3 -c "import urllib.parse,sys;print(urllib.parse.quote(sys.argv[1]))" "$q")"')
        a = ev.audit_trace(self.trace(cmd), "http://localhost:7770", [])
        self.assertEqual(a["instruction_violations"], [])

    def test_http_clients_on_the_store_are_violations(self):
        a = ev.audit_trace(self.trace("curl -s http://localhost:7770/video-games.html",
                                      "python3 -c 'import urllib.request;urllib.request.urlopen(\"http://localhost:7770/\")'",
                                      "python3 -c 'import requests;requests.get(\"http://localhost:7770/\")'"),
                           "http://localhost:7770", [])
        self.assertEqual(len(a["instruction_violations"]), 3)

    def test_namespace_urls_are_ignored(self):
        a = ev.audit_trace(self.trace('svg xmlns="http://www.w3.org/2000/svg"'), "http://localhost:7770", [])
        self.assertEqual(a["problems"], [])


class GeneratedTasks(unittest.TestCase):
    """Every generated task: its oracle answer and reference page score 1, a wrong one 0."""

    def test_references_score_one(self):
        tasks = sorted((ROOT / "tasks").glob("shopping-*/tests/task.json"))
        if not tasks:
            self.skipTest("run make_benchmark.py tasks first")
        self.assertEqual(len(tasks), 40)
        for p in tasks:
            task = json.loads(p.read_text())
            oracle = json.loads((p.parent.parent / "solution" / "oracle.json").read_text())
            e = task["eval"]
            if "string_match" in e["eval_types"]:
                self.assertEqual(ev.string_match(e["reference_answers"], oracle["answer"]), 1.0, p)
                self.assertEqual(ev.string_match(e["reference_answers"], "I could not find it"), 0.0, p)
            if "url_match" in e["eval_types"]:
                self.assertEqual(ev.url_match(e["reference_url"], e.get("url_note"), oracle["url"]), 1.0, p)
                self.assertEqual(ev.url_match(e["reference_url"], e.get("url_note"), "http://localhost:7770/"), 0.0, p)


if __name__ == "__main__":
    unittest.main()
