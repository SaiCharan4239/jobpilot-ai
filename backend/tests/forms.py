"""Practice application forms on this machine. Every company here is invented, and no test ever
meets a real employer: the browser cannot leave this machine while tests run."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TITLE = "Senior Backend Engineer"
BASICS = """
<label for=n>Full name *</label><input id=n name=name required>
<label for=e>Email *</label><input id=e name=email type=email required>
<label for=p>Phone</label><input id=p name=phone type=tel>
<label for=r>Resume/CV *</label><input id=r name=resume type=file accept=".pdf,.docx" required>
"""
SEND = """
<script>
async function send(form, then) {
  const data = {};
  for (const [k, v] of new FormData(form)) {
    const value = v instanceof File ? {name: v.name, size: v.size, type: v.type} : v;
    data[k] = k in data ? [].concat(data[k], value) : value;
  }
  await fetch(location.pathname, {method: "POST", body: JSON.stringify(data)});
  then ? then() : document.body.innerHTML = "<main><h1>Thank you for applying!</h1>" +
    "<p>Your reference number is NW-20417.</p></main>";
}
</script>
"""


def page(body: str, title: str = TITLE) -> str:
    return (
        f"<!doctype html><html lang=en><title>{title}</title><style>label{{display:block}}</style>"
        f"{SEND}<h1>{title}</h1><p>Build payments with us in Berlin.</p>{body}"
    )


def form(fields: str, submit: str = "send(this)", button: str = "Submit application") -> str:
    start = f'<form onsubmit="event.preventDefault(); {submit}">'
    return f"{start}{fields}<button>{button}</button></form>"


SHOWS = "this.hidden=true; document.getElementById('{}').hidden=false"
PAGES = {
    "simple": page(form(BASICS)),
    "behind-a-button": page(f'<a href="#form" onclick="{SHOWS.format("f")}">Apply now</a>'
                            f"<div id=f hidden>{form(BASICS)}</div>"),
    "questions": page(
        form(
            BASICS
            + """
<label for=q>What is your notice period? *</label><input id=q name=notice required>
<label for=w>Why do you want to work here? *</label><textarea id=w name=why required></textarea>
<label for=h>How did you hear about us?</label><input id=h name=heard>
<fieldset><legend>Are you legally authorized to work in Germany? *</legend>
<label><input type=radio name=auth value=1 required>Yes</label>
<label><input type=radio name=auth value=0>No</label></fieldset>
<label for=g>Gender *</label><select id=g name=gender required><option value="">Select</option>
<option>Female</option><option>Male</option><option>Prefer not to say</option></select>
<label><input type=checkbox name=privacy required>I have read the privacy notice *</label>
<label><input type=checkbox name=pool>Keep my data for future opportunities</label>
"""
        )
    ),
    "pages": page(
        f"""<form onsubmit="event.preventDefault(); send(this)">
<div id=a>{BASICS}<button type=button onclick="document.getElementById('a').hidden=true;
document.getElementById('b').hidden=false">Next</button></div>
<div id=b hidden><label id=l>Country of residence *</label>
<input role=combobox id=c aria-labelledby=l aria-controls=o aria-required=true name=country
 onclick="document.getElementById('o').hidden=false"
 oninput="document.querySelectorAll('[role=option]').forEach(
  x => x.hidden = !x.textContent.toLowerCase().includes(this.value.toLowerCase()))">
<ul id=o role=listbox hidden>"""
        + "".join(
            f"<li role=option onclick=\"document.getElementById('c').value='{name}';"
            f"document.getElementById('o').hidden=true\">{name}</li>"
            for name in ("Austria", "Germany", "France")
        )
        + """</ul>
<label for=m>Are you willing to relocate? *</label><select id=m name=move required
 onchange="document.getElementById('x').hidden = this.value !== 'Yes'"><option value="">Select
<option>Yes<option>No</select>
<div id=x hidden><label for=w>Which city do you live in? *</label><input id=w name=city></div>
<button>Submit</button></div></form>"""
    ),
    "challenge": page(
        form(BASICS, "document.getElementById('check').hidden=false")
        + """<iframe id=check hidden title="recaptcha challenge" src="/recaptcha-practice"
 style="position:fixed;left:100px;top:100px;width:400px;height:400px"></iframe>
<script>addEventListener("message", () => {document.getElementById("check").hidden = true;
 send(document.forms[0])})</script>"""
    ),
    "spam": page(
        form(
            BASICS,
            "send(this, () => document.getElementById('s').textContent='Your application was"
            " flagged as possible spam.')",
        )
        + "<p id=s role=alert></p>"
    ),
    "names": page(
        form(
            """
<label for=a>First Name *</label><input id=a name=first required>
<label for=b>Last Name *</label><input id=b name=last required>
<label for=e>Email *</label><input id=e name=email type=email required>
<label for=r>Resume/CV *</label><input id=r name=resume type=file accept=".pdf,.docx" required>
<label for=o>This is an office-based role in Hammersmith, with at least four days per week required
onsite. Are you comfortable with this requirement? *</label><select id=o name=office required>
<option value="">Select...</option><option>Yes</option><option>No</option></select>
"""
        )
    ),
    "code": page(
        form(
            BASICS
            + """<div id=c hidden><p>Enter the 6 characters that we sent to your email.</p>
"""
            + "".join(f"<input id=security-input-{i} maxlength=1 size=1>" for i in range(6))
            + "</div>",
            "document.getElementById('c').hidden ? (document.getElementById('c').hidden = false)"
            " : [...document.querySelectorAll('[id^=security]')].map(x => x.value).join('')"
            " === 'AB12CD' && send(this)",
        )
    ),
    "silent": page(form(BASICS, "send(this, () => {})")),
    "bad-phone": page(
        form(
            BASICS,
            "this.phone.setAttribute('aria-invalid', 'true');"
            "document.getElementById('s').textContent='Enter a valid phone number.'",
        )
        + "<p id=s role=alert></p>"
    ),
    "account": page(
        form("<label>Email<input type=email></label><label>Password<input type=password></label>",
             button="Log in")
    ),
    "other-job": page(form(BASICS), "Pastry Chef"),
    "diploma": page(
        form(BASICS + "<label>Copy of your diploma *<input type=file required></label>")
    ),
}  # fmt: skip
PERSON = (
    "<!doctype html><body style='margin:0'><button style='width:400px;height:400px' "
    "onclick=\"parent.postMessage('ok', '*')\">I am a person</button>"
)


class PracticeSite:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict]] = []
        site = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                name = self.path.strip("/")
                body = PERSON if name == "recaptcha-practice" else PAGES.get(name)
                self.send_response(200 if body else 404)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write((body or "Not found").encode())

            def do_POST(self) -> None:
                size = int(self.headers.get("Content-Length", 0))
                site.sent.append((self.path.strip("/"), json.loads(self.rfile.read(size))))
                self.send_response(204)
                self.end_headers()

            def log_message(self, *_: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
