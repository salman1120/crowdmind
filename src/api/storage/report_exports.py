"""Render private run results as local PDF and UTF-8 CSV downloads."""

import csv
import re
from collections import Counter
from html import escape
from io import BytesIO, StringIO
from pathlib import Path
from unicodedata import category
from urllib.parse import urlsplit

from reportlab.lib.colors import HexColor  # type: ignore[import-untyped]
from reportlab.lib.pagesizes import A4  # type: ignore[import-untyped]
from reportlab.lib.styles import ParagraphStyle  # type: ignore[import-untyped]
from reportlab.pdfbase import pdfmetrics  # type: ignore[import-untyped]
from reportlab.pdfbase.ttfonts import TTFont  # type: ignore[import-untyped]
from reportlab.pdfgen.canvas import Canvas  # type: ignore[import-untyped]
from reportlab.platypus import (  # type: ignore[import-untyped]
    Flowable,
    Paragraph,
    SimpleDocTemplate,
    Table,
    TableStyle,
)

from src.api.schemas.evidence import LEGACY_CITATION_SOURCES
from src.api.schemas.learner_models import LearnerResult, Understanding
from src.api.schemas.product import Citation, SimulationResult

ReportResult = SimulationResult | LearnerResult

FONT = "CrowdVera"
BOLD = "CrowdVeraBold"
DEVANAGARI = "CrowdDevanagari"
pdfmetrics.registerFont(TTFont(FONT, "Vera.ttf"))
pdfmetrics.registerFont(TTFont(BOLD, "VeraBd.ttf"))
pdfmetrics.registerFont(TTFont(DEVANAGARI, str(Path(__file__).parent.parent.joinpath("assets") / "fonts" / "NotoSansDevanagari-Regular.ttf")))

INK = HexColor("#19172b")
MUTED = HexColor("#5e5c73")
ACCENT = HexColor("#43269f")
RULE = HexColor("#e5e2ee")
SHADE = HexColor("#f4f0ff")
BODY = ParagraphStyle("Report body", fontName=FONT, fontSize=10, leading=15, textColor=INK, spaceAfter=7, shaping=True)
TITLE = ParagraphStyle("Report title", parent=BODY, fontName=BOLD, fontSize=25, leading=31, spaceAfter=9, keepWithNext=True)
SECTION = ParagraphStyle("Report section", parent=BODY, fontName=BOLD, fontSize=12, leading=17,
                         textColor=ACCENT, spaceBefore=13, spaceAfter=5, keepWithNext=True)
DETAIL = ParagraphStyle("Report detail", parent=BODY, fontSize=9, leading=13, textColor=MUTED)
CITATION_HEADING = ParagraphStyle("Report citation", parent=DETAIL, keepWithNext=True)
CELL = ParagraphStyle("Report table cell", parent=BODY, spaceAfter=0)
CELL_HEADER = ParagraphStyle("Report table header", parent=CELL, fontName=BOLD, fontSize=9, textColor=ACCENT)

# Keep each rupee amount in one font run so ReportLab shapes the full token with that font.
DEVA = re.compile(r"(\S*₹\S*|[\u0900-\u097f\u200c\u200d]+(?: [\u0900-\u097f\u200c\u200d]+)*)")
DASHES = str.maketrans({char: "-" for char in "‐‑‒–—−"})
HOST = re.compile(r"(?:[a-z0-9-]+\.)+[a-z][a-z0-9-]+", re.IGNORECASE)
FORMULA = re.compile(r"^[\s\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]*[=+\-@＝＋－＠]")

SOURCE_NAMES = {
    "youtube": "YouTube", "hacker_news": "Hacker News", "app_store": "App Store",
    "stack_exchange": "Stack Exchange", "bluesky": "Bluesky", "mastodon": "Mastodon",
    "founder": "Your data",
    **dict.fromkeys(LEGACY_CITATION_SOURCES, "Earlier source"),
}


def source_url(citation: Citation | None) -> str:
    """Return an allowlisted citation link suitable for exports."""
    if citation is None or citation.is_fixture or citation.source in ("founder", *LEGACY_CITATION_SOURCES):
        return ""
    url = citation.video_url
    if not url.isascii() or any(ord(char) <= 32 or ord(char) == 127 or char == "\\" for char in url):
        return ""
    try:
        parts = urlsplit(url)
        if (parts.scheme == "https" and HOST.fullmatch(parts.hostname or "")
                and parts.username is None and parts.port in (None, 443)):
            return url
    except ValueError:
        pass
    return ""


