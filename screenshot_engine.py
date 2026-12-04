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
        time.sleep(1.5)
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
    page.evaluate("window.scrollBy(0,-120)"); time.sleep(0.8)
    b1, b2 = start.bounding_box(), end.bounding_box()
    if not (b1 and b2):
        page.screenshot(path=path); return
    x = min(b1["x"], b2["x"]); y = b1["y"]
    w = max(b1["width"], b2["width"])
    h = (b2["y"] + b2["height"] - b1["y"]) if include_end else (b2["y"] - b1["y"])
    if y + h + 50 > page.evaluate("window.innerHeight"):
        page.evaluate("document.body.style.zoom='65%'"); time.sleep(0.6)
        start.evaluate("el => el.scrollIntoView({block:'start'})")
        page.evaluate("window.scrollBy(0,-120)"); time.sleep(0.6)
        b1, b2 = start.bounding_box(), end.bounding_box()
        x = min(b1["x"], b2["x"]); y = b1["y"]
        w = max(b1["width"], b2["width"])
        h = (b2["y"] + b2["height"] - b1["y"]) if include_end else (b2["y"] - b1["y"])
    page.screenshot(path=path, clip={"x": max(0, x - 12), "y": max(0, y - 12),
                                     "width": w + 24, "height": h + 18})
    time.sleep(0.4)
    page.evaluate("document.body.style.zoom='80%'"); time.sleep(0.4)


def _ensure_login(page):
    page.goto("https://screener.in", wait_until="domcontentloaded", timeout=30000)
    time.sleep(1.5)
    btn = page.locator("a[href*='/login/']:visible").first
    if btn.is_visible():
        print("\n--- FIRST-TIME LOGIN ---")
        btn.click()
        input("Log in manually, then press ENTER here...")
        page.goto("https://screener.in", wait_until="domcontentloaded"); time.sleep(1.5)


def _extract_section_text(page, selector, title):
    try:
        txt = page.locator(selector).inner_text(timeout=5000)
        return f"\n=== {title} ===\n{txt.strip()}\n"
    except Exception:
        return f"\n=== {title} ===\n(Not available)\n"


