import os
import sys
import time

from config import OUTPUT_DIR
from excel_handler import read_companies, write_result, save
from screenshot_engine import capture_company
from gemini_analyzer import analyze_company
from pdf_generator import create_pdf
from otel_monitor import HardwareTelemetry


def format_duration(seconds):
    """Convert seconds to a readable string like '2m 15s'."""
    if seconds < 60:
        return f"{seconds:.1f}s"
    m = int(seconds // 60)
    s = seconds % 60
    return f"{m}m {s:.1f}s"


def process_one(company, telemetry: HardwareTelemetry):
    """Runs screenshots → Ollama → PDF for one company with OpenTelemetry tracing & hardware stats."""
    print(f"\n{'=' * 60}\n▶ {company}\n{'=' * 60}")
    telemetry.reset_window(company)

    t0 = time.time()

    with telemetry.tracer.start_as_current_span(f"analyze_{company}"):
        print("[1/3] Capturing screenshots...")
        t1 = time.time()
        with telemetry.tracer.start_as_current_span("capture_screenshots"):
            images = capture_company(company)
        t_screens = time.time() - t1
        print(f"      → {len(images)} images captured ({format_duration(t_screens)})")

        print("[2/3] Analyzing with Ollama...")
        t2 = time.time()
        with telemetry.tracer.start_as_current_span("ollama_inference"):
            analysis = analyze_company(company, images)
        t_gemini = time.time() - t2
        print(f"      → Rating: {analysis['rating']} | Verdict: {analysis['action']} "
              f"({format_duration(t_gemini)})")

        print("[3/3] Generating PDF...")
        t3 = time.time()
        with telemetry.tracer.start_as_current_span("generate_pdf"):
            pdf = create_pdf(company, analysis, images)
        t_pdf = time.time() - t3
        print(f"      → {pdf} ({format_duration(t_pdf)})")

    total = time.time() - t0
    hw = telemetry.get_summary()

    print(f"   ⏱  Total for this company: {format_duration(total)}")
    print(f"   📊 Hardware Peak (OTel): System CPU {hw['peak_sys_cpu']}% (Avg {hw['avg_sys_cpu']}%) | "
          f"System RAM {hw['peak_sys_ram_gb']} GB | "
          f"Ollama RAM {hw['peak_ollama_mb']} MB | Ollama CPU {hw['peak_ollama_cpu']}%")

    timings = {
        "screenshots": t_screens,
        "gemini": t_gemini,
        "pdf": t_pdf,
        "total": total,
        "hw": hw,
    }
    return analysis, pdf, timings


def run_single_mode(telemetry: HardwareTelemetry) -> str:
    """User types one company name at runtime. Returns the company name for graph naming."""
    company = input("\nEnter the company name: ").strip()
    if not company:
        print("❌ Company name cannot be empty.")
        return ""

    overall_start = time.time()
    try:
        analysis, pdf, timings = process_one(company, telemetry)
        overall = time.time() - overall_start
        hw = timings["hw"]
        print(f"\n✅ Done. Rating: {analysis['rating']}  |  Action: {analysis['action']}")
        print(f"   PDF: {pdf}")
        print(f"\n⏱  TOTAL EXECUTION TIME: {format_duration(overall)}")
        print(f"     └─ Screenshots: {format_duration(timings['screenshots'])}")
        print(f"     └─ Ollama:      {format_duration(timings['gemini'])}")
        print(f"     └─ PDF:         {format_duration(timings['pdf'])}")
        print(f"\n📊 OPENTELEMETRY HARDWARE SUMMARY:")
        print(f"     └─ Peak Ollama RAM:  {hw['peak_ollama_mb']} MB")
        print(f"     └─ Peak Ollama CPU:  {hw['peak_ollama_cpu']}%")
        print(f"     └─ Peak System RAM:  {hw['peak_sys_ram_gb']} GB / 13.8 GB")
        print(f"     └─ Peak System CPU:  {hw['peak_sys_cpu']}% (Avg: {hw['avg_sys_cpu']}%)")
        print(f"     └─ OTel Metrics Log: {telemetry.log_path}")
    except Exception as e:
        overall = time.time() - overall_start
        print(f"❌ Failed after {format_duration(overall)}: {e}")

    return company


def run_batch_mode(telemetry: HardwareTelemetry) -> str:
    """User provides Excel file with multiple companies. Returns batch label for graph naming."""
    path = input("\nEnter the Excel file path (e.g. input/companies.xlsx): ").strip().strip('"')
    if not os.path.exists(path):
        print(f"❌ File not found: {path}")
        return ""

    batch_label = os.path.splitext(os.path.basename(path))[0]
    companies, wb, ws = read_companies(path)
    print(f"\nLoaded {len(companies)} companies from {path}")

    batch_start = time.time()
    all_timings = []
    succeeded = 0
    failed = 0

    for idx, (row_idx, name) in enumerate(companies, start=1):
        try:
            analysis, pdf, timings = process_one(name, telemetry)
            write_result(ws, row_idx, analysis["rating"], analysis["summary"], pdf)
            save(wb, path)
            print(f"✅ Saved row {row_idx}: {name} → {analysis['rating']} / {analysis['action']}")
            all_timings.append(timings)
            succeeded += 1
        except Exception as e:
            print(f"❌ Failed {name}: {e}")
            ws.cell(row=row_idx, column=2, value="ERROR")
            save(wb, path)
            failed += 1
        time.sleep(3)

    batch_total = time.time() - batch_start

    # ---- Summary ----
    print(f"\n{'=' * 60}")
    print("  BATCH COMPLETE")
    print(f"{'=' * 60}")
    print(f"  Companies: {succeeded} succeeded, {failed} failed (out of {len(companies)})")
    print(f"  Excel updated: {path}")
    print(f"  PDFs in:       {os.path.join(OUTPUT_DIR, 'pdfs')}")
    print(f"  OTel Log in:   {telemetry.log_path}")
    print(f"\n  ⏱  TOTAL BATCH TIME: {format_duration(batch_total)}")

    if all_timings:
        avg_screens = sum(t["screenshots"] for t in all_timings) / len(all_timings)
        avg_gemini  = sum(t["gemini"]      for t in all_timings) / len(all_timings)
        avg_pdf     = sum(t["pdf"]         for t in all_timings) / len(all_timings)
        avg_total   = sum(t["total"]       for t in all_timings) / len(all_timings)
        max_ollama_ram = max(t["hw"]["peak_ollama_mb"] for t in all_timings)
        max_sys_cpu    = max(t["hw"]["peak_sys_cpu"]   for t in all_timings)

        print(f"\n  Average per company:")
        print(f"     └─ Screenshots:     {format_duration(avg_screens)}")
        print(f"     └─ Ollama:          {format_duration(avg_gemini)}")
        print(f"     └─ PDF:             {format_duration(avg_pdf)}")
        print(f"     └─ Total:           {format_duration(avg_total)}")
        print(f"     └─ Max Ollama RAM:  {max_ollama_ram} MB")
        print(f"     └─ Max System CPU:  {max_sys_cpu}%")

    return batch_label


def main():
    print("=" * 60)
    print("  Screener AI Agent (with OpenTelemetry Hardware Monitor)")
    print("=" * 60)
    print("  How many companies do you want to analyze?")
    print("    Enter 1        → single company (you type the name)")
    print("    Enter 2 or more → batch mode (upload Excel file)")

    while True:
        choice = input("\nYour choice: ").strip()
        if not choice.isdigit():
            print("  ⚠ Please enter a number.")
            continue
        n = int(choice)
        if n < 1:
            print("  ⚠ Must be at least 1.")
            continue
        break

    telemetry = HardwareTelemetry()
    telemetry.start()
    graph_tag = ""
    try:
        if n == 1:
            graph_tag = run_single_mode(telemetry)
        else:
            print(f"\n→ Batch mode selected ({n} companies expected).")
            graph_tag = run_batch_mode(telemetry)
    finally:
        if graph_tag:
            graph_path = telemetry.save_full_run_graph(graph_tag)
            if graph_path:
                print(f"\n📈 Hardware Graph saved: {graph_path}")
        telemetry.stop()


if __name__ == "__main__":
    main()
