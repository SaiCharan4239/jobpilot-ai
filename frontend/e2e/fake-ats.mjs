// Stand-in for the job platforms' public APIs in browser tests. Every job here is invented.
// Tests fill a board with PUT /boards/{token} and a list of jobs in Ashby's format.
import { createServer } from "node:http";

const boards = new Map();

createServer(async (request, response) => {
  const { pathname } = new URL(request.url, "http://localhost");
  const token = pathname.split("/").at(-1);
  const send = (status, body) => {
    response.writeHead(status, { "Content-Type": "application/json" });
    response.end(JSON.stringify(body));
  };
  if (pathname === "/health") return send(200, {});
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
}).listen(8200, "localhost");
