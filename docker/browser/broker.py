#!/usr/bin/env python3
"""Broker of the webarena-shopping Agent container.

Runs for the whole trial, started by start.sh before Harbor's setup phase:

  1. starts Chromium (under Xvfb) with the PenguinHarness Browser extension and a DevTools
     port on 127.0.0.1:9222 (the evaluator reads the final page from it);
  2. waits for the store, signs the browser in as the WebArena customer with the session
     cookies the store container left in /handoff (the password never reaches this container),
     checks the account page, and marks the container ready (healthcheck.sh, which Harbor's
     `compose up --wait` waits for);
  3. when the Harbor adapter has written the Project config (setup phase), lists the
     browser-automation plugin in it before the server's first boot: the npm build of
     PenguinHarness does not preinstall it as the desktop app does, and without it
     `penguin browser` is off;
  4. when the adapter's server is up (agent phase), signs in as its seeded admin, mints a
     pairing code and submits it on the extension's pair page, so `penguin browser` drives this
     Chromium.

Everything it does is logged to /var/log/webarena/broker.log and summarised in
/run/webarena/status.json.
"""
import json
import os
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

SITE = os.environ.get("WEBARENA_SITE_URL", "http://localhost:7770").rstrip("/")
NEED_LOGIN = os.environ.get("WEBARENA_LOGIN", "1") == "1"
SITE_TIMEOUT = float(os.environ.get("WEBARENA_SITE_TIMEOUT", "900"))
ADMIN_PASSWORD = os.environ.get("PENGUIN_SEED_ADMIN_PASSWORD", "")
EXTENSION_DIR = "/opt/webarena/extension"
EXTENSION_ID = "dodgfhpcbmkjfcbgnoidablfgjjhhmgp"
PROFILE = "/root/.webarena-chrome"
RUN = Path("/run/webarena")
HANDOFF = Path("/handoff/session.json")
DATA_ROOT = Path("/opt/penguin-bench/home")
PROJECT_CONFIG = DATA_ROOT / "projects" / "default_project" / ".project_config.toml"
SERVER_LOCK = DATA_ROOT / "server.lock"
PLUGIN = "@penguinharness/browser-automation"

status = {"site_url": SITE, "events": []}


def now():
    """ISO 8601 UTC with milliseconds, the format of PenguinHarness Traces (2026-12-09T05:33:27.857Z)."""
    t = time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + f".{int(t % 1 * 1000):03d}Z"


def record(event, **fields):
    entry = {"t": now(), "event": event, **fields}
    status["events"].append(entry)
    print(json.dumps(entry), flush=True)
    tmp = RUN / "status.json.tmp"
    tmp.write_text(json.dumps(status, indent=1))
    tmp.replace(RUN / "status.json")


def fail(reason):
    status["failed"] = reason
    record("failed", reason=reason)
    (RUN / "failed").write_text(reason + "\n")


def http_status(url, timeout=10):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return None


def wait_for_site():
    deadline = time.time() + SITE_TIMEOUT
    while time.time() < deadline:
        if http_status(SITE + "/") == 200:
            record("site_up")
            return True
        time.sleep(2)
    return False


def sign_in_customer(ctx):
    """Load the session the store container created, then prove it on the account page."""
    deadline = time.time() + SITE_TIMEOUT
    while not HANDOFF.exists():
        if time.time() > deadline:
            return "the store container left no customer session in /handoff"
        time.sleep(1)
    time.sleep(0.5)
    cookies = json.loads(HANDOFF.read_text())
    HANDOFF.unlink()
    ctx.add_cookies(cookies)
    page = ctx.new_page()
    try:
        page.goto(SITE + "/customer/account/", wait_until="domcontentloaded", timeout=120000)
        url = page.url.rstrip("/")
        text = page.inner_text("body")[:20000]
    finally:
        page.close()
    signed_in = url.endswith("/customer/account") and "My Account" in text
    record("customer_session", cookies=sorted(c["name"] for c in cookies), final_url=url,
           signed_in=signed_in)
    return None if signed_in else f"the account page did not show a signed-in customer ({url})"


def list_plugin_once():
    """Append the browser plugin to the Project's [plugins] table, once, before the first boot."""
    text = PROJECT_CONFIG.read_text()
    if PLUGIN in text:
        return
    line = f'"{PLUGIN}" = "*"\n'
    if "\n[plugins]\n" in "\n" + text:
        text = text.replace("[plugins]\n", "[plugins]\n" + line, 1)
        PROJECT_CONFIG.write_text(text)
    else:
        with PROJECT_CONFIG.open("a") as f:
            f.write(("" if text.endswith("\n") else "\n") + "\n[plugins]\n" + line)
    record("plugin_listed", server_running=SERVER_LOCK.exists())