def csv_cell(value: str | int) -> str | int:
    """Escape spreadsheet formula prefixes in an exported text cell."""
    if isinstance(value, str) and (FORMULA.match(value) or value.startswith(("\t", "\r", "\n"))):
        return "'" + value
    return value


def report_csv(result: ReportResult) -> bytes:
    """Build a UTF-8 CSV report for a completed simulation."""
    buffer = StringIO(newline="")
    writer = csv.writer(buffer)
    rows: list[tuple[str | int, ...]]
    if isinstance(result, LearnerResult):
        writer.writerow(("persona_id", "name", "level", "initial_vote", "final_vote", "reason", "confused_sentence"))
        rows = [(i, learner.name, learner.level, learner.before.decision, learner.after.decision, learner.after.reason,
                 learner.after.confused_sentence or "") for i, learner in enumerate(result.learners, 1)]
    else:
        writer.writerow(("persona_id", "name", "initial_vote", "final_vote", "reason",
                         "citation_source", "citation_url", "citation_quote", "suggested_price"))
        initial = result.report.initial_votes if result.report else []
        suggested_price = result.report.better_offer.display_price if result.report else ""
        rows = [
            (i, customer.name, initial[i - 1] if len(initial) >= i else customer.decision, customer.decision,
             customer.reason, (customer.citation.source or "youtube") if customer.citation else "",
             source_url(customer.citation), (customer.citation.quote or "") if customer.citation else "", suggested_price)
            for i, customer in enumerate(result.customers, 1)
        ]
    for row in rows:
        writer.writerow(csv_cell(value) for value in row)
    return buffer.getvalue().encode("utf-8-sig")


def pdf_text(text: str) -> str:
    """Escape and format report text for ReportLab."""
    normalized = "".join(" " if char.isspace() else char for char in text.translate(DASHES)
                         if char.isspace() or category(char) != "Cc")
    return "".join(
        f'<font name="{DEVANAGARI}">{escape(piece)}</font>' if i % 2 else escape(piece)
        for i, piece in enumerate(DEVA.split(normalized))
    )


def paragraph(text: str, style: ParagraphStyle = BODY) -> Paragraph:
    """Build a PDF paragraph with the supplied text and style."""
    return Paragraph(pdf_text(text), style)


def tally_table(headers: tuple[str, ...], *rows: tuple[str, ...]) -> Table:
    """Return the PDF table comparing before and after vote tallies."""
    return Table(
        [[paragraph(cell, CELL_HEADER) for cell in headers], *[[paragraph(cell, CELL) for cell in row] for row in rows]],
        hAlign="LEFT", repeatRows=1, spaceAfter=7,
        style=TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), SHADE),
            ("LINEBELOW", (0, 0), (-1, -1), 0.5, RULE),
            ("LEFTPADDING", (0, 0), (-1, -1), 12),
            ("RIGHTPADDING", (0, 0), (-1, -1), 12),
            ("TOPPADDING", (0, 0), (-1, -1), 7),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ]),
    )


def citation_content(name: str, citation: Citation) -> list[Flowable]:
    """Build PDF flowables for one citation and its attribution."""
    label = SOURCE_NAMES.get(citation.source or "youtube", "Research source")
    pieces = [name, label]
    if citation.author:
        pieces.append(citation.author)
    if citation.license_name:
        pieces.append(citation.license_name)
    if citation.is_fixture:
        pieces.append("Demo fixture")
    url = source_url(citation)
    content: list[Flowable] = [paragraph(" | ".join(pieces), CITATION_HEADING if citation.quote or url else DETAIL)]
    if citation.quote:
        content.append(paragraph(citation.quote))
    if url:
        content.append(Paragraph(f'<a href="{escape(url, quote=True)}" color="#43269f"><u>Open source</u></a>', BODY))
    return content


