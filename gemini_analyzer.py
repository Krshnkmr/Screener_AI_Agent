### 2. Complete `gemini_analyzer.py` (Fixes Q8–Q11 `N/A` Truncation & Fake Red Flags)
```python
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
            "num_predict": 4096,  # Prevents JSON cutoff so Q8-Q11 never turn into N/A
            "temperature": 0.15,
            "repeat_penalty": 1.15,
        },
    )
    return _extract_json(resp["message"]["content"])


def _extract_verified_red_flags(forensic_report: str) -> list[str]:
    """Pulls ONLY actual [WARNING] items computed by Python so the LLM never copies template rules as red flags."""
    flags = []
    for line in forensic_report.splitlines():
        if "[WARNING" in line:
            cleaned = re.sub(r"^\d+\.\s*", "", line).strip()
            flags.append(cleaned)
    return flags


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

    forensic_report = compute_forensic_links(tables_text)
    print("      → Forensic links computed:\n        " + forensic_report.replace("\n", "\n        "))

    verified_red_flags = _extract_verified_red_flags(forensic_report)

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
  "answer": "Detailed multi-sentence technical analysis with exact numbers...",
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
- Each answer MUST be unique, specific, and cite exact numbers from the tables.
- Do NOT expand stock exchange abbreviations like BSE or NSE.

=== AUTOMATED FORENSIC CROSS-LINKS ===
{forensic_report}

=== SCREENER.IN & TRENDLYNE TABLES ===
{tables_text}

{RATING_CRITERIA}

Answer Questions 1 to 5 in rich detail (3-4 sentences per answer with exact Rs. Cr / % figures):
1. {QUESTIONS[0]}
2. {QUESTIONS[1]}
3. {QUESTIONS[2]}
4. {QUESTIONS[3]}
5. {QUESTIONS[4]}

Return ONLY valid JSON:
{{
  "answers": [
    {{"q": 1, "answer": "...", "proof": ["Screenshot 01 (Overview)", "Screenshot 03 (Quarters)"]}},
    {{"q": 2, "answer": "...", "proof": ["Screenshot 04 (Profit & Loss)", "Screenshot 09 (Ratios)"]}},
    {{"q": 3, "answer": "...", "proof": ["Screenshot 05 (BS Liabilities)", "Screenshot 11 (Trendlyne ROE Ann.%)"]}},
    {{"q": 4, "answer": "...", "proof": ["..."]}},
    {{"q": 5, "answer": "...", "proof": ["..."]}}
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
- Keep each answer concise (2-4 sentences) so ALL 5 questions (Q7, Q8, Q9, Q10, Q11) are completed in valid JSON.
- Pay special attention to Check #8 (Debt-to-Equity < 1.0 for last 3 periods) and Check #9 (Trendlyne 5Y ROE Ann.% > 12% each year).

=== CHART SUMMARY (Q6) ===
{answers_map.get(6, {}).get("answer", "")}

=== AUTOMATED FORENSIC CROSS-LINKS ===
{forensic_report}

=== SCREENER.IN & TRENDLYNE TABLES ===
{tables_text}

{RATING_CRITERIA}

Answer Questions 7 to 11:
7. {QUESTIONS[6]}
8. {QUESTIONS[7]}
9. {QUESTIONS[8]}
10. {QUESTIONS[9]}
11. {QUESTIONS[10]}

Return ONLY valid JSON:
{{
  "rating": "STRONG" | "MODERATE" | "WEAK",
  "rating_reason": "Specific reason citing exact numbers, Debt-to-Equity, 5Y ROE, and forensic checks",
  "summary": "4-5 sentence executive summary covering growth, debt-to-equity, 5-year ROE, cash flow, and chart trend",
  "answers": [
    {{"q": 7, "answer": "...", "proof": ["Screenshot 04 (Profit & Loss)"]}},
    {{"q": 8, "answer": "...", "proof": ["Screenshot 01 (Overview)"]}},
    {{"q": 9, "answer": "...", "proof": ["Screenshot 01–11"]}},
    {{
      "q": 10,
      "answer": "Step-by-step methodology...",
      "proof": ["Screenshot 05 (BS Liabilities)", "Screenshot 11 (Trendlyne ROE Ann.%)"],
      "checklist": [
        {{"check": "PBT vs CFO Conversion", "good": ">= 0.80x", "bad": "< 0.80x or negative", "proof": "Screenshot 04 & 07"}},
        {{"check": "Sales vs Receivables", "good": "Receivables <= Sales growth", "bad": "Receivables > Sales growth +20%", "proof": "Screenshot 04 & 06"}},
        {{"check": "Debt-to-Equity (Last 3 Periods)", "good": "< 1.0 in all 3 periods", "bad": ">= 1.0 in any period", "proof": "Screenshot 05 (BS Liabilities)"}},
        {{"check": "5-Year ROE Ann.% (Each Year)", "good": "> 12% in all 5 years", "bad": "<= 12% in any year", "proof": "Screenshot 11 (Trendlyne ROE Ann.%)"}},
        {{"check": "Promoter Holding", "good": "Stable or rising", "bad": "Declining > 1%", "proof": "Screenshot 10 (Shareholding)"}}
      ]
    }},
    {{"q": 11, "answer": "Clear verdict (INVEST / HOLD / SELL) tied to user's averaging/selling rules...", "proof": ["Screenshot 01–11"]}}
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
                entry = {
                    "q": q_num,
                    "answer": str(item.get("answer") or "N/A"),
                    "proof": item.get("proof") if isinstance(item.get("proof"), list) else [],
                }
                if q_num == 10 and isinstance(item.get("checklist"), list):
                    entry["checklist"] = item["checklist"]
                answers_map[q_num] = entry
    except Exception as e:
        print(f"      ! Pass 3 error: {e}")

    # Assemble all 11 answers in strict integer order 1..11
    final_answers = []
    for q_num in range(1, len(QUESTIONS) + 1):
        if q_num in answers_map:
            final_answers.append(answers_map[q_num])
        else:
            final_answers.append({"q": q_num, "answer": "N/A", "proof": []})

    return {
        "rating": rating,
        "rating_reason": rating_reason,
        "action": {"STRONG": "INVEST", "MODERATE": "HOLD", "WEAK": "SELL"}[rating],
        "summary": summary,
        "answers": final_answers,
        "red_flags": verified_red_flags,
    }