def read_lock():
    try:
        data = json.loads(SERVER_LOCK.read_text())
        return data if data.get("port") else None
    except (OSError, json.JSONDecodeError):
        return None


def pair(ctx, lock):
    origin = f"http://localhost:{lock['port']}"
    req = ctx.request
    deadline = time.time() + 120
    last = None
    while True:
        try:
            r = req.post(f"{origin}/api/auth/login", data={"userId": "admin", "password": ADMIN_PASSWORD})
            if r.ok:
                break
            last = f"HTTP {r.status}"
        except Exception as e:  # the server wrote server.lock but does not listen yet
            last = str(e).splitlines()[0][:200]
        if time.time() > deadline:
            raise RuntimeError(f"admin sign-in failed: {last}")
        time.sleep(0.25)
    r = req.post(f"{origin}/api/builtin-browser/extension/pairings", headers={"origin": origin})
    if not r.ok:
        raise RuntimeError(f"pairing code refused: HTTP {r.status} {r.text()[:200]}")
    code = r.json()["code"]
    page = ctx.new_page()
    try:
        page.goto(f"chrome-extension://{EXTENSION_ID}/pages/pair.html")
        page.fill("#server-url", origin)
        page.fill("#code", code)
        page.click("#connect")
        page.wait_for_selector('li[data-status="connected"]', timeout=30000)
    finally:
        page.close()
    record("paired", server=origin, server_pid=lock.get("pid"))


class PageHistory:
    """Every http(s) page target Chromium has, polled over DevTools' /json/list, appended to
    /run/webarena/pages.jsonl on each change: the browser's own record of which pages were shown,
    used by the evaluator when the Agent closed its tabs before it finished."""

    def __init__(self):
        self.path = RUN / "pages.jsonl"
        self.known = {}

    def poll(self):
        try:
            with urllib.request.urlopen("http://127.0.0.1:9222/json/list", timeout=2) as r:
                targets = json.load(r)
        except Exception:
            return
        seen = {}
        for t in targets:
            if t.get("type") == "page" and str(t.get("url", "")).startswith(("http://", "https://")):
                seen[t["id"]] = t["url"]
        lines = []
        for tid, url in seen.items():
            if self.known.get(tid) != url:
                lines.append({"t": time.time(), "id": tid, "url": url, "event": "shown"})
        for tid in set(self.known) - set(seen):
            lines.append({"t": time.time(), "id": tid, "url": self.known[tid], "event": "closed"})
        self.known = seen
        if lines:
            with self.path.open("a") as f:
                for line in lines:
                    f.write(json.dumps(line) + "\n")


def main():
    RUN.mkdir(parents=True, exist_ok=True)
    record("start", login=NEED_LOGIN)
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            PROFILE,
            headless=False,
            viewport=None,
            args=[
                f"--disable-extensions-except={EXTENSION_DIR}",
                f"--load-extension={EXTENSION_DIR}",
                "--silent-debugger-extension-api",
                "--remote-debugging-address=127.0.0.1",
                "--remote-debugging-port=9222",
                "--no-first-run",
                "--no-default-browser-check",
                "--window-size=1280,900",
            ],
        )
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        ext_id = worker.url.split("/")[2]
        record("chromium_started", version=ctx.browser.version if ctx.browser else None, extension_id=ext_id)
        if ext_id != EXTENSION_ID:
            return fail(f"unexpected extension id {ext_id}")
        if not wait_for_site():
            return fail(f"the store at {SITE} did not answer within {SITE_TIMEOUT:.0f} s")
        if NEED_LOGIN:
            problem = sign_in_customer(ctx)
            if problem:
                return fail(problem)
        (RUN / "ready").write_text(now() + "\n")
        record("ready")

        listed = False
        paired_pid = None
        history = PageHistory()
        while True:
            history.poll()
            if not listed and PROJECT_CONFIG.exists():
                time.sleep(0.2)
                list_plugin_once()
                listed = True
            lock = read_lock()
            if lock and lock.get("pid") != paired_pid:
                try:
                    pair(ctx, lock)
                    paired_pid = lock.get("pid")
                except Exception as e:  # recorded; the evaluator turns it into evaluation_error
                    record("pairing_failed", error=str(e)[:500])
                    time.sleep(2)
            time.sleep(0.5)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        fail("broker crashed: " + traceback.format_exc()[-1500:])
        raise
