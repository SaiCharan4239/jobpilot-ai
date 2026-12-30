// Stand-in for the job platforms' public APIs in browser tests. Every job here is invented.
// Tests fill a board with PUT /boards/{token} and a list of jobs in Ashby's format.
import { createServer } from "node:http";

const boards = new Map();
const received = new Map();

// Practice application forms. Nobody receives these applications.
const form = (extra, check = "") => `<!doctype html><html lang="en"><title>Glass Engineer</title>
<h1>Glass Engineer</h1><form onsubmit="event.preventDefault(); ${check || "send()"}">
<p><label>Full name * <input name="name" required></label></p>
<p><label>Email * <input name="email" type="email" required></label></p>
<p><label>Resume * <input name="resume" type="file" accept=".pdf" required></label></p>${extra}
<button>Submit application</button></form>
<iframe id="check" hidden title="recaptcha challenge" srcdoc="<button style='width:380px;height:380px' onclick='parent.send()'>I am a person</button>"
 style="position:fixed;left:100px;top:100px;width:400px;height:400px;background:white"></iframe>
<script>async function send() {
  const data = {};
  for (const [k, v] of new FormData(document.forms[0])) data[k] = v instanceof File ? v.name : v;
  await fetch(location.pathname, { method: "POST", body: JSON.stringify(data) });
  document.body.innerHTML = "<h1>Thank you for applying!</h1><p>Your reference number is GE-4711.</p>";
}</script>`;
const forms = {
  questions: form('<p><label>What is your notice period? * <input name="notice" required></label></p>'),
  names: form('<p><label>First Name * <input name="first" required></label></p><p><label>Last Name * <input name="last" required></label></p><p><label>Are you happy to work from our office 3 days a week? * <input name="office" required></label></p>'),
  code: form('<div id="c" hidden><p>Enter the code that we sent to your email.</p><input name="verification_code"></div>', "document.getElementById('c').hidden ? (document.getElementById('c').hidden = false) : this.verification_code.value === 'K7QX' && send(this)"),
  check: form("", "document.getElementById('check').hidden = false"),
};

createServer(async (request, response) => {
  const { pathname } = new URL(request.url, "http://localhost");
  const token = pathname.split("/").at(-1);
  const send = (status, body) => {
    response.writeHead(status, { "Content-Type": "application/json" });
    response.end(JSON.stringify(body));
  };
  if (pathname === "/health") return send(200, {});
  if (pathname.startsWith("/form/") && forms[pathname.split("/")[2]]) {
    if (request.method === "POST") {
      let body = "";
      for await (const chunk of request) body += chunk;
      received.set(token, [...(received.get(token) ?? []), JSON.parse(body)]);
      return send(200, {});
    }
    response.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
    return response.end(forms[pathname.split("/")[2]]);
  }
  if (pathname.startsWith("/received/")) return send(200, received.get(token) ?? []);
  if (request.method === "PUT") {
    let body = "";
    for await (const chunk of request) body += chunk;
    boards.set(token, JSON.parse(body));
    return send(200, {});
  }
  if (pathname.startsWith("/posting-api/job-board/") && boards.has(token)) {
    return send(200, { jobs: boards.get(token) });
  }
  // One Workday site. Its list has no descriptions, like the real ones.
  if (pathname === "/wday/cxs/big/careers/jobs") {
    return send(200, { total: 1, jobPostings: [{ title: "Glass Blower", externalPath: "/job/Oslo/Glass-Blower_R1" }] });
  }
  if (pathname === "/wday/cxs/big/careers/job/Oslo/Glass-Blower_R1") {
    return send(200, { jobPostingInfo: { jobDescription: "<p>Make glasses.</p>", location: "Oslo", country: { descriptor: "Norway" } } });
  }
  if (pathname.endsWith("/postings")) return send(200, { totalFound: 0, content: [] });
  send(404, {});
}).listen(8200, "127.0.0.1");
