import json
import re
import time
from google import genai
from google.genai import types
from PIL import Image
import io
from config import GEMINI_API_KEY, GEMINI_MODEL
from prompts import QUESTIONS, RATING_CRITERIA, PROMPT_TEMPLATE

# Initialize client with v1alpha for per-part media_resolution support
client = genai.Client(
    api_key=GEMINI_API_KEY,
    http_options={'api_version': 'v1alpha'}
)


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
        "summary": "The model returned an unparsable response. Manual review required.",
        "answers": [
            {"q": i + 1, "answer": "N/A", "proof": []}
            for i in range(len(QUESTIONS))
        ],
        "red_flags": [],
    }


def _build_image_part(image_path: str) -> types.Part:
    """Load an image and wrap it as a Part with high media resolution."""
    with open(image_path, "rb") as f:
        image_bytes = f.read()
    return types.Part.from_bytes(
        data=image_bytes,
        mime_type="image/png",
        media_resolution=types.MediaResolution.MEDIA_RESOLUTION_HIGH
    )


def analyze_company(company: str, image_paths: list) -> dict:
    """
    Analyze the company screenshots with Gemini.
    Uses high media resolution + high thinking level.
    Retries up to 3 times for temporary errors such as 503.
    """
    # Build content: all images as Parts with high resolution, then the text prompt
    content = [_build_image_part(p) for p in image_paths]

    prompt = PROMPT_TEMPLATE.format(
        n=len(image_paths),
        n_q=len(QUESTIONS),
        company=company,
        rating_criteria=RATING_CRITERIA,
        questions_block="\n".join(f"{i+1}. {q}" for i, q in enumerate(QUESTIONS)),
    )
    content.append(prompt)

    last_error = None
    for attempt in range(3):
        try:
            resp = client.models.generate_content(
                model=GEMINI_MODEL,
                contents=content,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    thinking_config=types.ThinkingConfig(
                        thinking_level="HIGH"
                    ),
                ),
            )

            try:
                data = _extract_json(resp.text)
            except Exception as parse_err:
                print(f"  ! JSON parse failed: {parse_err}")
                print(f"  Raw response (first 400 chars): {resp.text[:400]}")
                return _fallback(str(parse_err))

            if data.get("rating") not in ("STRONG", "MODERATE", "WEAK"):
                data["rating"] = "MODERATE"
            expected_action = {"STRONG": "INVEST", "MODERATE": "HOLD", "WEAK": "SELL"}[data["rating"]]
            data["action"] = expected_action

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
            last_error = e
            err_str = str(e)
            if "503" in err_str or "429" in err_str or "UNAVAILABLE" in err_str:
                wait = 2 ** attempt
                print(f"  ! Attempt {attempt + 1} failed ({type(e).__name__}), retrying in {wait}s...")
                time.sleep(wait)
            else:
                print(f"  ! Non-retryable error: {e}")
                return _fallback(str(e))

    print(f"  ! All retries failed: {last_error}")
    return _fallback(str(last_error))