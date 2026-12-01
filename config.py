import os

# ---- API ----
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "Your API Key")
GEMINI_MODEL   = "gemini-3.6-flash"   # fast + vision; switch to gemini-2.5-pro if needed

# ---- Paths ----
BASE_DIR         = os.path.dirname(os.path.abspath(__file__))
PROFILE_DIR      = os.path.join(BASE_DIR, "screener_browser_profile")
OUTPUT_DIR       = os.path.join(BASE_DIR, "output")
SCREENSHOT_DIR   = os.path.join(OUTPUT_DIR, "screenshots")
PDF_DIR          = os.path.join(OUTPUT_DIR, "pdfs")

for d in (OUTPUT_DIR, SCREENSHOT_DIR, PDF_DIR, PROFILE_DIR):
    os.makedirs(d, exist_ok=True)

# ---- Browser ----
HEADLESS = False