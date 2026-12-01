import os

# ---- Local LLM (Ollama) ----
OLLAMA_MODEL = "qwen2.5vl:3b"   # Runs smoothly in ~3.2 GB RAM on Ryzen 7 7730U

# ---- Paths ----
BASE_DIR       = os.path.dirname(os.path.abspath(__file__))
PROFILE_DIR    = os.path.join(BASE_DIR, "screener_browser_profile")
OUTPUT_DIR     = os.path.join(BASE_DIR, "output")
SCREENSHOT_DIR = os.path.join(OUTPUT_DIR, "screenshots")
PDF_DIR        = os.path.join(OUTPUT_DIR, "pdfs")

for d in (OUTPUT_DIR, SCREENSHOT_DIR, PDF_DIR, PROFILE_DIR):
    os.makedirs(d, exist_ok=True)

# ---- Browser ----
HEADLESS = False
