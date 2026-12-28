"""Step 3: write the files. The check sheet is internal. The PDF is for the customer."""

from datetime import date
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

INK = colors.HexColor("#1f2a37")
MUTED = colors.HexColor("#5b6776")
ACCENT = colors.HexColor("#0f5c5c")
LINE = colors.HexColor("#d5dbe1")


def _amount(x: str) -> str:
    return f"{Decimal(x):,.2f}"


def _unit(x: str) -> str:
    """At least two decimals, but never hide a third one."""
    value = Decimal(x)
    places = max(2, -value.normalize().as_tuple().exponent)
    return f"{value:,.{places}f}"


class _Money(float):
    """A price or amount in the check sheet: still a number, so Excel can add it up."""
    FORMAT = "#,##0.00######"  # the same rule as _unit


def _day(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day} {d:%B %Y}"


def _safe(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;")


def write_pdf(draft: dict, number: str, path: Path, approved: bool) -> None:
    body = ParagraphStyle("body", fontName="Helvetica", fontSize=9.5, leading=13.5, textColor=INK)
    small = ParagraphStyle("small", parent=body, fontSize=8.5, leading=12, textColor=MUTED)
    label = ParagraphStyle("label", parent=small, fontName="Helvetica-Bold", textColor=ACCENT)
    right = ParagraphStyle("right", parent=body, alignment=TA_RIGHT)
    head = ParagraphStyle("head", parent=body, fontName="Helvetica-Bold", textColor=colors.white)
    head_right = ParagraphStyle("head_right", parent=head, alignment=TA_RIGHT)
    big = ParagraphStyle("big", parent=right, fontName="Helvetica-Bold", fontSize=12, leading=16)
    P = lambda text, style=body: Paragraph(_safe(text), style)  # noqa: E731

    seller, customer, cur = draft["seller"], draft["customer"], draft["currency"]
    title = ParagraphStyle("title", parent=body, fontName="Helvetica-Bold", fontSize=22, leading=26, alignment=TA_RIGHT)
    company = ParagraphStyle("company", parent=body, fontName="Helvetica-Bold", fontSize=12, leading=16)
    width = 174 * mm

    top = Table([[[P(seller["name"], company), P(seller["address"], small), P(seller["email"], small)],
                  [P("QUOTATION", title)]]], colWidths=[width * 0.6, width * 0.4])
    top.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, 0), 1.2, ACCENT),
                             ("BOTTOMPADDING", (0, 0), (-1, 0), 10), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                             ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))

    facts = [("Quotation no.", number), ("Date", _day(draft["date"])), ("Valid until", _day(draft["valid_until"]))]
    fact_table = Table([[P(k, small), P(v)] for k, v in facts], colWidths=[28 * mm, 45 * mm])
    fact_table.setStyle(TableStyle([("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
    who = Table([[[P("TO", label), P(customer["name"], company), P(customer["contact"]), P(customer["address"]),
                   P(customer["email"], small)], fact_table]], colWidths=[width - 76 * mm, 76 * mm])
    who.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))

    rows = [[P("Item", head), P("Description", head), P("Quantity", head_right), P(f"Unit price ({cur})", head_right),
             P(f"Amount ({cur})", head_right)]]
    for n, x in enumerate(draft["lines"], 1):
        rows.append([P(str(n)), [P(x["name"]), P(f"{x['code']}, {x['cartons']} cartons", small)],
                     P(f"{x['quantity']:,}", right), P(_unit(x["unit_price"]), right), P(_amount(x["amount"]), right)])
    count = len(rows)
    freight = draft["freight"]
    rows += [["", "", P("Goods total", right), "", P(_amount(draft["goods_total"]), right)],
             ["", "", P(f"{freight['label']} to {draft['place']}", right), "", P(_amount(freight["amount"]), right)],
             ["", "", P(f"Total ({cur})", big), "", P(_amount(draft["total"]), big)]]
    items = Table(rows, colWidths=[12 * mm, 70 * mm, 24 * mm, 34 * mm, 34 * mm], repeatRows=1)
    items.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), ACCENT), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 1), (-1, count - 1), 0.5, LINE), ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6), ("LINEABOVE", (2, -1), (-1, -1), 1, INK),
        *[("SPAN", (0, r), (1, r)) for r in range(count, count + 3)],
        *[("SPAN", (2, r), (3, r)) for r in range(count, count + 3)],
    ]))

    terms = [
        ("Price term", f"CPT {draft['place']}, Incoterms 2020. Import duty and tax are not included."),
        ("Payment", customer["payment"]),
        ("Lead time", f"About {draft['lead_days']} days after we receive the deposit or payment."),
        ("Ship from", seller["port"]),
    ]
    term_table = Table([[P("TERMS", label), ""], *[[P(k, small), P(v)] for k, v in terms]], colWidths=[28 * mm, width - 28 * mm])
    term_table.setStyle(TableStyle([("LEFTPADDING", (0, 0), (0, -1), 0), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                    ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))

    def page(canvas, _doc) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(18 * mm, 10 * mm, "Sample document. All companies, people, products and prices are fictional.")
        if not approved:
            canvas.setFillColor(colors.Color(0.75, 0.1, 0.1, alpha=0.13))
            canvas.setFont("Helvetica-Bold", 78)
            canvas.translate(A4[0] / 2, A4[1] / 2)
            canvas.rotate(40)
            canvas.drawCentredString(0, 0, "DRAFT")
            canvas.setFont("Helvetica-Bold", 20)
            canvas.drawCentredString(0, -30, "NOT APPROVED")
        canvas.restoreState()

    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                            bottomMargin=18 * mm, title=f"Quotation {number}", author=seller["name"])
    doc.build([top, Spacer(1, 7 * mm), who, Spacer(1, 7 * mm), items, Spacer(1, 7 * mm), term_table], onFirstPage=page, onLaterPages=page)


