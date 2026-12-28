from types import SimpleNamespace

import pytest
from moto import mock_aws

from app.ai import claude
from app.core.config import Settings, get_settings
from app.services.resume import basic_parser, claude_parser, parser
from app.services.resume.extract import PDF, extract
from app.services.resume.grounding import ground
from app.services.storage import FileStore, S3Backend
from tests.samples import OPERATIONS, POINTS, designed_pdf, pdf

TEXT = """Ana Kovac
Backend Engineer at Northwind Pay, Mar 2021 - Present
Skills: Python, Go, SQL
Built a develop-
ment platform used by 300 merchants"""


def test_invented_content_is_removed():
    raw = {
        "full_name": "Ana Kovac",
        "skills": ["Python", "Go", "R", "Kubernetes"],
        "experience": [
            {
                "company": "Northwind Pay",
                "title": "Principal Architect",
                "start_date": "Mar 2021",
                "end_date": "Jan 2024",
                "highlights": [
                    "Built a development platform used by 300 merchants",
                    "Built a development platform used by 900 merchants",
                ],
            },
            {"company": "Google", "title": "CTO", "highlights": []},
        ],
        "education": [{"institution": "MIT", "degree": "PhD"}],
        "certifications": [{"name": "AWS Certified"}],
        "links": ["javascript:alert(1)", "https://evil.example/?q=Ana"],
    }
    content, warnings = ground(raw, TEXT, [])
    assert content.skills == ["Python", "Go"]
    assert len(content.experience) == 1
    job = content.experience[0]
    assert (job.company, job.title, job.end_date) == ("Northwind Pay", None, None)
    assert job.highlights == ["Built a development platform used by 300 merchants"]
    assert (content.education, content.certifications, content.links) == ([], [], [])
    assert any("Kubernetes" in w for w in warnings)


@pytest.fixture
def fake_claude(monkeypatch):
    """Stands in for the Claude API. Only the network call is replaced."""
    calls = []

    def install(outcome):
        def parse(**kwargs):
            calls.append(kwargs)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        messages = SimpleNamespace(parse=parse)
        fake = SimpleNamespace(beta=SimpleNamespace(messages=messages))
        monkeypatch.setattr(claude, "_client", lambda: fake)
        monkeypatch.setattr(
            parser,
            "get_settings",
            lambda: get_settings().model_copy(update={"anthropic_api_key": "test"}),
        )
        return calls

    return install


def test_claude_output_is_grounded(fake_claude):
    empty = {k: None for k in ("headline", "email", "phone", "location", "summary")}
    lists = {
        k: []
        for k in (
            "links experience education projects certifications achievements languages"
        ).split()
    }
    extraction = claude_parser._Extraction(
        full_name="Ana Kovac",
        skill_groups=[{"name": None, "skills": ["Kafka", "Blockchain"]}],
        **empty,
        **lists,
    )
    calls = fake_claude(SimpleNamespace(stop_reason="end_turn", parsed_output=extraction))
    result = parser.parse_resume(pdf(), "application/pdf")
    assert result.engine == "claude-opus-5-6"
    assert result.content.skills == ["Kafka"]
    assert any("Blockchain" in w for w in result.warnings)
    assert "Northwind Pay" in calls[0]["messages"][0]["content"]


@pytest.mark.parametrize("stop", ["refusal", "max_tokens", "schema_enforcement_failed"])
def test_falls_back_when_claude_gives_no_usable_output(fake_claude, stop):
    fake_claude(SimpleNamespace(stop_reason=stop, parsed_output=None))
    result = parser.parse_resume(pdf(), "application/pdf")
    assert result.engine == "basic"
    assert "AI extraction was unavailable" in result.warnings[0]


@mock_aws
def test_s3_storage(monkeypatch):
    import uuid

    import boto3

    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(name, "test")
    boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="resumes")
    store = FileStore(S3Backend("resumes", None, "us-east-1"))
    ana, ben = uuid.uuid4(), uuid.uuid4()
    a, b = store.save(ana, b"ana file"), store.save(ben, b"ben file")
    assert store.load(a) == b"ana file" and store.backend.read(a) != b"ana file"
    store.delete_user(ana)
    with pytest.raises(Exception, match="NoSuchKey"):
        store.load(a)
    assert store.load(b) == b"ben file"


def test_production_refuses_development_settings():
    key = get_settings().encryption_keys
    with pytest.raises(ValueError, match="EMAIL_PROVIDER=file"):
        Settings(environment="production", encryption_keys=key, email_provider="file")
    with pytest.raises(ValueError, match="https"):
        Settings(
            environment="production",
            encryption_keys=key,
            email_provider="smtp",
            smtp_host="mail",
            frontend_url="http://x.example",
        )


@pytest.mark.parametrize(
    ("hanging", "bullet"), [(True, "•"), (True, "-"), (False, "•"), (False, "→")]
)
def test_wrapped_lines_stay_together(hanging, bullet):
    """Reported by a user: points broken at line ends, unreadable symbols and split skills."""
    data = designed_pdf(hanging, bullet)
    text = extract(data, PDF).text
    assert "(cid:" not in text
    content = parser.parse_resume(data, PDF).content
    first, second = content.experience
    assert first.highlights == POINTS[:3]
    assert second.highlights == [POINTS[3]]
    assert first.title == "System Development Engineer (Production Engineering / SRE)"
    assert (first.company, second.company) == ("Northwind Cloud", "Fabrikam Systems")
    assert content.skills == [*OPERATIONS, "AWS (EC2, S3, Lambda)", "Docker", "Kubernetes"]
    assert [(p.name, p.description) for p in content.projects] == [
        ("Alarm Tuner", POINTS[4]),
        ("Quiet Pager", "Groups related pages"),
    ]


def test_basic_reader_with_plain_text():
    text = """EXPERIENCE
Engineer (Payments, Risk) | Northwind | Berlin   Jan 2020 - Present
- Built a cross-
functional team
- Wrote the
runbooks
Analyst at Fabrikam (Jan 2018 - Dec 2019)
- Counted
SKILLS
Operations: log
analysis, corrective
actions
Tools:
Python, Go"""
    out = basic_parser.parse(text, [])
    first, second = out["experience"]
    assert (first["title"], first["company"]) == ("Engineer (Payments, Risk)", "Northwind")
    assert first["highlights"][1] == "Wrote the runbooks"
    assert (second["title"], second["company"]) == ("Analyst", "Fabrikam")
    assert out["skills"] == ["log analysis", "corrective actions", "Python", "Go"]


def test_job_title_below_the_employer_without_bullets():
    text = """EXPERIENCE
Northwind Cloud Jul 2022 - Present
System Development Engineer (Production / SRE)
Reduced the time to detect incidents
Led incident reviews"""
    [job] = basic_parser.parse(text, [])["experience"]
    assert (job["company"], job["title"]) == (
        "Northwind Cloud",
        "System Development Engineer (Production / SRE)",
    )
    assert len(job["highlights"]) == 2
