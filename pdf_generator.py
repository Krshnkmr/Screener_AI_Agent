import os
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors
from reportlab.lib.units import cm
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, Image as RLImage,
)
from prompts import QUESTIONS
from config import PDF_DIR

RATING_COLORS = {
    "STRONG":   colors.HexColor("#1b8a3a"),
    "MODERATE": colors.HexColor("#d18f00"),
    "WEAK":     colors.HexColor("#c0392b"),
}
ACTION_COLORS = {
    "INVEST": colors.HexColor("#1b8a3a"),
    "HOLD":   colors.HexColor("#d18f00"),
    "SELL":   colors.HexColor("#c0392b"),
}


def _proof_html(proof_list):
    if not proof_list:
        return ""
    items = "<br/>".join(f"• {p}" for p in proof_list)
    return f'<br/><font size=8 color="#555555"><i>Proof:</i><br/>{items}</font>'


def create_pdf(company, analysis, image_paths):
    path = os.path.join(PDF_DIR, f"{company.replace(' ', '_')}_report.pdf")
    doc = SimpleDocTemplate(
        path, pagesize=A4,
        leftMargin=2 * cm, rightMargin=2 * cm, topMargin=2 * cm, bottomMargin=2 * cm,
    )
    styles = getSampleStyleSheet()
    title = ParagraphStyle("T", parent=styles["Title"], fontSize=18, spaceAfter=6)
    h = ParagraphStyle("H", parent=styles["Heading2"], fontSize=12, spaceBefore=10)
    body = ParagraphStyle("B", parent=styles["Normal"], fontSize=10, leading=14)

    story = [
        Paragraph(f"{company} — AI Fundamental Analysis", title),
        Paragraph("Source: Screener.in & Trendlyne screenshots · Model: Local Ollama", body),
        Spacer(1, 12),
    ]

    # ---- Rating + Action banner ----
    rating = analysis["rating"]
    action = analysis["action"]

    rating_tbl = Table(
        [[f"FUNDAMENTALS:  {rating}", f"VERDICT:  {action}"]],
        colWidths=[8 * cm, 8 * cm],
    )
    rating_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, 0), RATING_COLORS[rating]),
        ("BACKGROUND", (1, 0), (1, 0), ACTION_COLORS[action]),
        ("TEXTCOLOR",  (0, 0), (-1, -1), colors.white),
        ("ALIGN",      (0, 0), (-1, -1), "CENTER"),
        ("FONTSIZE",   (0, 0), (-1, -1), 15),
        ("FONTNAME",   (0, 0), (-1, -1), "Helvetica-Bold"),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
    ]))
    story += [rating_tbl, Spacer(1, 10)]

    if analysis.get("rating_reason"):
        story.append(Paragraph(f"<b>Why this rating:</b> {analysis['rating_reason']}", body))
        story.append(Spacer(1, 8))

    if analysis.get("summary"):
        story.append(Paragraph("<b>Executive Summary</b>", h))
        story.append(Paragraph(analysis["summary"], body))
        story.append(Spacer(1, 10))

    if analysis.get("red_flags"):
        story.append(Paragraph("<b>Red Flags</b>", h))
        for rf in analysis["red_flags"]:
            story.append(Paragraph(f"• {rf}", body))
        story.append(Spacer(1, 10))

    # ---- Q&A ----
    story.append(Paragraph("Detailed Analysis (11 Questions)", h))
    for item in analysis["answers"]:
        qn = item["q"]
        q_text = QUESTIONS[qn - 1] if 0 < qn <= len(QUESTIONS) else ""
        story.append(Paragraph(f"<b>Q{qn}. {q_text}</b>", body))
        story.append(Paragraph(item.get("answer", "N/A"), body))
        if item.get("proof"):
            story.append(Paragraph(_proof_html(item["proof"]), body))

        # Q10 checklist table
        if isinstance(item.get("checklist"), list) and item["checklist"]:
            data = [["Check", "Good", "Bad", "Proof"]]
            for row in item["checklist"]:
                if isinstance(row, dict):
                    data.append([
                        Paragraph(str(row.get("check", "")), body),
                        Paragraph(str(row.get("good", "")), body),
                        Paragraph(str(row.get("bad", "")), body),
                        Paragraph(str(row.get("proof", "")), body),
                    ])
            if len(data) > 1:
                tbl = Table(data, colWidths=[4 * cm, 4 * cm, 4 * cm, 4 * cm])
                tbl.setStyle(TableStyle([
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eeeeee")),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                ]))
                story += [tbl, Spacer(1, 6)]

        story.append(Spacer(1, 8))

    # ---- Appendix images (Includes all 10 Screener + 11th Trendlyne ROE screenshot) ----
    story.append(PageBreak())
    story.append(Paragraph("Appendix — Source Screenshots", h))
    for p in image_paths:
        try:
            img = RLImage(p)
            ratio = 16 * cm / img.imageWidth
            img.drawWidth = 16 * cm
            img.drawHeight = img.imageHeight * ratio
            story += [img, Spacer(1, 8)]
        except Exception:
            pass

    doc.build(story)
    return path
