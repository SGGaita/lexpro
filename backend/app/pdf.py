"""Fee note PDF on the firm's letterhead (issue #7). Pure Python (ReportLab)."""
import io
from decimal import Decimal

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

INK = colors.HexColor("#1B2333")
MUTED = colors.HexColor("#6B7280")
RULE = colors.HexColor("#D1D5DB")


def _kes(v) -> str:
    return f"KES {Decimal(v or 0):,.2f}"


def _date(d) -> str:
    return d.strftime("%d %b %Y") if d else "—"


def _hex(color: str, fallback: str = "#D4A843"):
    try:
        return colors.HexColor(color if color and color.startswith("#") and len(color) in (4, 7) else fallback)
    except ValueError:
        return colors.HexColor(fallback)


def _esc(text) -> str:
    return (str(text or "")).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def render_fee_note(tenant, invoice, client, out) -> bytes:
    """``out`` is the InvoiceOut (status, balance, payments with names)."""
    buf = io.BytesIO()
    accent = _hex(tenant.color)
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=16 * mm, bottomMargin=18 * mm,
                            title=f"Fee note {invoice.number}", author=tenant.name)
    ss = getSampleStyleSheet()
    body = ParagraphStyle("body", parent=ss["Normal"], fontName="Helvetica", fontSize=9.5, leading=13, textColor=INK)
    small = ParagraphStyle("small", parent=body, fontSize=8.5, textColor=MUTED, leading=11)
    firm = ParagraphStyle("firm", parent=body, fontName="Helvetica-Bold", fontSize=17, leading=21, textColor=INK)
    right = ParagraphStyle("right", parent=body, alignment=TA_RIGHT)
    title = ParagraphStyle("title", parent=right, fontName="Helvetica-Bold", fontSize=15, leading=19, textColor=accent)

    story = []

    # Letterhead
    head = Table([[
        [Paragraph(_esc(tenant.name), firm),
         Paragraph(_esc(" · ".join(x for x in [tenant.specialty, tenant.location] if x)), small)],
        [Paragraph("FEE NOTE", title), Paragraph(f"<b>{_esc(invoice.number)}</b>", right)],
    ]], colWidths=[110 * mm, 64 * mm])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                              ("LINEBELOW", (0, 0), (-1, 0), 2, accent),
                              ("BOTTOMPADDING", (0, 0), (-1, 0), 8)]))
    story += [head, Spacer(1, 7 * mm)]

    # Bill-to and dates
    to = [Paragraph("<b>Bill to</b>", small)]
    if client:
        to.append(Paragraph(f"<b>{_esc(client.name)}</b>", body))
        for line in (client.contact, client.address, client.email, client.phone):
            if line:
                to.append(Paragraph(_esc(line), body))
    else:
        to.append(Paragraph("—", body))
    dates = Table([
        [Paragraph("Issued", small), Paragraph(_date(invoice.issued), right)],
        [Paragraph("Due", small), Paragraph(_date(invoice.due), right)],
        [Paragraph("Status", small), Paragraph(f"<b>{_esc(out.status)}</b>", right)],
    ], colWidths=[22 * mm, 42 * mm])
    meta = Table([[to, dates]], colWidths=[110 * mm, 64 * mm])
    meta.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story += [meta, Spacer(1, 8 * mm)]

    if invoice.voided_at:
        story += [Paragraph(f"<font color='#B91C1C'><b>VOID</b> — {_esc(invoice.void_reason)}</font>", body),
                  Spacer(1, 4 * mm)]

    # Lines
    rows = [["Description", "Hrs / qty", "Rate", "Amount"]]
    for it in invoice.items:
        rows.append([Paragraph(_esc(it.description), body), f"{it.hours:g}", _kes(it.rate), _kes(it.amount)])
    rows += [
        ["", "", "Subtotal", _kes(invoice.subtotal)],
        ["", "", f"VAT {Decimal(invoice.vat_rate):g}%", _kes(invoice.vat_amount)],
        ["", "", "Total", _kes(invoice.amount)],
        ["", "", "Paid", _kes(invoice.paid)],
        ["", "", "Balance due", _kes(out.balance)],
    ]
    n = len(invoice.items)
    lines = Table(rows, colWidths=[92 * mm, 20 * mm, 30 * mm, 32 * mm], repeatRows=1)
    lines.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8.5),
        ("TEXTCOLOR", (0, 0), (-1, 0), MUTED),
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, INK),
        ("FONT", (0, 1), (-1, -1), "Helvetica", 9.5),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 1), (-1, n), 0.25, RULE),
        ("LINEABOVE", (2, n + 1), (-1, n + 1), 0.8, INK),
        ("FONT", (2, n + 3), (-1, n + 3), "Helvetica-Bold", 10),
        ("FONT", (2, n + 5), (-1, n + 5), "Helvetica-Bold", 11),
        ("TEXTCOLOR", (2, n + 5), (-1, n + 5), accent),
        ("LINEABOVE", (2, n + 5), (-1, n + 5), 0.8, INK),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story += [lines, Spacer(1, 8 * mm)]

    if out.payments:
        prow = [["Payments received", "Method", "Reference", "Amount"]]
        for p in out.payments:
            prow.append([_date(p.paid_on), p.method, _esc(p.reference or "—"), _kes(p.amount)])
        ptable = Table(prow, colWidths=[52 * mm, 36 * mm, 54 * mm, 32 * mm])
        ptable.setStyle(TableStyle([
            ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8.5), ("TEXTCOLOR", (0, 0), (-1, 0), MUTED),
            ("LINEBELOW", (0, 0), (-1, 0), 0.5, RULE), ("FONT", (0, 1), (-1, -1), "Helvetica", 9),
            ("ALIGN", (-1, 0), (-1, -1), "RIGHT"),
        ]))
        story += [ptable, Spacer(1, 6 * mm)]

    if invoice.notes:
        story += [Paragraph("<b>Notes</b>", small), Paragraph(_esc(invoice.notes).replace("\n", "<br/>"), body)]

    def footer(canvas, _doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(18 * mm, 10 * mm, f"{tenant.name} · Fee note {invoice.number}")
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {_doc.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
