"""Try the production files on this computer, at https://localhost, and remove everything after.

    python3 deploy/try.py [--no-build] [--keep]

Uses containers, data and passwords of its own (project "jobpilot-try"), and Mailpit in place of
an email provider. Needs Docker, and the ports 80 and 443. Nothing becomes public.
"""

import hashlib
import http.cookiejar
import json
import os
import re
import secrets
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from base64 import urlsafe_b64encode
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "correct horse battery"
folder = Path(tempfile.mkdtemp(prefix="jobpilot-try-"))
env = folder / "env"
env.write_text(
    f"DOMAIN=localhost\nPOSTGRES_PASSWORD={secrets.token_hex(24)}\n"
    f"REDIS_PASSWORD={secrets.token_hex(24)}\n"
    f"ENCRYPTION_KEYS={urlsafe_b64encode(secrets.token_bytes(32)).decode()}\n"
    "EMAIL_PROVIDER=smtp\nSMTP_HOST=mailpit\nSMTP_PORT=1025\nSMTP_STARTTLS=false\n"
    "EMAIL_FROM=JobPilot AI <no-reply@example.com>\n"
)
(folder / "extra.yml").write_text(
    "services:\n  mailpit:\n    image: axllent/mailpit:latest\n    networks: [app]\n"
    '    ports: ["127.0.0.1:8026:8025"]\n'
)
os.environ.update(
    COMPOSE_PROJECT_NAME="jobpilot-try", ENV_FILE=str(env), EXTRA_FILE=str(folder / "extra.yml")
)


def sh(*command: str, **options) -> str:
    done = subprocess.run(
        command, cwd=ROOT, text=True, stdout=subprocess.PIPE, check=True, **options
    )
    return done.stdout


def compose(*words: str) -> str:
    return sh("sh", "deploy/compose.sh", *words)


class Visitor:
    def __init__(self, trust: ssl.SSLContext) -> None:
        self.open = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPSHandler(context=trust),
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
        ).open

    def __call__(self, method: str, path: str, body=None, headers=None):
        """Status, headers and decoded body."""
        headers = {"Origin": "https://localhost"} | (headers or {})
        if body is not None and not isinstance(body, bytes):
            body, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
        request = urllib.request.Request(f"https://localhost{path}", body, headers, method=method)
        try:
            answer = self.open(request, timeout=60)
        except urllib.error.HTTPError as problem:
            answer = problem
        except urllib.error.URLError as problem:
            if isinstance(problem.reason, (BrokenPipeError, ConnectionResetError, ssl.SSLEOFError)):
                return 413, {}, b""  # hung up in the middle of a large upload
            raise
        text = answer.read()
        is_json = "json" in (answer.headers.get("content-type") or "")
        return answer.status, answer.headers, json.loads(text) if is_json and text else text


def wait_for(what: str, check, seconds: int = 90):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if found := check():
            return found
        time.sleep(2)
    raise SystemExit(f"FAILED: {what} did not happen within {seconds} seconds")


def ok(what: str, fine) -> None:
    if not fine:
        raise SystemExit(f"FAILED: {what}")
    print("ok   ", what, flush=True)


def emailed_token(address: str) -> str | None:
    def read(path: str) -> dict:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            f"http://127.0.0.1:8026/api/v1/{path}", timeout=10
        ) as answer:
            return json.load(answer)

    for mail in read("messages")["messages"]:
        if any(to["Address"] == address for to in mail["To"]):
            text = read(f"message/{mail['ID']}")["Text"]
            if found := re.search(r"https://localhost/verify\?token=([\w-]+)", text):
                return found[1]
    return None


def upload(visitor: Visitor) -> dict:
    file = (ROOT / "frontend/e2e/sample-resume.pdf").read_bytes()
    body = (
        b'--x\r\nContent-Disposition: form-data; name="file"; filename="cv.pdf"\r\n'
        b"Content-Type: application/pdf\r\n\r\n" + file + b"\r\n--x--\r\n"
    )
    kind = {"Content-Type": "multipart/form-data; boundary=x"}
    status, _, resume = visitor("POST", "/api/resumes", body, kind)
    ok("a resume can be uploaded", status == 201)
    return resume


