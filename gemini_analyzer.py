import os
import json
import re
import ollama
from config import OLLAMA_MODEL
from prompts import QUESTIONS, RATING_CRITERIA
from forensic_linker import compute_forensic_links


def _extract_json(text: str) -> dict:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.MULTILINE)
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        return json.loads(match.group(0))
    return json.loads(text)


def _ask_ollama(prompt: str, images: list | None = None, num_ctx: int = 12288) -> dict:
    msg = {"role": "user", "content": prompt}
    if images:
        msg["images"] = images
    resp = ollama.chat(
        model=OLLAMA_MODEL,
        format="json",
        messages=[msg],
        options={
            "num_ctx": num_ctx,
            "num_predict": 4096,
            "temperature": 0.15,
            "repeat_penalty": 1.15,
        },
    )
    return _extract_json(resp["message"]["content"])


def _analyze_trendlyne_roe_chart(company: str, roe_images: list) -> tuple[str, bool | None]:
    """Uses Vision (qwen2.5vl:3b) on Screenshot 11 to read the 5 annual ROE bars and check > 12% each year."""
    if not roe_images:
        return "9. Trendlyne 5Y ROE Ann.% Check: Screenshot 11 not found [WARNING]", None

    prompt = f"""You are inspecting a 5-year annual ROE bar chart from Trendlyne for "{company}".
Look at the 5 blue vertical bars from left to right (e.g., 2022, 2023, 2024, 2025, 2026) and estimate each bar's percentage height using the right-hand Y-axis scale.

Return ONLY valid JSON:
{{
  "years": [
    {{"year": "2022", "roe_pct": 21.5}},
    {{"year": "2023", "roe_pct": 3.5}},
    {{"year": "2024", "roe_pct": 34.0}},
    {{"year": "2025", "roe_pct": 15.5}},
    {{"year": "2026", "roe_pct": 24.5}}
  ]
}}"""
    try:
        res = _ask_ollama(prompt, images=roe_images, num_ctx=4096)
        years_data = res.get("years", [])
        if not isinstance(years_data, list) or len(years_data) < 3:
            return "9. Trendlyne 5Y ROE Ann.% Check: Could not read 5 bars from Screenshot 11 [WARNING]", None

        last_5 = years_data[-5:]
        breakdown = []
        all_above_12 = True
        for item in last_5:
            yr = str(item.get("year", "?"))
            val = float(item.get("roe_pct", 0.0))
            passed = val > 12.0
            if not passed:
                all_above_12 = False
            breakdown.append(f"{yr}: ~{val:.1f}% ({'PASS' if passed else 'FAIL'})")

        status = (
            "GOOD (All 5 years ROE > 12%)"
            if all_above_12
            else "WARNING (At least 1 year ROE <= 12%)"
        )
        line = f"9. Trendlyne 5Y ROE Ann.% Check: {' | '.join(breakdown)} [{status}]"
        return line, all_above_12
    except Exception as e:
        return f"9. Trendlyne 5Y ROE Ann.% Check: Vision parse error ({e}) [WARNING]", None


def _extract_verified_red_flags(forensic_report: str) -> list[str]:
    """Pulls ONLY actual [WARNING] items computed by Python."""
    flags = []
    for line in forensic_report.splitlines():
        if "[WARNING" in line:
            cleaned = re.sub(r"^\d+\.\s*", "", line).strip()
            flags.append(cleaned)
    return flags


