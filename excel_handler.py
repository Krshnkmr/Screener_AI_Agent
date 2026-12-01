import os
from openpyxl import load_workbook
from openpyxl.styles import PatternFill, Font

RATING_FILL = {
    "STRONG":   PatternFill("solid", fgColor="C6EFCE"),   # green
    "MODERATE": PatternFill("solid", fgColor="FFEB9C"),   # yellow
    "WEAK":     PatternFill("solid", fgColor="FFC7CE"),   # red
}

def read_companies(filepath):
    """Expects: row1 headers [Company, Rating, Summary, PDF]. Company in col A."""
    wb = load_workbook(filepath)
    ws = wb.active
    # Ensure headers exist
    if ws["B1"].value != "Rating":   ws["B1"].value = "Rating"
    if ws["C1"].value != "Summary":  ws["C1"].value = "Summary"
    if ws["D1"].value != "PDF":      ws["D1"].value = "PDF"
    for c in ("A1","B1","C1","D1"):
        ws[c].font = Font(bold=True)
    companies = []
    for row in ws.iter_rows(min_row=2, values_only=False):
        name = row[0].value
        if name:
            companies.append((row[0].row, str(name).strip()))
    return companies, wb, ws

def write_result(ws, row_idx, rating, summary, pdf_path):
    ws.cell(row=row_idx, column=2, value=rating)
    ws.cell(row=row_idx, column=3, value=summary)
    ws.cell(row=row_idx, column=4, value=pdf_path)
    fill = RATING_FILL.get(rating)
    if fill:
        ws.cell(row=row_idx, column=2).fill = fill
        ws.cell(row=row_idx, column=2).font = Font(bold=True)

def save(wb, path):
    wb.save(path)