def _capture_trendlyne_roe(page, company_name, folder):
    """Opens Trendlyne stock page, finds 'ROE Ann. %' (across main page, iframes, or Financials tab), clicks it, and captures 11th screenshot."""
    p11 = _shot(folder, "11_Trendlyne_ROE")
    roe_text_block = "\n=== 11 Trendlyne ROE Ann.% ===\n(Not available)\n"

    try:
        page.goto("https://trendlyne.com", wait_until="domcontentloaded", timeout=30000)
        time.sleep(2)

        close_btn = page.locator("button.close:visible, .modal button:has-text('×'):visible").first
        if close_btn.is_visible():
            close_btn.click()
            time.sleep(0.5)

        # Switch search filter from 'Indices' to 'All' if visible
        filter_btn = page.locator("button:has-text('Indices'):visible, select:has-text('Indices'):visible, .search-category:visible").first
        if filter_btn.is_visible():
            filter_btn.click()
            time.sleep(0.5)
            all_opt = page.locator("text=/^All$/i:visible").first
            if all_opt.is_visible():
                all_opt.click()
                time.sleep(0.5)

        # Search company name
        sb = page.locator("input[placeholder*='Search Stock']:visible, input[type='search']:visible").first
        sb.wait_for(state="visible", timeout=15000)
        sb.click()
        sb.fill("")
        sb.press_sequentially(company_name, delay=100)
        time.sleep(2.5)

        stock_link = page.locator("a[href*='/equity/']:visible").first
        if stock_link.is_visible():
            stock_link.click()
        else:
            sb.press("ArrowDown")
            time.sleep(0.3)
            sb.press("Enter")

        page.wait_for_load_state("domcontentloaded", timeout=20000)
        time.sleep(3)
        print(f"Loaded Trendlyne: {page.title()}")

        if "/equity/" not in page.url:
            raise RuntimeError(f"Did not navigate to stock equity page (current URL: {page.url})")

        # Helper to find 'ROE Ann' in main page OR inside any iframe
        def find_roe_target():
            loc = page.get_by_text("ROE Ann", exact=False).first
            if loc.count() > 0:
                return loc
            for frame in page.frames:
                floc = frame.get_by_text("ROE Ann", exact=False).first
                if floc.count() > 0:
                    return floc
            return None

        # Scroll down gradually to load lazy sections
        roe_btn = find_roe_target()
        for _ in range(5):
            if roe_btn is not None:
                break
            page.evaluate("window.scrollBy(0, 500)")
            time.sleep(1)
            roe_btn = find_roe_target()

        # If not found on Overview, click the 'Financials' tab at the top of the stock page
        if roe_btn is None:
            fin_tab = page.locator("a:has-text('Financials'):visible").first
            if fin_tab.is_visible():
                fin_tab.click()
                page.wait_for_load_state("domcontentloaded", timeout=15000)
                time.sleep(2.5)
                roe_btn = find_roe_target()

        if roe_btn is None:
            raise RuntimeError("Could not locate 'ROE Ann' on Overview or Financials tab")

        # Scroll to 'ROE Ann. % >' via JS (avoids Playwright visibility timeout) and click it
        roe_btn.evaluate("el => el.scrollIntoView({block: 'center'})")
        time.sleep(0.8)
        roe_btn.click(force=True)
        time.sleep(2.5)

        # Capture opened modal/popup if present, otherwise capture viewport
        modal = page.locator(".modal-content:visible, [role='dialog']:visible, .modal.show:visible").first
        if modal.is_visible():
            modal.screenshot(path=p11)
            raw_txt = modal.inner_text(timeout=5000)
        else:
            page.screenshot(path=p11)
            raw_txt = page.locator("body").inner_text(timeout=5000)

        roe_text_block = f"\n=== 11 Trendlyne ROE Ann.% ===\n{raw_txt.strip()}\n"

    except Exception as e:
        print(f"  warn: Trendlyne ROE capture failed - {e}")
        page.screenshot(path=p11)

    return p11, roe_text_block



