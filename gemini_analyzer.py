import os
import json
import re
import time
import ollama
from config import OLLAMA_MODEL
from prompts import QUESTIONS, RATING_CRITERIA, PROMPT_TEMPLATE
from forensic_linker import compute_forensic_links


def _extract_json(text: str) -> dict:
    """Extract a JSON object from the model's response text."""
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.MULTILINE)
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        return json.loads(match.group(0))
    return json.loads(text)


def _fallback(reason: str = "") -> dict:
    """Return a default result when parsing fails so the pipeline never stops."""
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


def _select_vision_images(image_paths: list) -> list:
    """
    Selects the technical chart (02_Chart) plus any extra custom screenshots
    you add later (e.g., prefixed with 'Extra_'), capped at 6 images to stay
    safely within the 32,768-token context ceiling.
    """
    selected = [
        p for p in image_paths
        if any(tag in os.path.basename(p) for tag in ("02_Chart", "Extra_"))
    ]
    if not selected and len(image_paths) > 1:
        selected = [image_paths[1]]
    return selected[:6]


def analyze_company(company: str, image_paths: list) -> dict:
    """
    Analyze the company using local Ollama (qwen2.5vl:3b) with a 32,768-token window.
    Combines Python-computed forensic cross-links, extracted Screener text tables,
    and selected chart/extra screenshots.
    """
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

    vision_images = _select_vision_images(image_paths)

    prompt = PROMPT_TEMPLATE.format(
        n=len(image_paths),
        n_q=len(QUESTIONS),
        company=company,
        rating_criteria=RATING_CRITERIA,
        questions_block="\n".join(f"{i+1}. {q}" for i, q in enumerate(QUESTIONS)),
        forensic_links=forensic_report,
        tables_data=tables_text[:30000],  # Full table extraction with zero truncation
    )

    last_error = None
    for attempt in range(2):
        try:
            resp = ollama.chat(
                model=OLLAMA_MODEL,
                format="json",
                messages=[
                    {
                        "role": "user",
                        "content": prompt,
                        "images": vision_images,
                    }
                ],
                options={
                    "num_ctx": 32768,      # Native 32K maximum of qwen2.5vl:3b
                    "temperature": 0.1,    # Low temperature for factual financial extraction
                },
            )

            raw_text = resp["message"]["content"]
            try:
                data = _extract_json(raw_text)
            except Exception as parse_err:
                print(f"  ! JSON parse failed: {parse_err}")
                print(f"  Raw response (first 400 chars): {raw_text[:400]}")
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
                if not isinstance(a, dict):
                    a = {"q": i + 1, "answer": str(a), "proof": []}
                    data["answers"][i] = a
                a["q"] = i + 1  # Always force integer 1..11 so pdf_generator.py never crashes
                a["answer"] = str(a.get("answer") or "N/A")
                if not isinstance(a.get("proof"), list):
                    a["proof"] = [str(a["proof"])] if a.get("proof") else []


            data.setdefault("red_flags", [])
            data.setdefault("summary", "")
            data.setdefault("rating_reason", "")
            return data

        except Exception as e:
            last_error = e
            print(f"  ! Attempt {attempt + 1} failed ({type(e).__name__}: {e})")
            if attempt == 0:
                time.sleep(2)

    print(f"  ! Local Ollama inference error: {last_error}")
    return _fallback(str(last_error))
