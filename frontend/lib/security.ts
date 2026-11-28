import { DEMO_USERNAMES } from "./demo-users";

const MAX_BODY_BYTES = 8192;

async function strictJson(request: Request): Promise<Record<string, unknown>> {
  if (request.headers.get("content-type")?.toLowerCase().trim() !== "application/json") throw new Error("invalid request");
  const declared = request.headers.get("content-length");
  if (declared && (!/^\d+$/.test(declared) || Number(declared) > MAX_BODY_BYTES)) throw new Error("invalid request");
  const text = await request.text();
  if (new TextEncoder().encode(text).byteLength > MAX_BODY_BYTES) throw new Error("invalid request");
  const value: unknown = JSON.parse(text);
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("invalid request");
  return value as Record<string, unknown>;
}

function canonicalLoopbackHost(raw: string | null): raw is string {
  if (!raw) return false;
  const match = /^(?:127\.0\.0\.1|\[::1\])(?::([1-9]\d{0,4}))?$/.exec(raw);
  return match !== null && (match[1] === undefined || Number(match[1]) <= 65535);
}

export function allowedOrigin(request: Request): boolean {
  const host = request.headers.get("host");
  if (!canonicalLoopbackHost(host)) return false;
  const site = request.headers.get("sec-fetch-site");
  if (site && site !== "same-origin") return false;
  const origin = request.headers.get("origin");
  if (origin) {
    try {
      const parsed = new URL(origin);
      return (parsed.protocol === "http:" || parsed.protocol === "https:")
        && !parsed.username
        && !parsed.password
        && parsed.pathname === "/"
        && !parsed.search
        && !parsed.hash
        && parsed.host === host
        && origin === parsed.origin;
    } catch { return false; }
  }
  return site === "same-origin";
}

export async function parseLogin(request: Request): Promise<{ username: string }> {
  const body = await strictJson(request);
  if (Object.keys(body).length !== 1 || typeof body.username !== "string" || !DEMO_USERNAMES.has(body.username)) throw new Error("invalid request");
  return { username: body.username };
}

export async function parseQuestion(request: Request): Promise<{ question: string }> {
  const body = await strictJson(request);
  if (Object.keys(body).length !== 1 || typeof body.question !== "string") throw new Error("invalid request");
  const question = body.question.trim();
  if (!question || question.length > 4000) throw new Error("invalid request");
  return { question };
}
