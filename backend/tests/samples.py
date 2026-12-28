"""Fictional resumes for tests."""

import io

from docx import Document
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Table

LINES = [
    "Ana Kovac",
    "Senior Backend Engineer",
    "ana@example.com | +49 151 2345 6789 | linkedin.com/in/anakovac",
    "",
    "SUMMARY",
    "Backend engineer with eight years of experience in payment systems.",
    "",
    "EXPERIENCE",
    "Northwind Pay",
    "Senior Backend Engineer | Berlin   Mar 2021 - Present",
    "- Cut settlement latency by 40% by moving batch jobs to streaming",
    "- Led a team of 5 engineers",
    "Fabrikam GmbH",
    "Software Engineer   06/2017 - 02/2021",
    "- Built the invoicing API used by 300 merchants",
    "",
    "EDUCATION",
    "BSc Computer Science, University of Zagreb   2013 - 2017",
    "",
    "SKILLS",
    "Languages: Python, Go, SQL",
    "Tools: PostgreSQL, Kafka, C++",
    "",
    "CERTIFICATIONS",
    "AWS Certified Developer",
]


def pdf(lines: list[str] = LINES) -> bytes:
    out = io.BytesIO()
    page = canvas.Canvas(out, pagesize=A4)
    y = 800
    for line in lines:
        page.drawString(50, y, line)
        y -= 16
    page.save()
    return out.getvalue()


def docx(lines: list[str] = LINES) -> bytes:
    doc = Document()
    for line in lines:
        if line.startswith("- "):
            doc.add_paragraph(line[2:], style="List Bullet")
        else:
            doc.add_paragraph(line)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def designed_pdf(hanging: bool = True, bullet: str = "•") -> bytes:
    """Laid out by a program: long lines wrap, dates are on the right, and symbols come from
    fonts that name them by number only."""
    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=A4, leftMargin=50, rightMargin=50)
    text = ParagraphStyle("text", fontName="Helvetica", fontSize=10, leading=13)
    bold = ParagraphStyle("bold", parent=text, fontName="Helvetica-Bold")
    heading = ParagraphStyle("heading", parent=bold, fontSize=12, leading=16, spaceBefore=8)
    right = ParagraphStyle("right", parent=text, alignment=2)
    point = ParagraphStyle(
        "point", parent=text, leftIndent=14 if hanging else 0, bulletIndent=2 if hanging else 0
    )

    def item(value: str) -> Paragraph:
        if hanging:
            return Paragraph(value, point, bulletText=bullet)
        return Paragraph(f"{bullet} {value}", point)

    def dated(value: str, dates: str) -> Table:
        row = Table([[Paragraph(value, bold), Paragraph(dates, right)]], colWidths=[340, 155])
        row.setStyle([(f"{side}PADDING", (0, 0), (-1, -1), 0) for side in ("LEFT", "RIGHT")])
        return row

    doc.build(
        [
            Paragraph("Ravi Menon", ParagraphStyle("name", parent=bold, fontSize=18, leading=22)),
            Paragraph("Site Reliability Engineer", text),
            Paragraph("ravi@example.com | +91 90000 00000 | Hyderabad, India", text),
            Paragraph("EXPERIENCE", heading),
            dated("Northwind Cloud", "Jul 2022 - Present"),
            Paragraph("System Development Engineer (Production Engineering / SRE)", text),
            *map(item, POINTS[:3]),
            dated("Fabrikam Systems", "Jan 2021 - Jun 2022"),
            Paragraph("Support Engineer", text),
            item(POINTS[3]),
            Paragraph("SKILLS", heading),
            Paragraph(f"<b>Operations:</b> {', '.join(OPERATIONS)}", text),
            Paragraph("<b>Cloud:</b> AWS (EC2, S3, Lambda), Docker, Kubernetes", text),
            Paragraph("PROJECTS", heading),
            Paragraph("Alarm Tuner", bold),
            item(POINTS[4]),
            Paragraph("Quiet Pager", bold),
            item("Groups related pages"),
        ]
    )
    return out.getvalue()


POINTS = [
    "Reduced the time to detect incidents from 25 minutes → 4 minutes by building dashboards and "
    "alarms for 40 services used by customers in three regions",
    "Automated the rollout of security patches, with log analysis and corrective actions recorded "
    "for every host, which removed about 12 hours of manual work a week",
    "Led incident reviews",
    "Resolved customer tickets about networking, storage and access and wrote the runbooks that "
    "the whole team of eleven engineers uses now",
    "Tool that reads alarm history and suggests better limits, so that engineers are paged less "
    "often for problems that solve themselves within minutes",
]
OPERATIONS = [
    "Incident management",
    "root cause analysis",
    "on-call rotations",
    "capacity planning",
    "log analysis",
    "problem management",
    "corrective actions",
    "Amazon Web Services",
    "runbooks",
    "change management",
    "Site Reliability",
]
