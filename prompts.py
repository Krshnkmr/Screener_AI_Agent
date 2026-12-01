# ============================================================
# User-defined questions (verbatim from requirement)
# ============================================================
QUESTIONS = [
    # 1
    "I have shared the fundamentals details of the company.",
    # 2
    "Analyze the fundamentals and provide detailed insights.",
    # 3
    "Fundamentals is Strong, Moderate or Weak — which category? Provide the reason. "
    "If it is moderate I won't do the averaging. If it is weak then I sell it.",
    # 4
    "What are the hidden insights?",
    # 5
    "What are the weak signals or danger signals?",
    # 6
    "Analyze the technical charts: what is the current condition? "
    "From the death-signal area to an uptrend, what price/value should be the starting point "
    "for an uptrend? What is the trend?",
    # 7
    "What are the possibilities for the share price to grow yearly at 15–20% CAGR?",
    # 8
    "Check the current order book details and answer based on that.",
    # 9
    "Provide your answers in a rich, readable format — every answer must carry valid proof links.",
    # 10
    "Explain step-by-step how you performed this analysis so I can repeat it myself. "
    "Present the checklist as a table with columns: Check | Good | Bad | Proof link.",
    # 11
    "Finally: shall I invest now, hold, or sell? Give a clear verdict.",
]


# ============================================================
# Rating criteria — aligned with the user's decision rules
#   Strong   -> user will INVEST (averaging allowed)
#   Moderate -> user will NOT average (hold only)
#   Weak     -> user will SELL
# ============================================================
RATING_CRITERIA = """
Use these strict rules for the FINAL fundamentals rating:

STRONG   -> Revenue AND profit growing consistently, debt low or declining,
            operating cash flow positive, ROE > 15%, visible order-book
            support, chart trend not in death-signal zone, no red flags.
            Action implication for the user: INVEST / average is allowed.

MODERATE -> Mixed signals; some growth but at least one weak area
            (flat profit, elevated debt, weak cash flow, chart in
            consolidation, order book unclear). Action implication: HOLD,
            user will NOT average down.

WEAK     -> Declining revenue or profit, high debt, negative operating
            cash flow, chart in death-signal / downtrend, multiple red
            flags, or order-book weakness. Action implication: SELL.
"""


# ============================================================
# Master prompt — enforces JSON schema, proof links, and rating
# ============================================================
PROMPT_TEMPLATE = """You are a senior equity research analyst. The user has uploaded
{n} screenshots of the company "{company}" from screener.in
(order: Overview, Chart, Quarters, Profit & Loss, Balance Sheet Liabilities,
Balance Sheet Assets, Cash Flow Part 1, Cash Flow Part 2, Ratios, Shareholding).

{rating_criteria}

Answer every one of the user's {n_q} questions below using ONLY the data
visible in the screenshots. Where a question needs external context
(order book, current news), still answer from the screenshots and mark
the proof as "screener.in — <section name>".

USER QUESTIONS:
{questions_block}

STRICT OUTPUT RULES:
1. Return ONLY valid JSON — no markdown fences, no backticks, no commentary.
2. "answers" must be a list of {n_q} objects, one per question, in order.
3. Every answer object MUST contain:
   - "q": question number (1..{n_q})
   - "answer": the full rich-text answer (plain string, use \\n for line breaks)
   - "proof": list of strings — each must be a concrete proof source,
              e.g. "Screenshot 04 (Profit & Loss) — PAT row", 
              "https://www.screener.in/company/{company}/#profit-loss",
              "Screenshot 09 (Ratios) — ROE row".
4. Question 10's answer MUST additionally contain
   "checklist": a list of objects
       {{"check":"...", "good":"...", "bad":"...", "proof":"..."}}.
5. The top-level object MUST contain:
   {{
     "rating": "STRONG" | "MODERATE" | "WEAK",
     "rating_reason": "short reason tied directly to the criteria above",
     "action": "INVEST" | "HOLD" | "SELL",
     "summary": "3–5 sentence executive summary",
     "answers": [ ... {n_q} answer objects as described ... ],
     "red_flags": ["..."]
   }}
6. "action" must map from rating exactly as:
   STRONG -> INVEST, MODERATE -> HOLD, WEAK -> SELL.
"""