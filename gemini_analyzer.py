import os
import json
import re
import ollama
from config import OLLAMA_MODEL
from prompts import QUESTIONS, RATING_CRITERIA, PROMPT_TEMPLATE
from forensic_linker import compute_forensic_links


def _extract_json(text: str) -> dict:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.MULTILINE)
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        return json.loads(match.group(0))
    return json.loads(text)


def _fallback(reason: str = "") -> dict:
    return {
        "rating": "MODERATE",
        "rating_reason": f"Analysis could not be parsed: {reason}",
        "action": "HOLD",
        "summary": "The local model returned an unparsable response. Manual review required.",
        "answers": [
            {"q": i + 1, "answer": "N/A", "proof": []}
            for i in range(len(QUESTIONS))
        ],
        "red_flags": [],
    }


def analyze_company(company: str, image_paths: list) -> dict:
    if not image_paths:
        return _fallback("No screenshots provided.")

    folder = os.path.dirname(image_paths[0])
    txt_path = os.path.join(folder, "screener_tables.txt")

    tables_text = ""
    if os.path.exists(txt_path):
        with open(txt_path, "r", encoding="utf-8") as f:
            tables_text = f.read()

    # Compute exact cross-statement forensic links in Python before calling the LLM
    forensic_report = compute_forensic_links(tables_text)
    print("      → Forensic links computed:\n        " + forensic_report.replace("\n", "\n        "))

    chart_images = [p for p in image_paths if "02_Chart" in os.path.basename(p)]
    if not chart_images and len(image_paths) > 1:
        chart_images = [image_paths[1]]

    prompt = PROMPT_TEMPLATE.format(
        n=len(image_paths),
        n_q=len(QUESTIONS),
        company=company,
        rating_criteria=RATING_CRITERIA,
        questions_block="\n".join(f"{i+1}. {q}" for i, q in enumerate(QUESTIONS)),
        forensic_links=forensic_report,
        tables_data=tables_text[:16000],
    )

    try:
        resp = ollama.chat(
            model=OLLAMA_MODEL,
            format="json",
            messages=[
                {
                    "role": "user",
                    "content": prompt,
                    "images": chart_images,
                }
            ],
            options={
                "num_ctx": 8192,
                "temperature": 0.1,
            },
        )

        raw_text = resp["message"]["content"]
        try:
            data = _extract_json(raw_text)
        except Exception as parse_err:
            print(f"  ! JSON parse failed: {parse_err}")
            return _fallback(str(parse_err))

        if data.get("rating") not in ("STRONG", "MODERATE", "WEAK"):
            data["rating"] = "MODERATE"
        data["action"] = {"STRONG": "INVEST", "MODERATE": "HOLD", "WEAK": "SELL"}[data["rating"]]

        if not isinstance(data.get("answers"), list):
            data["answers"] = []
        while len(data["answers"]) < len(QUESTIONS):
            data["answers"].append({"q": len(data["answers"]) + 1, "answer": "N/A", "proof": []})
        data["answers"] = data["answers"][:len(QUESTIONS)]

        for i, a in enumerate(data["answers"]):
            a.setdefault("q", i + 1)
            a.setdefault("answer", "N/A")
            if not isinstance(a.get("proof"), list):
                a["proof"] = [str(a["proof"])] if a.get("proof") else []

        data.setdefault("red_flags", [])
        data.setdefault("summary", "")
        data.setdefault("rating_reason", "")
        return data

    except Exception as e:
        print(f"  ! Local Ollama inference error: {e}")
        return _fallback(str(e))
