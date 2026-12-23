import http from "node:http";

const host = "127.0.0.1";
const port = Number(process.env.FIXTURE_PORT ?? "18080");
const password = process.env.COUNSELBOT_DEMO_PASSWORD ?? "fixture-password";
const users = new Set(["gc.sharma", "adv.rao", "adv.nair", "adv.khan", "adv.iyer", "comp.deshpande", "comp.bose", "para.sneha"]);
const token = "fixture.header.payload.signature-value";

function send(response, status, body) {
  const data = JSON.stringify(body);
  response.writeHead(status, { "content-type": "application/json", "content-length": Buffer.byteLength(data) });
  response.end(data);
}

async function readJson(request) {
  const chunks = [];
  let size = 0;
  for await (const chunk of request) {
    size += chunk.length;
    if (size > 8192) throw new Error("body too large");
    chunks.push(chunk);
  }
  return JSON.parse(Buffer.concat(chunks).toString("utf8"));
}

const server = http.createServer(async (request, response) => {
  try {
    if (request.method === "POST" && request.url === "/login") {
      const body = await readJson(request);
      if (Object.keys(body).sort().join(",") !== "password,username" || !users.has(body.username) || body.password !== password) return send(response, 401, { detail: "Invalid credentials" });
      return send(response, 200, { access_token: token, token_type: "bearer", expires_in: 300 });
    }
    if (request.headers.authorization !== `Bearer ${token}`) return send(response, 401, { detail: "Invalid credentials" });
    if (request.method === "GET" && request.url === "/me") return send(response, 200, {
      username: "adv.rao", display_name: "Corporate Counsel (Falcon deal team)", role: "corporate_counsel", collections: ["contracts", "general"], matters: ["MTR-017"]
    });
    if (request.method === "POST" && request.url === "/chat") {
      const body = await readJson(request);
      if (Object.keys(body).join(",") !== "question" || body.question !== "What is the retention period?") return send(response, 422, { detail: "Invalid request" });
      return send(response, 200, {
        answer: "Contract records are retained for seven years. [E1]",
        sources: [{ citation_id: "E1", source_document: "Records Retention Policy.pdf", section_title: "Contract records", collection: "general" }],
        retrieval_type: "hybrid_rag", role: "corporate_counsel", access_status: "ok"
      });
    }
    return send(response, 404, { detail: "Not found" });
  } catch {
    return send(response, 400, { detail: "Invalid request" });
  }
});

server.listen(port, host, () => console.log(`fixture ready on ${host}:${port}`));
for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => server.close(() => process.exit(0)));