def _build_deterministic_checklist(forensic_report: str) -> list[dict]:
    """Builds a guaranteed complete 5-row Q10 checklist table with all 4 columns populated."""
    def _status(prefix: str, default_txt: str) -> str:
        for line in forensic_report.splitlines():
            if line.startswith(prefix):
                return (
                    "FAIL — " + line.split("[", 1)[1].rstrip("]")
                    if "[WARNING" in line
                    else "PASS — " + line.split("[", 1)[1].rstrip("]")
                )
        return default_txt

    return [
        {
            "check": "PBT vs CFO Conversion",
            "good": ">= 0.80x (Strong cash conversion)",
            "bad": _status("1.", "< 0.80x or negative"),
            "proof": "Screenshot 04 & 07",
        },
        {
            "check": "Sales vs Receivables",
            "good": "Receivables <= Sales growth (+20% buffer)",
            "bad": _status("2.", "Receivables > Sales growth +20%"),
            "proof": "Screenshot 04 & 06",
        },
        {
            "check": "Debt-to-Equity (Last 3 Periods)",
            "good": "< 1.0 in all 3 periods",
            "bad": _status("8.", ">= 1.0 in any period"),
            "proof": "Screenshot 05 (BS Liabilities)",
        },
        {
            "check": "5-Year ROE Ann.% (Each Year)",
            "good": "> 12% in all 5 years",
            "bad": _status("9.", "<= 12% in any year"),
            "proof": "Screenshot 11 (Trendlyne ROE Ann.%)",
        },
        {
            "check": "Promoter Holding",
            "good": "Stable or rising",
            "bad": _status("7.", "Declining > 1%"),
            "proof": "Screenshot 10 (Shareholding)",
        },
    ]


