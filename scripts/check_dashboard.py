"""Exercise all dashboard views, graph controls and a local rehearsal. Loopback only."""
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

out=Path("reports/final/browser")
out.mkdir(parents=True,exist_ok=True)
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path=os.getenv("CHROMIUM_BIN"),headless=True)
    errors=[]
    requests=[]
    for size,w,h in (("desktop",1440,980),("mobile",390,844)):
        page=browser.new_page(viewport={"width":w,"height":h})
        page.set_default_timeout(5000)
        page.on("pageerror",lambda e: errors.append(str(e)))
        page.on("request",lambda req: requests.append(req.url))
        page.goto("http://127.0.0.1:8765/")
        page.wait_for_selector("h1")
        assert page.locator("nav a").count()==9
        for view in ("overview","graph","risk","incidents","advice","recovery","costs","audit","demo"):
            page.locator('nav a[href="#'+view+'"]').click()
            page.wait_for_selector('nav a[aria-current="page"][href="#'+view+'"]')
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"),(size,view)
            if view=="graph":
                page.locator("[data-node]").nth(1).press("Enter")
                assert page.locator('[data-node="1"]').get_attribute("aria-pressed")=="true"
            if view=="incidents":
                page.locator("#source").select_option("synthetic")
                assert page.locator("tbody tr").count()==3
                page.locator("#filter").fill("unknown-in-fixture")
                assert page.locator("tbody tr").count()==0
            if view=="overview":
                page.screenshot(path=out/(size+".png"))
            if view=="demo":
                if page.locator('[data-action="stop"]').count():
                    page.locator('[data-action="stop"]').click()
                page.locator('[data-action="start"]').click()
                page.locator('[data-action="approve"]').click()
                page.get_by_text("Two replicas ready.",exact=False).wait_for()
                page.screenshot(path=out/(size+"-verified.png"),full_page=True)
        page.close()
    browser.close()
    assert not errors,errors
    assert all(url.startswith("http://127.0.0.1:8765/") for url in requests)
    print(json.dumps(dict(views=9,viewports=["1440x980","390x844"],externalRequests=0,
                          graphKeyboard=True,incidentFilters=True,simulationPassed=True,errors=errors),indent=2))
