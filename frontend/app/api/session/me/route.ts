import { cookies } from "next/headers";
import { NextResponse } from "next/server";
import { isMe } from "@/lib/contracts";
import { expiredCookieOptions, SESSION_COOKIE } from "@/lib/session";
import { upstreamRequest } from "@/lib/upstream";

export const runtime = "nodejs";

export async function GET() {
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  if (!token) return NextResponse.json({ error: "Authentication required" }, { status: 401 });
  try {
    const upstream = await upstreamRequest("/me", { headers: { authorization: `Bearer ${token}` } });
    if (upstream.status === 401) {
      const response = NextResponse.json({ error: "Authentication required" }, { status: 401 });
      response.cookies.set(SESSION_COOKIE, "", expiredCookieOptions());
      return response;
    }
    if (upstream.status !== 200 || !isMe(upstream.data)) throw new Error("upstream response");
    return NextResponse.json(upstream.data);
  } catch { return NextResponse.json({ error: "Service unavailable" }, { status: 502 }); }
}
