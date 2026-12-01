import os
import time
from datetime import datetime
from playwright.sync_api import sync_playwright
from config import PROFILE_DIR, SCREENSHOT_DIR

def _shot(folder, tag):
    ts = datetime.now().strftime("%Y-%m-%d %H%M%S")
    path = os.path.join(folder, f"{tag} {ts}.png")
    c = 1
    while os.path.exists(path):
        path = os.path.join(folder, f"{tag} {ts}_{c}.png")
        c += 1
    return path

def _click_plus(section, row_text):
    try:
        row = section.locator("tr", has_text=row_text).first
        btn = row.locator("button, span.show-schedules, a").first
        (btn if btn.is_visible() else row).click()
        time.sleep(1.8)
    except Exception as e:
        print(f"  warn: expand '{row_text}' - {e}")

def _hide_sticky(page):
    page.evaluate("""() => document.querySelectorAll('*').forEach(el => {
        const p = getComputedStyle(el).position;
        if (p === 'sticky' || p === 'fixed') el.style.position = 'static';
    });""")

def _capture_range(page, start, end, path, include_end=True):
    _hide_sticky(page); time.sleep(0.4)
    start.evaluate("el => el.scrollIntoView({block:'start'})")
    page.evaluate("window.scrollBy(0,-120)"); time.sleep(1.0)
    b1, b2 = start.bounding_box(), end.bounding_box()
    if not (b1 and b2):
        page.screenshot(path=path); return
    x = min(b1["x"], b2["x"]); y = b1["y"]
    w = max(b1["width"], b2["width"])
    h = (b2["y"]+b2["height"]-b1["y"]) if include_end else (b2["y"]-b1["y"])
    if y + h + 50 > page.evaluate("window.innerHeight"):
        page.evaluate("document.body.style.zoom='65%'"); time.sleep(0.8)
        start.evaluate("el => el.scrollIntoView({block:'start'})")
        page.evaluate("window.scrollBy(0,-120)"); time.sleep(0.8)
        b1, b2 = start.bounding_box(), end.bounding_box()
        x = min(b1["x"], b2["x"]); y = b1["y"]
        w = max(b1["width"], b2["width"])
        h = (b2["y"]+b2["height"]-b1["y"]) if include_end else (b2["y"]-b1["y"])
    page.screenshot(path=path, clip={"x": max(0,x-12), "y": max(0,y-12),
                                     "width": w+24, "height": h+18})
    time.sleep(0.5)
    page.evaluate("document.body.style.zoom='80%'"); time.sleep(0.5)

def _ensure_login(page):
    page.goto("https://screener.in", wait_until="domcontentloaded", timeout=30000)
    time.sleep(1.5)
    btn = page.locator("a[href*='/login/']:visible").first
    if btn.is_visible():
        print("\n--- FIRST-TIME LOGIN ---")
        btn.click()
        input("Log in manually, then press ENTER here...")
        page.goto("https://screener.in", wait_until="domcontentloaded"); time.sleep(1.5)

def capture_company(company_name):
    """Returns list of 10 image paths."""
    folder = os.path.join(SCREENSHOT_DIR, company_name.replace(" ", "_"))
    os.makedirs(folder, exist_ok=True)
    images = []

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=PROFILE_DIR, headless=False,
            args=["--start-maximized"], no_viewport=True)
        page = ctx.new_page()
        _ensure_login(page)

        # search
        sb = page.locator("input[type='search']:visible, "
                          "input[aria-label*='Search']:visible, "
                          "input[placeholder*='Search']:visible").first
        sb.wait_for(state="visible", timeout=15000)
        sb.click(); sb.press_sequentially(company_name, delay=100); time.sleep(2)
        dd = page.locator(".dropdown-content li:visible").first
        if dd.is_visible(): dd.click()
        else:
            sb.press("ArrowDown"); time.sleep(0.3); sb.press("Enter")
        page.wait_for_selector("#top", timeout=20000); time.sleep(2)
        print(f"Loaded: {page.title()}")

        # 1 overview
        p1 = _shot(folder, "01_Overview"); page.locator("#top").screenshot(path=p1); images.append(p1)
        time.sleep(1)

        # 2 chart
        chart = page.locator("#chart"); chart.scroll_into_view_if_needed(); time.sleep(1.5)
        for lbl_txt in ["Price", "50 DMA", "200 DMA", "Volume"]:
            try:
                lbl = chart.locator("label", has_text=lbl_txt).first
                chk = lbl.locator("input[type='checkbox']").first
                if chk.is_visible() and not chk.is_checked():
                    lbl.click(); time.sleep(1.2)
            except Exception: pass
        p2 = _shot(folder, "02_Chart"); chart.screenshot(path=p2); images.append(p2)
        time.sleep(1)

        # 3 quarters
        q = page.locator("#quarters"); q.scroll_into_view_if_needed(); time.sleep(1)
        p3 = _shot(folder, "03_Quarters"); q.screenshot(path=p3); images.append(p3)
        time.sleep(1)

        # 4 P&L
        pnl = page.locator("#profit-loss"); pnl.scroll_into_view_if_needed(); time.sleep(1)
        p4 = _shot(folder, "04_ProfitLoss"); pnl.screenshot(path=p4); images.append(p4)
        time.sleep(1)

        # zoom 80%
        page.evaluate("document.body.style.zoom='80%'"); _hide_sticky(page); time.sleep(1)

        # 5/6 balance sheet
        bs = page.locator("#balance-sheet"); bs.scroll_into_view_if_needed(); time.sleep(1)
        _click_plus(bs, "Borrowings"); _click_plus(bs, "Other Liabilities")
        p5 = _shot(folder, "05_BS_Liabilities")
        _capture_range(page, bs.locator("h2").first,
                       bs.locator("tr", has_text="Total Liabilities").first, p5); images.append(p5)
        time.sleep(1.2)
        _click_plus(bs, "Fixed Assets"); _click_plus(bs, "Other Assets")
        p6 = _shot(folder, "06_BS_Assets")
        _capture_range(page, bs.locator("tr", has_text="Fixed Assets").first,
                       bs.locator("tr", has_text="Total Assets").first, p6); images.append(p6)
        time.sleep(1.2)

        # 7/8 cash flow
        cf = page.locator("#cash-flow"); cf.scroll_into_view_if_needed(); time.sleep(1)
        _click_plus(cf, "Cash from Operating Activity")
        inv = cf.locator("tr", has_text="Cash from Investing Activity").first
        p7 = _shot(folder, "07_CF_Operating")
        _capture_range(page, cf.locator("h2").first, inv, p7, include_end=False); images.append(p7)
        time.sleep(1.2)
        _click_plus(cf, "Cash from Investing Activity")
        _click_plus(cf, "Cash from Financing Activity")
        p8 = _shot(folder, "08_CF_Invest_Finance")
        _capture_range(page, inv, cf.locator("tr", has_text="Net Cash Flow").first, p8); images.append(p8)
        time.sleep(1.2)

        # zoom 100%
        page.evaluate("document.body.style.zoom='100%'"); time.sleep(0.8)

        # 9 ratios
        r = page.locator("#ratios"); r.scroll_into_view_if_needed(); time.sleep(1)
        p9 = _shot(folder, "09_Ratios"); r.screenshot(path=p9); images.append(p9)
        time.sleep(1)

        # 10 shareholding
        sh = page.locator("#shareholding"); sh.scroll_into_view_if_needed(); time.sleep(1)
        p10 = _shot(folder, "10_Shareholding"); sh.screenshot(path=p10); images.append(p10)

        ctx.close()

    return images