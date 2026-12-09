# The Agent's container for webarena-shopping: headless Chromium (under Xvfb) with the
# PenguinHarness Browser extension, and the broker that pairs it with the PenguinHarness server
# the Harbor adapter starts in this container. No task data, answers or evaluator code are here:
# Harbor copies tests/ in only after the Agent has finished.
#
#   docker build -t webarena-shopping-browser:0.1.0 docker/browser
#
# Base: Microsoft's Playwright image (Ubuntu 24.04, Python 3.12, Chromium and its system
# libraries, Xvfb), pinned by digest; the Python package must match the image's browsers.
FROM mcr.microsoft.com/playwright/python:v1.65.3-noble@sha256:480ed4660a817474a498c4d4f8cd58871a6d4354e57aa048d8ed53c3f2cc17f6

ENV DEBIAN_FRONTEND=noninteractive PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    PIP_BREAK_SYSTEM_PACKAGES=1 NLTK_DATA=/usr/share/nltk_data

# Playwright for the broker; NLTK for the evaluator's word_tokenize (WebArena's must_include).
RUN python3 -m pip install --root-user-action=ignore playwright==1.65.3 \
      click==8.1.8 joblib==1.4.2 regex==2024.11.6 tqdm==4.67.1 \
 && python3 -m pip install --root-user-action=ignore --no-deps \
      "https://files.pythonhosted.org/packages/py3/n/nltk/nltk-3.10.4-py3-none-any.whl#sha256=769ba5413f265b7d3e87cd163cc28efa01e29eeef8bb6080bc907949d9fcfb51"

# NLTK's punkt_tab tokenizer data, pinned to an nltk_data commit and checked by SHA-256.
ARG PUNKT_URL=https://raw.githubusercontent.com/nltk/nltk_data/550b6625bcef1f2abff2ff770a5a0d272c9c6b2a/packages/tokenizers/punkt_tab.zip
ARG PUNKT_SHA256=e57f64187974277726a3417ca6f181ec5403676c717672eef6a748a7b20e0106
RUN mkdir -p $NLTK_DATA/tokenizers && curl -fsSL -o /tmp/punkt_tab.zip "$PUNKT_URL" \
 && echo "$PUNKT_SHA256  /tmp/punkt_tab.zip" | sha256sum -c - \
 && python3 -c "import zipfile; zipfile.ZipFile('/tmp/punkt_tab.zip').extractall('$NLTK_DATA/tokenizers')" \
 && rm /tmp/punkt_tab.zip \
 && python3 -c "from nltk.tokenize import word_tokenize; assert word_tokenize('\$0.00') == ['\$', '0.00'], word_tokenize('\$0.00')"

# The PenguinHarness Browser extension of the CLI release the adapter installs (0.2.21).
ARG EXT_URL=https://github.com/Prism-Shadow/penguin-harness/releases/download/v0.2.21/penguin-browser-extension-0.2.21.zip
ARG EXT_SHA256=27d5ca336951e21867ef591f3724fd9d578a6537f638c7679506d38abfc7dc9f
RUN mkdir -p /opt/webarena/extension && curl -fsSL -o /tmp/ext.zip "$EXT_URL" \
 && echo "$EXT_SHA256  /tmp/ext.zip" | sha256sum -c - \
 && python3 -c "import zipfile; zipfile.ZipFile('/tmp/ext.zip').extractall('/opt/webarena/extension')" \
 && rm /tmp/ext.zip

COPY broker.py start.sh healthcheck.sh /opt/webarena/
RUN chmod 755 /opt/webarena/start.sh /opt/webarena/healthcheck.sh && mkdir -p /run/webarena /var/log/webarena

# The adapter's in-container server seeds its admin with this password on a fresh data root,
# so the broker can sign in and mint the extension's pairing code. It guards only that
# throw-away server; it is not a credential of the store.
ENV PENGUIN_SEED_ADMIN_PASSWORD=webarena-shopping-harness \
    WEBARENA_SITE_URL=http://localhost:7770 \
    DISPLAY=:99

WORKDIR /root
CMD ["/opt/webarena/start.sh"]
