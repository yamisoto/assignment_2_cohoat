import { NextResponse } from "next/server";
import { allowedOrigin } from "@/lib/security";
import { expiredCookieOptions, SESSION_COOKIE } from "@/lib/session";

export async function POST(request: Request) {
  if (!allowedOrigin(request)) return NextResponse.json({ error: "Invalid request" }, { status: 403 });
  const response = NextResponse.json({ ok: true });
  response.cookies.set(SESSION_COOKIE, "", expiredCookieOptions());
  return response;
}
