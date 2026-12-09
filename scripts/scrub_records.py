#!/usr/bin/env python3
"""Copy Harbor job directories into a publishable records tree with identifying details removed.

  scrub_records.py <jobs_dir> <out_dir> <job> [<job> ...]

Every text file is rewritten:
  - the work directory and the home directory become <work> and <home>, the user name <user>,
    the host name <host> (WORK_DIR, HOME and USER, and the host name, are read at run time);
  - the literal values of the environment variables named in SCRUB_SECRET_VARS (comma separated,
    e.g. the model gateway key) become <redacted>, as do Bearer tokens, Cookie / Set-Cookie
    header values and Magento form_key values.
Every .json file must still parse afterwards and every .jsonl line too (a file that did not parse
before scrubbing either is listed under source_unparseable instead); then the whole output is
scanned again for the identifying strings and for the secrets. Any other failure exits non-zero.
Binary files are not copied.
"""
import json
import os
import re
import shutil
import socket
import sys
from pathlib import Path


def literals() -> list[tuple[str, str]]:
    pairs = []
    work = os.environ.get("WORK_DIR")
    home = os.environ.get("HOME")
    user = os.environ.get("USER")
    if work:
        pairs.append((work.rstrip("/"), "<work>"))
    if home:
        pairs.append((home.rstrip("/"), "<home>"))
    host = socket.gethostname()
    for v in {host, host.split(".")[0]}:
        if len(v) >= 4:
            pairs.append((v, "<host>"))
    for name in filter(None, os.environ.get("SCRUB_SECRET_VARS", "").split(",")):
        value = os.environ.get(name, "")
        if len(value) >= 8:
            pairs.append((value, "<redacted>"))
    pairs.sort(key=lambda p: -len(p[0]))   # longest first: the work dir before the home dir
    return pairs, user


PATTERNS = [
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}"), r"\1<redacted>"),
    (re.compile(r"((?:Set-)?Cookie:\s*)[^\n\"\\]+", re.I), r"\1<redacted>"),
    # form_key in HTML attributes (escaped or not) and in JSON objects
    (re.compile(r'(name=(?:\\*["\'])form_key(?:\\*["\'])\s+type=(?:\\*["\'])hidden(?:\\*["\'])\s+value=(?:\\*["\']))[A-Za-z0-9]+'), r"\1<redacted>"),
    (re.compile(r'(form_key(?:\\*")?\s*[:=]\s*(?:\\*")?)[A-Za-z0-9]{8,}'), r"\1<redacted>"),
    (re.compile(r'(\\*"name\\*"\s*:\s*\\*"form_key\\*".{0,80}?\\*"val(?:ue)?\\*"\s*:\s*\\*")[A-Za-z0-9]+'), r"\1<redacted>"),
]


def scrub_text(text: str, pairs, user: str | None) -> str:
    for old, new in pairs:
        text = text.replace(old, new)
    if user and len(user) >= 3:
        text = re.sub(rf"(?<![A-Za-z0-9]){re.escape(user)}(?![A-Za-z0-9])", "<user>", text)
    for rx, rep in PATTERNS:
        text = rx.sub(rep, text)
    return text


def check_parse(path: Path) -> str | None:
    try:
        if path.suffix == ".json":
            json.loads(path.read_text())
        elif path.suffix == ".jsonl":
            for n, line in enumerate(path.read_text().splitlines(), 1):
                if line.strip():
                    json.loads(line)
    except Exception as e:  # noqa: BLE001
        return f"{path}: {e}"
    return None


def main() -> None:
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    src, out, jobs = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:]
    pairs, user = literals()
    out.mkdir(parents=True, exist_ok=True)
    copied = skipped = 0
    source_bad = {}
    for job in jobs:
        for name in [job, f"{job}.log"]:
            p = src / name
            if not p.exists():
                continue
            files = [p] if p.is_file() else sorted(f for f in p.rglob("*") if f.is_file())
            for f in files:
                rel = f.relative_to(src)
                data = f.read_bytes()
                try:
                    text = data.decode("utf-8")
                except UnicodeDecodeError:
                    skipped += 1
                    continue
                dst = out / scrub_text(str(rel), pairs, user)
                if check_parse(f):
                    source_bad[str(dst)] = check_parse(f).split(": ", 1)[-1]
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text(scrub_text(text, pairs, user))
                copied += 1

    errors = [e for e in (check_parse(f) for f in out.rglob("*") if f.is_file() and str(f) not in source_bad) if e]
    leftovers = []
    needles = [old for old, _ in pairs] + ([user] if user else [])
    for f in out.rglob("*"):
        if not f.is_file():
            continue
        text = f.read_text()
        for n in needles:
            if n == user:
                if re.search(rf"(?<![A-Za-z0-9]){re.escape(n)}(?![A-Za-z0-9])", text):
                    leftovers.append(f"{f}: user name")
            elif n in text:
                leftovers.append(f"{f}: {'secret' if len(n) > 20 else 'identifier'}")
        if re.search(r"Bearer\s+(?!<redacted>)[A-Za-z0-9._~+/=-]{8,}", text):
            leftovers.append(f"{f}: Bearer token")
    print(json.dumps({"copied_files": copied, "skipped_binary": skipped,
                      "parse_errors": errors, "leftovers": leftovers,
                      "source_unparseable": {scrub_text(k, pairs, user): v for k, v in source_bad.items()}}, indent=1))
    if errors or leftovers:
        sys.exit(1)


if __name__ == "__main__":
    main()
