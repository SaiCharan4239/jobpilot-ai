"""Fictional resumes for tests."""

import io

from docx import Document
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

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
