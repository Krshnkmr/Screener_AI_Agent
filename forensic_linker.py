import re


def _parse_row(text: str, row_label: str, after_section: str = "") -> list[float]:
    """Extract numeric series from a Screener or Trendlyne table row, optionally after a specific section header."""
    search_text = text
    if after_section and after_section in text:
        search_text = text.split(after_section, 1)[1]

    for line in search_text.splitlines():
        if line.strip().lower().startswith(row_label.lower()):
            nums = re.findall(r"-?\d[\d,]*\.?\d*", line[len(row_label):])
            cleaned = []
            for n in nums:
                try:
                    cleaned.append(float(n.replace(",", "")))
                except ValueError:
                    pass
            if cleaned:
                return cleaned
    return []


def _pct_change(series: list[float], lookback: int = 3) -> float | None:
    """Calculate percentage change over the last `lookback` periods."""
    if len(series) < lookback + 1:
        return None
    old_val = series[-(lookback + 1)]
    new_val = series[-1]
    if old_val == 0:
        return None
    return ((new_val - old_val) / abs(old_val)) * 100.0


def compute_forensic_links(tables_text: str) -> str:
    """
    Cross-links P&L, Balance Sheet, Cash Flow, Ratios, Shareholding, and Trendlyne ROE
    to surface hidden fundamental strengths and red flags.
    """
    findings = []

    # 1. PBT vs CFO Conversion (Earnings Quality)
    pbt = _parse_row(tables_text, "Profit before tax")
    cfo = _parse_row(tables_text, "Cash from Operating Activity")
    if len(pbt) >= 3 and len(cfo) >= 3:
        n = min(5, len(pbt), len(cfo))
        sum_pbt = sum(pbt[-n:])
        sum_cfo = sum(cfo[-n:])
        if sum_pbt > 0:
            ratio = sum_cfo / sum_pbt
            status = "GOOD (Strong cash conversion)" if ratio >= 0.80 else "WARNING (Paper profits; weak cash conversion)"
            findings.append(
                f"1. PBT-to-CFO Link ({n}Y cumulative): CFO={sum_cfo:,.1f} Cr vs PBT={sum_pbt:,.1f} Cr "
                f"-> Conversion Ratio = {ratio:.2f}x [{status}]"
            )
        else:
            findings.append(f"1. PBT-to-CFO Link: Cumulative {n}Y PBT is negative ({sum_pbt:,.1f} Cr); CFO={sum_cfo:,.1f} Cr.")

    # 2. Sales Growth vs Trade Receivables (Aggressive Revenue Recognition Check)
    sales = _parse_row(tables_text, "Sales")
    receivables = _parse_row(tables_text, "Trade Receivables")
    debtor_days = _parse_row(tables_text, "Debtor Days")
    sales_chg = _pct_change(sales, 3)
    rec_chg = _pct_change(receivables, 3)
    if sales_chg is not None and rec_chg is not None:
        gap = rec_chg - sales_chg
        status = "WARNING (Receivables growing much faster than Sales)" if gap > 20 else "GOOD (Receivables aligned with Sales)"
        dd_note = f", Debtor Days: {debtor_days[-4]:.0f} -> {debtor_days[-1]:.0f}" if len(debtor_days) >= 4 else ""
        findings.append(
            f"2. Sales vs Receivables Link (3Y): Sales growth={sales_chg:+.1f}% vs Receivables growth={rec_chg:+.1f}% "
            f"[{status}{dd_note}]"
        )

    # 3. Inventory Pile-up Check
    inventory = _parse_row(tables_text, "Inventory")
    inv_days = _parse_row(tables_text, "Inventory Days")
    inv_chg = _pct_change(inventory, 3)
    if sales_chg is not None and inv_chg is not None:
        gap = inv_chg - sales_chg
        status = "WARNING (Inventory building up faster than Sales)" if gap > 25 else "GOOD (Controlled inventory)"
        id_note = f", Inventory Days: {inv_days[-4]:.0f} -> {inv_days[-1]:.0f}" if len(inv_days) >= 4 else ""
        findings.append(
            f"3. Sales vs Inventory Link (3Y): Sales growth={sales_chg:+.1f}% vs Inventory growth={inv_chg:+.1f}% "
            f"[{status}{id_note}]"
        )

    # 4. Other Income Dependency (Core vs Non-Core Profit)
    other_inc = _parse_row(tables_text, "Other Income")
    net_profit = _parse_row(tables_text, "Net Profit")
    if other_inc and net_profit and net_profit[-1] > 0:
        oi_share = (other_inc[-1] / net_profit[-1]) * 100.0
        status = "WARNING (Heavy reliance on non-core Other Income)" if oi_share > 25 else "GOOD (Core operations drive profit)"
        findings.append(
            f"4. Core Profit Quality: Latest Other Income={other_inc[-1]:,.1f} Cr is {oi_share:.1f}% of Net Profit ({net_profit[-1]:,.1f} Cr) [{status}]"
        )

    # 5. Borrowings vs Interest Paid Link (Hidden Capitalized Interest / Debt Stress)
    borrowings = _parse_row(tables_text, "Borrowings")
    interest = _parse_row(tables_text, "Interest")
    if len(borrowings) >= 2 and len(interest) >= 2:
        findings.append(
            f"5. Debt & Interest Link: Borrowings moved {borrowings[-2]:,.1f} -> {borrowings[-1]:,.1f} Cr; "
            f"P&L Interest moved {interest[-2]:,.1f} -> {interest[-1]:,.1f} Cr."
        )

    # 6. CWIP (Capital Work in Progress) Link
    cwip = _parse_row(tables_text, "CWIP")
    fixed_assets = _parse_row(tables_text, "Fixed Assets")
    if len(cwip) >= 2 and len(fixed_assets) >= 2:
        findings.append(
            f"6. Capex Execution Link: Fixed Assets {fixed_assets[-2]:,.1f} -> {fixed_assets[-1]:,.1f} Cr; "
            f"CWIP {cwip[-2]:,.1f} -> {cwip[-1]:,.1f} Cr."
        )

    # 7. Promoter Shareholding Trend
    promoters = _parse_row(tables_text, "Promoters")
    if len(promoters) >= 4:
        diff = promoters[-1] - promoters[-4]
        status = "WARNING (Promoter stake declining)" if diff < -1.0 else "GOOD (Promoter stake stable/rising)"
        findings.append(
            f"7. Governance Link: Promoter holding moved {promoters[-4]:.2f}% -> {promoters[-1]:.2f}% ({diff:+.2f}%) [{status}]"
        )

    # 8. Debt-to-Equity Check: Borrowings / (Equity Capital + Reserves) < 1.0 for last 3 periods
    eq_capital = _parse_row(tables_text, "Equity Capital")
    reserves = _parse_row(tables_text, "Reserves")
    if len(borrowings) >= 3 and len(eq_capital) >= 3 and len(reserves) >= 3:
        de_ratios = []
        breakdown = []
        for b, eq, res in zip(borrowings[-3:], eq_capital[-3:], reserves[-3:]):
            total_equity = eq + res
            de = (b / total_equity) if total_equity > 0 else float("inf")
            de_ratios.append(de)
            breakdown.append(f"{de:.2f} ({b:,.0f}/{total_equity:,.0f})")

        all_under_one = all(r < 1.0 for r in de_ratios)
        status = "GOOD (All 3 periods < 1.0)" if all_under_one else "WARNING (Debt-to-Equity >= 1.0 in at least 1 period)"
        findings.append(
            f"8. Debt-to-Equity Check (Last 3 periods): {' -> '.join(breakdown)} [{status}]"
        )

    # 9. Trendlyne 5-Year ROE Ann.% Check (Each of last 5 years > 12%)
    roe_series = _parse_row(tables_text, "ROE Ann.%", after_section="=== 11 Trendlyne ROE Ann.% ===")
    if not roe_series:
        roe_series = _parse_row(tables_text, "ROE", after_section="=== 11 Trendlyne ROE Ann.% ===")

    if len(roe_series) >= 5:
        last_5_roe = roe_series[-5:]
        roe_checks = [f"{r:.2f}% ({'PASS' if r > 12.0 else 'FAIL'})" for r in last_5_roe]
        all_above_12 = all(r > 12.0 for r in last_5_roe)
        status = "GOOD (All 5 years ROE > 12%)" if all_above_12 else "WARNING (At least 1 year ROE <= 12%)"
        findings.append(
            f"9. Trendlyne 5Y ROE Ann.% Check: {' | '.join(roe_checks)} [{status}]"
        )
    elif roe_series:
        findings.append(
            f"9. Trendlyne 5Y ROE Ann.% Check: Only {len(roe_series)} years found ({roe_series}) [WARNING (Need 5 years)]"
        )

    if not findings:
        return "No structured numeric rows could be parsed automatically; inspect extracted tables directly."

    return "\n".join(findings)
