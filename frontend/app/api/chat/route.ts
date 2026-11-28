import { cookies } from "next/headers";
import { NextResponse } from "next/server";
import { isChatAnswer } from "@/lib/contracts";
import { allowedOrigin, parseQuestion } from "@/lib/security";
import { expiredCookieOptions, SESSION_COOKIE } from "@/lib/session";
import { upstreamRequest } from "@/lib/upstream";

export const runtime = "nodejs";

export async function POST(request: Request) {
  if (!allowedOrigin(request)) return NextResponse.json({ error: "Invalid request" }, { status: 403 });
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  if (!token) return NextResponse.json({ error: "Authentication required" }, { status: 401 });
  try {
    const body = await parseQuestion(request);
    const upstream = await upstreamRequest("/chat", { method: "POST", headers: { authorization: `Bearer ${token}` }, body: JSON.stringify(body) });
    if (upstream.status === 401) {
      const response = NextResponse.json({ error: "Authentication required" }, { status: 401 });
      response.cookies.set(SESSION_COOKIE, "", expiredCookieOptions());
      return response;
    }
    if (upstream.status !== 200 || !isChatAnswer(upstream.data)) return NextResponse.json({ error: "Unable to complete request" }, { status: upstream.status === 422 ? 422 : 502 });
    return NextResponse.json(upstream.data);
  } catch { return NextResponse.json({ error: "Unable to complete request" }, { status: 400 }); }
}
