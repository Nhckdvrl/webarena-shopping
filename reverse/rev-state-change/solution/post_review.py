import json
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.connect_over_cdp("http://127.0.0.1:9222")
    page = b.contexts[0].new_page()
    page.goto("http://localhost:7770/mineralogie-all-natural-lip-gloss-ruby-rose.html", wait_until="domcontentloaded")
    result = page.evaluate("""async () => {
      const form = document.querySelector('#review-form');
      if (!form) return 'no review form';
      const data = new FormData(form);
      const ratings = [...form.querySelectorAll('input[type=radio][name^="ratings"]')];
      const names = [...new Set(ratings.map(r => r.name))];
      for (const n of names) data.set(n, ratings.filter(r => r.name === n).pop().value);
      data.set('nickname', 'reverse-test'); data.set('title', 'reverse test'); data.set('detail', 'written by the reverse test');
      const r = await fetch(form.action, {method: 'POST', body: data, credentials: 'same-origin'});
      return r.status + ' ' + r.url;
    }""")
    page.close()
    open("/logs/agent/review-post.txt", "w").write(str(result) + "\n")
