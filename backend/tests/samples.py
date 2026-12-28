"""Fictional resumes for tests."""

import io

from docx import Document
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen import canvas
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Table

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


DUTIES = {
    "Delivery planning": "Planned the routes of 40 vans in three cities and cut late deliveries "
    "from 9% to 4% within one year of taking over the planning desk",
    "Supplier contracts": "Negotiated yearly contracts with eleven suppliers, with fixed prices "
    "for fuel, tyres and repairs",
    "Reporting": "Built the weekly report on stock, damage and returns that all depots use now",
}
GROUPS = {
    "Planning & Logistics": ["Route planning", "fleet management", "SAP (MM, SD, WM)", "Kanban"],
    "Data": ["Excel", "SQL", "Power BI"],
}


def compact_pdf(points: int = 12, serif: bool = False) -> bytes:
    """One full page with a centred header, lines below the headings and words in bold."""
    font = "Times-Roman" if serif else "Helvetica"
    strong = "Times-Bold" if serif else "Helvetica-Bold"
    slanted = "Times-Italic" if serif else "Helvetica-Oblique"
    out = io.BytesIO()
    doc = SimpleDocTemplate(
        out, pagesize=A4, leftMargin=40, rightMargin=40, topMargin=28, bottomMargin=28
    )
    text = ParagraphStyle("text", fontName=font, fontSize=9, leading=11.2, spaceAfter=2)
    middle = ParagraphStyle("middle", parent=text, alignment=1)
    name = ParagraphStyle("name", parent=middle, fontName=strong, fontSize=16, leading=20)
    bold = ParagraphStyle("bold", parent=text, fontName=strong)
    heading = ParagraphStyle("heading", parent=bold, fontSize=10.5, leading=13, spaceBefore=5)
    point = ParagraphStyle("point", parent=text, leftIndent=10, bulletIndent=1)

    def section(title: str) -> list:
        return [Paragraph(title, heading), HRFlowable(width="100%", thickness=0.7, spaceAfter=3)]

    duties = [f"<b>{label}:</b> {duty}." for label, duty in DUTIES.items()]
    doc.build(
        [
            Paragraph("LENA HARTWIG", name),
            Paragraph("Logistics Manager | Supply Chain | Fleet Operations", middle),
            Paragraph("Graz, Austria | lena@example.com | +43 660 0000000", middle),
            *section("PROFESSIONAL SUMMARY"),
            Paragraph(
                "Logistics manager with nine years of experience in <b>fleet operations</b> and "
                "<b>supplier contracts</b> for food companies. Used to tight schedules, small "
                "margins and teams that work in shifts, and at home in <b>route planning</b>.",
                text,
            ),
            *section("PROFESSIONAL EXPERIENCE"),
            Paragraph(
                "Alpenfrucht | Logistics Manager (Fresh Food / Export) | Mar 2020 – Present", bold
            ),
            Paragraph(
                "Cold Chain Programme (Retail)", ParagraphStyle("i", parent=text, fontName=slanted)
            ),
            *(Paragraph(duties[i % 3], point, bulletText="•") for i in range(points)),
            Paragraph("Murtal Transport | Planner | Aug 2015 – Feb 2020", bold),
            Paragraph("Planned shifts for 25 drivers.", point, bulletText="•"),
            *section("TECHNICAL SKILLS"),
            *(
                Paragraph(f"<b>{k.replace('&', '&amp;')}:</b> {', '.join(v)}", text)
                for k, v in GROUPS.items()
            ),
            *section("EDUCATION"),
            Paragraph(
                "<b>BSc, Business Logistics</b> | Steyr College, Steyr | 2012 – 2015 "
                "| GPA: 3.6/4.0",
                text,
            ),
            *section("AWARDS &amp; RECOGNITION"),
            Paragraph("Depot of the Year (2022); Safety Award (2019).", text),
            *section("COMMUNITY WORK"),
            Paragraph("Drives the van of the local food bank on Saturdays", point, bulletText="•"),
        ]
    )
    return out.getvalue()