def product_content(result: SimulationResult) -> list[Flowable]:
    """Build the PDF flowables for a product simulation."""
    count = len(result.customers)
    report = result.report
    rows = []
    if report:
        rows.append(("Before debate", f"{report.before.buy_count} of {count}", f"{report.before.buy_percent}%"))
    bought = report.after.buy_count if report else sum(customer.decision == "BUY" for customer in result.customers)
    after = "After bias recheck" if report and report.bias_flags else "After debate" if report else "Saved vote"
    rows.append((after, f"{bought} of {count}", f"{result.buyPercent}%"))
    content: list[Flowable] = [
        paragraph("Purchase intent", SECTION),
        tally_table(("Stage", "Would buy", "Share"), *rows),
        paragraph(f"Confidence range  {result.confidence_range.low_percent:g}% to {result.confidence_range.high_percent:g}% "
                  "| Simulated panel estimate", DETAIL),
    ]
    if report:
        content.append(paragraph("Objections", SECTION))
        content.extend(paragraph(f"{item.label} ({item.count} personas)") for item in report.objections)
        if not report.objections:
            content.append(paragraph("No objections recorded."))
        content.extend([paragraph("Better offer", SECTION), paragraph(report.better_offer.summary)])
        if report.better_offer.display_price:
            content.append(paragraph(f"Suggested price  {report.better_offer.display_price}"))
    content.append(paragraph("Citations", SECTION))
    for customer in result.customers:
        if customer.citation:
            content.extend(citation_content(customer.name, customer.citation))
    if all(customer.citation is None for customer in result.customers):
        content.append(paragraph("No citations recorded."))
    return content


def learner_content(result: LearnerResult) -> list[Flowable]:
    """Build the PDF flowables for a learner simulation."""
    before = Counter(row.before.decision for row in result.learners)
    after = Counter(row.after.decision for row in result.learners)
    statuses: tuple[Understanding, ...] = ("UNDERSTOOD", "PARTIAL", "LOST")
    content: list[Flowable] = [
        paragraph("Comprehension", SECTION),
        tally_table(("Stage", "Understood", "Partial", "Lost"),
                    ("Before debate", *[str(before[status]) for status in statuses]),
                    ("After debate", *[str(after[status]) for status in statuses])),
        paragraph("Suggested rewrite", SECTION), paragraph(result.rewrite.replacement), paragraph(result.rewrite.rationale),
        paragraph("Referenced sentences", SECTION),
    ]
    for learner in result.learners:
        if learner.after.confused_sentence:
            content.extend([paragraph(learner.name, DETAIL), paragraph(learner.after.confused_sentence)])
    if all(row.after.confused_sentence is None for row in result.learners):
        content.append(paragraph("No confusing sentences after debate."))
    return content


def report_footer(canvas: Canvas, _doc: SimpleDocTemplate) -> None:
    """Draw the standard report footer on a PDF page."""
    canvas.setStrokeColor(RULE)
    canvas.line(48, 38, A4[0] - 48, 38)
    canvas.setFillColor(MUTED)
    canvas.setFont(FONT, 8)
    canvas.drawString(48, 24, "Crowd Mind")
    canvas.drawRightString(A4[0] - 48, 24, str(canvas.getPageNumber()))


def report_pdf(
    title: str, result: ReportResult, *, demo_sources: list[tuple[str, str]] | None = None,
) -> bytes:
    """Render a completed simulation report to PDF bytes."""
    output = BytesIO()
    document = SimpleDocTemplate(output, pagesize=A4, leftMargin=48, rightMargin=48,
                                 topMargin=43, bottomMargin=56, title=title, author="Crowd Mind")
    mode = "Learner panel" if isinstance(result, LearnerResult) else "Product simulation"
    label = "RECORDED DEMO" if demo_sources is not None else "PRIVATE REPORT"
    content = [paragraph(f"{label}  /  {mode}", DETAIL), paragraph(title, TITLE)]
    content.extend(learner_content(result) if isinstance(result, LearnerResult) else product_content(result))
    if demo_sources:
        content.append(paragraph("Source context for this recorded example", DETAIL))
        for name, url in demo_sources:
            content.append(Paragraph(f'<link href="{escape(url, quote=True)}">{pdf_text(name)}</link>', DETAIL))
    document.build(content, onFirstPage=report_footer, onLaterPages=report_footer)
    return output.getvalue()