def write_check_sheet(record: dict, path: Path) -> None:
    """Internal file: what the AI read, what the ERP said, and how each cost was worked out."""
    draft = record["draft"]
    book = Workbook()

    def sheet(title: str, widths: list[int], rows: list[list]) -> None:
        ws = book.create_sheet(title)
        ws.append(["INTERNAL. Do not send to the customer."])
        ws["A1"].font = Font(bold=True, color="B42318")
        for row in rows:
            ws.append(row)
            for cell in ws[ws.max_row]:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
                if isinstance(cell.value, str):
                    cell.data_type = "s"  # words from a message are never a formula
                elif isinstance(cell.value, _Money):
                    cell.number_format = _Money.FORMAT
        for cell in ws[2]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="0F5C5C")
        for column, width in zip("ABCDEFGHIJ", widths):
            ws.column_dimensions[column].width = width
        ws.freeze_panes = "A3"

    book.remove(book.active)
    sheet("1 Sources", [26, 44, 70], [
        ["Field", "Value", "Where it came from"],
        ["Message", record["message"], "the boss"],
        ["Read by", record["reader"], ""],
        *draft["trace"],
        ["Approval", record["approved_by"] or "not approved yet", record["approved_at"] or ""],
    ])
    sheet("2 Prices", [14, 36, 10, 12, 12, 13, 13, 14], [
        ["Code", "Product", "Quantity", "Unit price", "List price", "Lowest price", "Vs list (%)", "Amount"],
        *[[x["code"], x["name"], x["quantity"], _Money(x["unit_price"]), _Money(x["list_price"]), _Money(x["floor_price"]),
           round(float((Decimal(x["unit_price"]) / Decimal(x["list_price"]) - 1) * 100), 1), _Money(x["amount"])]
          for x in draft["lines"]],
        ["", "Goods total", "", "", "", "", "", _Money(draft["goods_total"])],
    ])
    freight = draft["freight"]
    sheet("3 Freight", [26, 16, 14, 14, 60], [
        ["Item", "Cartons", "Weight (kg)", "CBM", "How it was worked out"],
        *[[x["code"], x["cartons"], float(x["kg"]), float(x["cbm"]), ""] for x in draft["lines"]],
        [f"{freight['label']} to {draft['place']}", "", "", "", freight["working"]],
        ["Freight (USD)", _Money(freight["amount"]), "", "", ""],
        ["Total (USD)", _Money(draft["total"]), "", "", ""],
    ])
    if record.get("advice"):
        rows = [["Code", "What", "Price", "Reason or source"]]
        for a in record["advice"]:
            rows += [[a["code"], f"Option: {o['key']}", _Money(o["price"]), o["en"]] for o in a["options"]]
            rows += [[a["code"], f"Competitor: {c['company']}", _Money(c["price"]),
                      f"{c['date']}, {c['source']}" + ("" if c["usable"] else f". Not compared: {c['en']}")] for c in a["competitors"]]
            rows += [[a["code"], f"Tip: {t['en'][0]}", _Money(t["price"]) if t["price"] else "", f"{t['en'][1]} {t['en'][2]} {t['source']}"]
                     for t in a["tips"]]
        sheet("4 Price advice", [14, 44, 10, 90], rows)
    book.save(path)
