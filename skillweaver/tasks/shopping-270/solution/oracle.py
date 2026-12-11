#!/usr/bin/env python3
"""Oracle agent for webarena-shopping (Harbor's `oracle` agent runs solution/solve.sh).

Answers from the reference: opens the reference URL in the Agent's browser, in a tab of the
extension's Penguin group as an Agent's tab would be, and writes the reference answer where the
PenguinHarness adapter writes the Agent's final reply. It checks the evaluator and the
environment end to end; it is not a measurement.
"""
import json
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
oracle = json.loads((HERE / "oracle.json").read_text())

if oracle.get("url"):
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp("http://127.0.0.1:9222")
        worker = [w for w in browser.contexts[0].service_workers if w.url.startswith("chrome-extension://")][0]
        final = worker.evaluate(
            """async (url) => {
              const tab = await chrome.tabs.create({url, active: true});
              const group = await chrome.tabs.group({tabIds: [tab.id]});
              await chrome.tabGroups.update(group, {title: "Penguin"});
              for (let i = 0; i < 600; i++) {
                const t = await chrome.tabs.get(tab.id);
                if (t.status === "complete") return t.url;
                await new Promise(r => setTimeout(r, 200));
              }
              return null;
            }""",
            oracle["url"],
        )
        print("oracle opened", final)

answer = oracle.get("answer")
text = "Answered from the reference by the oracle.\nANSWER: " + (answer if answer is not None else "done")
out = Path("/logs/agent")
out.mkdir(parents=True, exist_ok=True)
(out / "penguin-run.json").write_text(json.dumps({"status": "completed", "text": text}))
print("oracle answer written")
