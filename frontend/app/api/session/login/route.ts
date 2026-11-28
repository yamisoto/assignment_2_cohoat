import { NextResponse } from "next/server";
import { allowedOrigin, parseLogin } from "@/lib/security";
import { cookieOptions, expiredCookieOptions, SESSION_COOKIE } from "@/lib/session";
import { upstreamRequest } from "@/lib/upstream";

export const runtime = "nodejs";

export async function POST(request: Request) {
  if (!allowedOrigin(request)) return NextResponse.json({ error: "Invalid request" }, { status: 403 });
  try {
    const { username } = await parseLogin(request);
    if (process.env.COUNSELBOT_LOCAL_DEMO !== "true") return NextResponse.json({ error: "Service unavailable" }, { status: 503 });
    const password = process.env.COUNSELBOT_DEMO_PASSWORD ?? "demo@123";
    const upstream = await upstreamRequest("/login", { method: "POST", body: JSON.stringify({ username, password }) });
    if (upstream.status === 401) {
      const response = NextResponse.json({ error: "Unable to sign in" }, { status: 401 });
      response.cookies.set(SESSION_COOKIE, "", expiredCookieOptions());
      return response;
    }
    if (upstream.status !== 200 || !upstream.data || typeof upstream.data !== "object") return NextResponse.json({ error: "Unable to sign in" }, { status: upstream.status === 429 ? 429 : 401 });
    const data = upstream.data as Record<string, unknown>;
    if (typeof data.access_token !== "string" || data.access_token.length < 16 || data.access_token.length > 8192 || typeof data.expires_in !== "number") throw new Error("upstream response");
    const response = NextResponse.json({ ok: true });
    response.cookies.set(SESSION_COOKIE, data.access_token, cookieOptions(data.expires_in));
    return response;
  } catch { return NextResponse.json({ error: "Unable to sign in" }, { status: 400 }); }
}
