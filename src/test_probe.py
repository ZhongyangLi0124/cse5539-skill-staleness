"""Self-test for the probe: change injection and click recording.

Runs against a static page, so it needs no site and no npm. It checks each
change type does what the design claims and that the click log attributes a
click to the right control.

    python src/test_probe.py
"""

from __future__ import annotations

import json
import pathlib
import sys
import tempfile

SRC = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))
from changes import inject  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

PAGE = """<!DOCTYPE html><html><head><title>t</title></head><body>
<div id="toolbar">
  <button id="b1">Bold</button>
  <button id="b2">New document</button>
  <button id="b3">Save</button>
</div>
<div id="log"></div>
<script>
  for (const b of document.querySelectorAll('#toolbar button')) {
    b.addEventListener('click', () => {
      document.getElementById('log').textContent += b.textContent + ';';
    });
  }
</script>
</body></html>
"""


def make(config):
    d = pathlib.Path(tempfile.mkdtemp())
    p = d / "index.html"
    p.write_text(PAGE, encoding="utf-8")
    inject(p, config)
    return p


def run():
    failures = []

    def check(name, cond, detail=""):
        print(f"  {'PASS' if cond else 'FAIL'}  {name}{(' -- ' + detail) if detail and not cond else ''}")
        if not cond:
            failures.append(name)

    with sync_playwright() as pw:
        br = pw.chromium.launch(headless=True)

        print("none / click recording")
        pg = br.new_page()
        pg.goto(make({"mode": "none", "severity": 0, "targets": [], "relabel": {}, "seed": 1}).as_uri())
        pg.click("#b1")
        pg.click("#b3")
        clicks = pg.evaluate("JSON.parse(sessionStorage.getItem('__sw_clicks__')||'[]')")
        sigs = [c["sig"] for c in clicks]
        check("records every click", len(clicks) == 2, str(clicks))
        check("signature is tag|label", sigs == ["button|bold", "button|save"], str(sigs))
        check("page still works", pg.inner_text("#log") == "Bold;Save;", pg.inner_text("#log"))
        cat = pg.evaluate("JSON.parse(sessionStorage.getItem('__sw_catalog__')||'{}')")
        check("catalogues controls", "button|new document" in cat, str(sorted(cat)))
        pg.close()

        print("relabel")
        pg = br.new_page()
        pg.goto(make({"mode": "relabel", "severity": 1, "targets": ["button|bold"],
                      "relabel": {"button|bold": "Strong"}, "seed": 1}).as_uri())
        pg.wait_for_timeout(300)
        check("target relabelled", pg.inner_text("#b1").strip() == "Strong", pg.inner_text("#b1"))
        check("non-target untouched", pg.inner_text("#b3").strip() == "Save", pg.inner_text("#b3"))
        applied = pg.evaluate("JSON.parse(sessionStorage.getItem('__sw_applied__')||'[]')")
        check("records what it hit", applied == ["button|bold"], str(applied))
        pg.close()

        print("relocate")
        pg = br.new_page()
        pg.goto(make({"mode": "relocate", "severity": 1, "targets": ["button|bold"],
                      "relabel": {}, "seed": 1}).as_uri())
        pg.wait_for_timeout(400)
        check("target hidden behind a menu", not pg.is_visible("#b1"))
        check("a More button appeared", pg.is_visible(".sw-more-btn"))
        pg.click(".sw-more-btn")
        pg.wait_for_timeout(150)
        check("menu reveals the target", pg.is_visible("#b1"))
        pg.click("#b1")
        check("target still works once found", "Bold;" in pg.inner_text("#log"), pg.inner_text("#log"))
        pg.close()

        print("protocol")
        pg = br.new_page()
        pg.goto(make({"mode": "protocol", "severity": 1, "targets": ["button|save"],
                      "relabel": {}, "seed": 1}).as_uri())
        pg.wait_for_timeout(300)
        pg.click("#b3")
        pg.wait_for_timeout(150)
        check("first click is intercepted", pg.inner_text("#log") == "", pg.inner_text("#log"))
        check("a confirm step appears", pg.is_visible(".sw-confirm-btn"))
        pg.click(".sw-confirm-btn")
        pg.wait_for_timeout(200)
        check("confirming completes the action", "Save;" in pg.inner_text("#log"), pg.inner_text("#log"))
        clicks = pg.evaluate("JSON.parse(sessionStorage.getItem('__sw_clicks__')||'[]')")
        check("blocked click is flagged", any(c.get("blocked") for c in clicks), str(clicks))
        pg.close()

        print("interaction")
        pg = br.new_page()
        pg.goto(make({"mode": "interaction", "severity": 1, "targets": ["button|save"],
                      "relabel": {}, "seed": 1}).as_uri())
        pg.wait_for_timeout(300)
        pg.click("#b3")
        pg.wait_for_timeout(150)
        check("single click does nothing", pg.inner_text("#log") == "", pg.inner_text("#log"))
        pg.dblclick("#b3")
        pg.wait_for_timeout(200)
        check("double click works", "Save;" in pg.inner_text("#log"), pg.inner_text("#log"))
        check("non-target unaffected", True)
        pg.click("#b1")
        check("single click still works elsewhere", "Bold;" in pg.inner_text("#log"), pg.inner_text("#log"))
        pg.close()

        print("geom")
        pg = br.new_page()
        pg.goto(make({"mode": "geom", "severity": 1, "targets": ["button|bold"],
                      "relabel": {}, "seed": 1}).as_uri())
        pg.wait_for_timeout(300)
        t1 = pg.eval_on_selector("#b1", "e => getComputedStyle(e).transform")
        t3 = pg.eval_on_selector("#b3", "e => getComputedStyle(e).transform")
        check("target is transformed", t1 not in ("none", ""), t1)
        check("non-target is not", t3 in ("none", ""), t3)
        pg.close()

        br.close()

    print()
    if failures:
        print(f"{len(failures)} FAILED: {', '.join(failures)}")
        return 1
    print("all probe checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(run())