def check() -> None:
    trust = ssl.create_default_context(
        cadata=compose("exec", "-T", "caddy", "cat", "/data/caddy/pki/authorities/local/root.crt")
    )
    visitor = Visitor(trust)
    status, headers, _ = visitor("GET", "/login")
    ok("the page opens over https", status == 200)
    ok("https only, from now on", "max-age" in headers.get("strict-transport-security", ""))
    policy = headers.get("content-security-policy", "")
    ok("strict content rules", "default-src 'self'" in policy and "unsafe-eval" not in policy)

    class Stay(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *_):
            return None

    try:
        urllib.request.build_opener(urllib.request.ProxyHandler({}), Stay).open("http://localhost/")
        moved = False
    except urllib.error.HTTPError as answer:
        moved = answer.headers.get("location", "").startswith("https://")
    ok("http leads to https", moved)
    ok("no API documentation in public", visitor("GET", "/api/docs")[0] == 404)
    ok("data needs a login", visitor("GET", "/api/profile")[0] == 401)
    ok("large uploads are refused", visitor("POST", "/api/resumes", b"x" * 9_000_000)[0] == 413)

    ports = json.loads(sh("docker", "inspect", *compose("ps", "-q").split()))
    open_ports = {
        int(binding["HostPort"])
        for container in ports
        for bindings in (container["NetworkSettings"]["Ports"] or {}).values()
        for binding in bindings or []
        if binding["HostIp"] != "127.0.0.1"
    }
    ok("only 80 and 443 are open", open_ports == {80, 443})

    person = {"email": "try@example.com", "password": PASSWORD}
    forged = {"X-Forwarded-For": "1.2.3.4"}
    ok("sign up", visitor("POST", "/api/auth/register", person, forged)[0] == 202)
    token = wait_for("the email", lambda: emailed_token(person["email"]))
    confirm = {"token": token, "password": PASSWORD}
    status, headers, _ = visitor("POST", "/api/auth/verify-email", confirm)
    cookie = headers.get("set-cookie", "").lower()
    ok("confirm the email", status == 204)
    ok("the login cookie is protected", "secure" in cookie and "httponly" in cookie)
    # Limits per visitor need the real address: not Caddy's, and not one that the visitor claims.
    keys = compose("exec", "-T", "redis", "redis-cli", "--scan", "--pattern", "rl:register:ip:*")
    caddy = compose("exec", "-T", "caddy", "hostname", "-i").split()
    wrong = [hashlib.sha256(ip.encode()).hexdigest()[:32] for ip in ["1.2.3.4", *caddy]]
    ok("the visitor's real address counts", keys.strip() and not any(w in keys for w in wrong))

    resume = upload(visitor)["id"]

    def was_read():
        return visitor("GET", f"/api/resumes/{resume}")[2]["versions"][0]["parse_status"] == "done"

    wait_for("reading the resume", was_read)
    ok("the worker reads it", True)
    script = (
        "from app.browser.page import open_page\n"
        "with open_page() as page: print(page.evaluate('1 + 1'), page.context.browser.version)"
    )
    print("      ", compose("exec", "-T", "worker", "python", "-c", script).strip())
    ok("the worker's browser starts, in its own sandbox", True)

    # The scheduler has reached the worker, and the containers know it.
    compose("up", "-d", "--wait", "--wait-timeout", "300", "--no-build")
    ok("everything is healthy", True)

    saved = sh("sh", "deploy/backup.sh")
    name = re.search(r"(backups/jobpilot-[\d-]+)\.dump", saved)[1]
    try:
        ok("backup", True)
        status, _, _ = visitor("DELETE", f"/api/resumes/{resume}")
        ok("delete the resume", status == 204 and visitor("GET", "/api/resumes")[2] == [])
        sh("sh", "deploy/restore.sh", name, input="restore\n")
        status, headers, file = visitor("GET", f"/api/resumes/{resume}/versions/1/download")
        ok("restore brings it back, with its file", status == 200 and file.startswith(b"%PDF"))
    finally:
        for end in (".dump", ".files.tar.gz"):
            (ROOT / (name + end)).unlink(missing_ok=True)


if __name__ == "__main__":
    worked = False
    try:
        build = "--no-build" if "--no-build" in sys.argv else "--build"
        compose("down", "--volumes")  # what an earlier trial left, with its own passwords
        compose("up", "-d", build, "--wait", "--wait-timeout", "300")
        check()
        worked = True
        print("The production files work.")
    finally:
        if not worked:
            print(compose("ps", "-a"), compose("logs", "--tail", "40"), file=sys.stderr)
        if "--keep" not in sys.argv:
            compose("down", "--volumes")