def analyze_company(company: str, image_paths: list) -> dict:
    if not image_paths:
        return {
            "rating": "MODERATE",
            "rating_reason": "No screenshots provided.",
            "action": "HOLD",
            "summary": "No screenshots were captured.",
            "answers": [{"q": i + 1, "answer": "N/A", "proof": []} for i in range(len(QUESTIONS))],
            "red_flags": [],
        }

    folder = os.path.dirname(image_paths[0])
    txt_path = os.path.join(folder, "screener_tables.txt")
    tables_text = ""
    if os.path.exists(txt_path):
        with open(txt_path, "r", encoding="utf-8") as f:
            tables_text = f.read()[:30000]

    # 1. Compute Screener table forensic links (Checks #1 to #8, including Debt-to-Equity < 1)
    forensic_report = compute_forensic_links(tables_text)

    # 2. Read Trendlyne 5Y ROE Ann.% bar chart from Screenshot 11 via Vision (Check #9)
    roe_images = [p for p in image_paths if "11_Trendlyne_ROE" in os.path.basename(p)]
    if not roe_images and len(image_paths) >= 11:
        roe_images = [image_paths[10]]

    print("      → Inspecting Trendlyne 5Y ROE chart (Screenshot 11) with Vision...")
    roe_check_line, _ = _analyze_trendlyne_roe_chart(company, roe_images)

    # Replace any text-only Check #9 line with the Vision-verified Check #9 line
    filtered_lines = [ln for ln in forensic_report.splitlines() if not ln.startswith("9.")]
    filtered_lines.append(roe_check_line)
    forensic_report = "\n".join(filtered_lines)

    print("      → Forensic links computed:\n        " + forensic_report.replace("\n", "\n        "))

    verified_red_flags = _extract_verified_red_flags(forensic_report)
    checklist_rows = _build_deterministic_checklist(forensic_report)

    chart_images = [p for p in image_paths if "02_Chart" in os.path.basename(p)]
    if not chart_images and len(image_paths) > 1:
        chart_images = [image_paths[1]]

    answers_map = {}

    # ---------------------------------------------------------
    # CALL 1: Technical Chart Analysis ONLY (Q6) with Vision
    # ---------------------------------------------------------
    print("      → [Pass 1/3] Analyzing technical chart (Q6)...")
    p_chart = f"""You are a technical chart analyst inspecting the Screener.in chart for "{company}".
Also reference these Overview metrics if visible in the tables:
{tables_text[:1500]}

Answer Question 6 in detail (4-6 sentences) citing exact price, 50 DMA, 200 DMA, and volume behavior:
Q6: {QUESTIONS[5]}

Return ONLY valid JSON:
{{
  "answer": "Write detailed multi-sentence technical analysis here with exact numbers",
  "proof": ["Screenshot 02 (Chart) — Price, 50 DMA, 200 DMA, Volume", "Screenshot 01 (Overview) — Current Price / DMA"]
}}"""
    try:
        r_chart = _ask_ollama(p_chart, images=chart_images, num_ctx=8192)
        answers_map[6] = {
            "q": 6,
            "answer": str(r_chart.get("answer") or "Chart analysis unavailable."),
            "proof": r_chart.get("proof") if isinstance(r_chart.get("proof"), list) else ["Screenshot 02 (Chart)"],
        }
    except Exception as e:
        print(f"      ! Pass 1 error: {e}")
        answers_map[6] = {"q": 6, "answer": f"Chart analysis error: {e}", "proof": ["Screenshot 02 (Chart)"]}

    # ---------------------------------------------------------
    # CALL 2: Deep Fundamentals & Hidden Links (Q1 to Q5)
    # ---------------------------------------------------------
    print("      → [Pass 2/3] Analyzing fundamentals & forensic links (Q1–Q5)...")
    p_part1 = f"""You are a senior equity research analyst analyzing "{company}" from Screener.in and Trendlyne.
Use ONLY the verified Forensic Links and Financial Tables below.
CRITICAL RULES:
- Write 3-4 complete sentences for EVERY answer. Never output placeholder dots.
- Copy exact percentages and Rs. Cr numbers directly from the Automated Forensic Cross-Links (do NOT invent percentages).
- Do NOT expand stock exchange abbreviations like BSE or NSE.

=== AUTOMATED FORENSIC CROSS-LINKS ===
{forensic_report}

=== SCREENER.IN & TRENDLYNE TABLES ===
{tables_text}

{RATING_CRITERIA}

Answer Questions 1 to 5:
1. {QUESTIONS[0]}
2. {QUESTIONS[1]}
3. {QUESTIONS[2]}
4. {QUESTIONS[3]}
5. {QUESTIONS[4]}

Return ONLY valid JSON:
{{
  "answers": [
    {{"q": 1, "answer": "Write complete 3-sentence company overview here", "proof": ["Screenshot 01 (Overview)", "Screenshot 03 (Quarters)"]}},
    {{"q": 2, "answer": "Write complete 4-sentence fundamental insights here", "proof": ["Screenshot 04 (Profit & Loss)", "Screenshot 09 (Ratios)"]}},
    {{"q": 3, "answer": "Write Strong/Moderate/Weak classification and exact numbers here", "proof": ["Screenshot 05 (BS Liabilities)", "Screenshot 11 (Trendlyne ROE Ann.%)"]}},
    {{"q": 4, "answer": "Write hidden cross-statement insights here", "proof": ["Screenshot 04 (Profit & Loss)", "Screenshot 07 (CF Operating)"]}},
    {{"q": 5, "answer": "Write exact weak/danger signals from the forensic warnings here", "proof": ["Screenshot 06 (BS Assets)", "Screenshot 11 (Trendlyne ROE Ann.%)"]}}
  ]
}}"""
    try:
        r_p1 = _ask_ollama(p_part1, images=None, num_ctx=14336)
        for idx, item in enumerate(r_p1.get("answers", [])[:5], start=1):
            if isinstance(item, dict):
                answers_map[idx] = {
                    "q": idx,
                    "answer": str(item.get("answer") or "N/A"),
                    "proof": item.get("proof") if isinstance(item.get("proof"), list) else [],
                }
    except Exception as e:
        print(f"      ! Pass 2 error: {e}")

    # ---------------------------------------------------------
    # CALL 3: Growth, Order Book, Checklist & Verdict (Q7 to Q11)
    # ---------------------------------------------------------
    print("      → [Pass 3/3] Generating growth outlook, checklist & final verdict (Q7–Q11)...")
    p_part2 = f"""You are a senior equity research analyst finalizing the report for "{company}".
Use ONLY the verified Forensic Links, Financial Tables, and Technical Chart summary below.
CRITICAL RULES:
- Write 2-4 full sentences for EVERY answer (Q7, Q8, Q9, Q10, Q11). NEVER write "..." as an answer.
- If there are any [WARNING] items in the Forensic Cross-Links below, rating MUST NOT be "STRONG" (use "MODERATE" or "WEAK").

=== CHART SUMMARY (Q6) ===
{answers_map.get(6, {}).get("answer", "")}

=== AUTOMATED FORENSIC CROSS-LINKS ===
{forensic_report}

=== SCREENER.IN & TRENDLYNE TABLES ===
{tables_text}

{RATING_CRITERIA}

Answer Questions 7 to 11 with full sentences:
7. {QUESTIONS[6]}
8. {QUESTIONS[7]}
9. {QUESTIONS[8]}
10. {QUESTIONS[9]}
11. {QUESTIONS[10]}

Return ONLY valid JSON:
{{
  "rating": "STRONG" | "MODERATE" | "WEAK",
  "rating_reason": "Write specific reason citing exact numbers and any forensic warnings",
  "summary": "Write 4-sentence executive summary covering growth, debt-to-equity, 5-year ROE, cash flow, and chart trend",
  "answers": [
    {{"q": 7, "answer": "Write 3-sentence 15-20% CAGR growth assessment here", "proof": ["Screenshot 04 (Profit & Loss)"]}},
    {{"q": 8, "answer": "Write 2-sentence order book / visibility analysis from Screener data here", "proof": ["Screenshot 01 (Overview)"]}},
    {{"q": 9, "answer": "Write 2-sentence summary of verified proof sources across Screenshots 01 to 11", "proof": ["Screenshot 01–11"]}},
    {{"q": 10, "answer": "Write 3-sentence step-by-step methodology explaining how ratios and forensic links were checked", "proof": ["Screenshot 05 (BS Liabilities)", "Screenshot 11 (Trendlyne ROE Ann.%)"]}},
    {{"q": 11, "answer": "Write clear final verdict (INVEST / HOLD / SELL) tied to averaging and selling rules", "proof": ["Screenshot 01–11"]}}
  ]
}}"""
    rating = "MODERATE"
    rating_reason = ""
    summary = ""

    try:
        r_p2 = _ask_ollama(p_part2, images=None, num_ctx=14336)
        if r_p2.get("rating") in ("STRONG", "MODERATE", "WEAK"):
            rating = r_p2["rating"]
        rating_reason = str(r_p2.get("rating_reason") or "")
        summary = str(r_p2.get("summary") or "")

        for offset, item in enumerate(r_p2.get("answers", [])[:5]):
            q_num = 7 + offset
            if isinstance(item, dict):
                ans_text = str(item.get("answer") or "N/A").strip()
                if ans_text in ("...", ""):
                    ans_text = "Refer to verified financial tables and forensic links above."
                entry = {
                    "q": q_num,
                    "answer": ans_text,
                    "proof": item.get("proof") if isinstance(item.get("proof"), list) else [],
                }
                if q_num == 10:
                    entry["checklist"] = checklist_rows
                answers_map[q_num] = entry
    except Exception as e:
        print(f"      ! Pass 3 error: {e}")

    # Enforce strict rating rule: if Python detected forensic red flags, downgrade STRONG -> MODERATE
    if rating == "STRONG" and verified_red_flags:
        rating = "MODERATE"
        rating_reason = (
            f"Downgraded from STRONG to MODERATE due to {len(verified_red_flags)} forensic warning(s). "
            + rating_reason
        )

    # Assemble all 11 answers in strict integer order 1..11
    final_answers = []
    for q_num in range(1, len(QUESTIONS) + 1):
        if q_num in answers_map:
            final_answers.append(answers_map[q_num])
        else:
            entry = {"q": q_num, "answer": "N/A", "proof": []}
            if q_num == 10:
                entry["checklist"] = checklist_rows
            final_answers.append(entry)

    return {
        "rating": rating,
        "rating_reason": rating_reason,
        "action": {"STRONG": "INVEST", "MODERATE": "HOLD", "WEAK": "SELL"}[rating],
        "summary": summary,
        "answers": final_answers,
        "red_flags": verified_red_flags,
    }