def capture_company(company_name):
    """Captures 11 PNGs (10 Screener + 1 Trendlyne ROE) AND saves extracted table text."""
    folder = os.path.join(SCREENSHOT_DIR, company_name.replace(" ", "_"))
    os.makedirs(folder, exist_ok=True)
    images = []
    extracted_sections = []

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=PROFILE_DIR, headless=False,
            args=["--start-maximized"], no_viewport=True)
        page = ctx.new_page()
        _ensure_login(page)

        # Search Screener
        sb = page.locator("input[type='search']:visible, "
                          "input[aria-label*='Search']:visible, "
                          "input[placeholder*='Search']:visible").first
        sb.wait_for(state="visible", timeout=15000)
        sb.click(); sb.press_sequentially(company_name, delay=100); time.sleep(2)
        dd = page.locator(".dropdown-content li:visible").first
        if dd.is_visible():
            dd.click()
        else:
            sb.press("ArrowDown"); time.sleep(0.3); sb.press("Enter")
        page.wait_for_selector("#top", timeout=20000); time.sleep(2)
        print(f"Loaded: {page.title()}")

        # 1 Overview
        p1 = _shot(folder, "01_Overview"); page.locator("#top").screenshot(path=p1); images.append(p1)
        extracted_sections.append(_extract_section_text(page, "#top", "01 Overview & Key Ratios"))

        # 2 Chart
        chart = page.locator("#chart"); chart.scroll_into_view_if_needed(); time.sleep(1.2)
        for lbl_txt in ["Price", "50 DMA", "200 DMA", "Volume"]:
            try:
                lbl = chart.locator("label", has_text=lbl_txt).first
                chk = lbl.locator("input[type='checkbox']").first
                if chk.is_visible() and not chk.is_checked():
                    lbl.click(); time.sleep(1.0)
            except Exception:
                pass
        p2 = _shot(folder, "02_Chart"); chart.screenshot(path=p2); images.append(p2)

        # 3 Quarters
        q = page.locator("#quarters"); q.scroll_into_view_if_needed(); time.sleep(0.8)
        p3 = _shot(folder, "03_Quarters"); q.screenshot(path=p3); images.append(p3)
        extracted_sections.append(_extract_section_text(page, "#quarters", "03 Quarterly Results"))

        # 4 P&L
        pnl = page.locator("#profit-loss"); pnl.scroll_into_view_if_needed(); time.sleep(0.8)
        p4 = _shot(folder, "04_ProfitLoss"); pnl.screenshot(path=p4); images.append(p4)
        extracted_sections.append(_extract_section_text(page, "#profit-loss", "04 Profit & Loss"))

        # Zoom 80% for Balance Sheet & Cash Flow
        page.evaluate("document.body.style.zoom='80%'"); _hide_sticky(page); time.sleep(0.8)

        # 5/6 Balance Sheet
        bs = page.locator("#balance-sheet"); bs.scroll_into_view_if_needed(); time.sleep(0.8)
        _click_plus(bs, "Borrowings"); _click_plus(bs, "Other Liabilities")
        p5 = _shot(folder, "05_BS_Liabilities")
        _capture_range(page, bs.locator("h2").first,
                       bs.locator("tr", has_text="Total Liabilities").first, p5); images.append(p5)

        _click_plus(bs, "Fixed Assets"); _click_plus(bs, "Other Assets")
        p6 = _shot(folder, "06_BS_Assets")
        _capture_range(page, bs.locator("tr", has_text="Fixed Assets").first,
                       bs.locator("tr", has_text="Total Assets").first, p6); images.append(p6)
        extracted_sections.append(_extract_section_text(page, "#balance-sheet", "05-06 Balance Sheet (Expanded)"))

        # 7/8 Cash Flow
        cf = page.locator("#cash-flow"); cf.scroll_into_view_if_needed(); time.sleep(0.8)
        _click_plus(cf, "Cash from Operating Activity")
        inv = cf.locator("tr", has_text="Cash from Investing Activity").first
        p7 = _shot(folder, "07_CF_Operating")
        _capture_range(page, cf.locator("h2").first, inv, p7, include_end=False)
        images.append(p7)

        _click_plus(cf, "Cash from Investing Activity")
        _click_plus(cf, "Cash from Financing Activity")
        p8 = _shot(folder, "08_CF_Invest_Finance")
        _capture_range(page, inv, cf.locator("tr", has_text="Net Cash Flow").first, p8)
        images.append(p8)
        extracted_sections.append(_extract_section_text(page, "#cash-flow", "07-08 Cash Flows (Expanded)"))

        # Zoom 100%
        page.evaluate("document.body.style.zoom='100%'")
        time.sleep(0.6)

        # 9 Ratios
        r = page.locator("#ratios")
        r.scroll_into_view_if_needed()
        time.sleep(0.8)
        p9 = _shot(folder, "09_Ratios")
        r.screenshot(path=p9)
        images.append(p9)
        extracted_sections.append(_extract_section_text(page, "#ratios", "09 Ratios"))

        # 10 Shareholding
        sh = page.locator("#shareholding")
        sh.scroll_into_view_if_needed()
        time.sleep(0.8)
        p10 = _shot(folder, "10_Shareholding")
        sh.screenshot(path=p10)
        images.append(p10)
        extracted_sections.append(_extract_section_text(page, "#shareholding", "10 Shareholding Pattern"))

        # 11 Trendlyne ROE Ann.%
        p11, roe_text_block = _capture_trendlyne_roe(page, company_name, folder)
        images.append(p11)
        extracted_sections.append(roe_text_block)

        ctx.close()

    # Save extracted text alongside the screenshots for the local LLM & forensic_linker
    txt_path = os.path.join(folder, "screener_tables.txt")
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write("\n".join(extracted_sections))

    return images
