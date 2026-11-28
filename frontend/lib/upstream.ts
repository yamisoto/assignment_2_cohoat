const MAX_RESPONSE_BYTES = 1_048_576;
const TIMEOUT_MS = 5_000;
const PATH_METHODS: Readonly<Record<string, "GET" | "POST">> = { "/login": "POST", "/me": "GET", "/chat": "POST" };

function validateRequest(path: string, init: RequestInit): Headers {
  const expectedMethod = PATH_METHODS[path];
  if (!expectedMethod) throw new Error("upstream path");
  const method = init.method ?? "GET";
  if (method !== expectedMethod) throw new Error("upstream method");
  if (Object.keys(init).some((key) => !["method", "body", "headers"].includes(key))) throw new Error("upstream options");
  const headers = new Headers(init.headers);
  const names = [...headers.keys()];
  const expectsAuthorization = path === "/me" || path === "/chat";
  if (names.some((name) => name !== "authorization") || expectsAuthorization !== headers.has("authorization")) throw new Error("upstream headers");
  if (expectsAuthorization && !/^Bearer [^\s]{1,8192}$/.test(headers.get("authorization") ?? "")) throw new Error("upstream headers");
  if ((path === "/login" || path === "/chat") !== (typeof init.body === "string")) throw new Error("upstream body");
  return headers;
}

function apiOrigin(raw: string): string {
  const match = /^http:\/\/127\.0\.0\.1(?::([1-9]\d{0,4}))?$/.exec(raw);
  if (!match || (match[1] !== undefined && Number(match[1]) > 65535)) throw new Error("upstream configuration");

  let url: URL;
  try { url = new URL(raw); } catch { throw new Error("upstream configuration"); }
  const expectedPort = match[1] === "80" ? "" : (match[1] ?? "");
  if (url.protocol !== "http:" || url.hostname !== "127.0.0.1" || url.port !== expectedPort || url.username || url.password || url.search || url.hash || url.pathname !== "/") throw new Error("upstream configuration");
  return raw;
}

async function boundedBody(response: Response): Promise<string> {
  const length = response.headers.get("content-length");
  if (length && (!/^\d+$/.test(length) || Number(length) > MAX_RESPONSE_BYTES)) throw new Error("upstream response too large");
  if (!response.body) return "";
  const reader = response.body.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    total += value.byteLength;
    if (total > MAX_RESPONSE_BYTES) { await reader.cancel(); throw new Error("upstream response too large"); }
    chunks.push(value);
  }
  const bytes = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.byteLength; }
  return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
}

export type UpstreamResult = { status: number; data: unknown };

export async function upstreamRequest(path: string, init: RequestInit = {}, rawOrigin = process.env.COUNSELBOT_API_ORIGIN ?? "http://127.0.0.1:8000"): Promise<UpstreamResult> {
  const origin = apiOrigin(rawOrigin);
  const inputHeaders = validateRequest(path, init);
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    const response = await fetch(`${origin}${path}`, {
      method: init.method ?? "GET",
      body: init.body,
      headers: init.body ? { "content-type": "application/json", ...Object.fromEntries(inputHeaders) } : Object.fromEntries(inputHeaders),
      redirect: "manual",
      cache: "no-store",
      signal: controller.signal
    });
    if (response.status >= 300 && response.status < 400) throw new Error("upstream redirect");
    if (![200, 400, 401, 403, 404, 413, 422, 429, 503].includes(response.status)) throw new Error("upstream response");
    const text = await boundedBody(response);
    let data: unknown = {};
    if (text) { try { data = JSON.parse(text); } catch { throw new Error("upstream response"); } }
    return { status: response.status, data };
  } catch (error) {
    if (error && typeof error === "object" && "name" in error && error.name === "AbortError") throw new Error("upstream timeout");
    throw error;
  } finally { clearTimeout(timeout); }
}
