import { describe, expect, it } from "vitest";
import { cookieOptions, SESSION_COOKIE } from "@/lib/session";

describe("session cookie", () => {
  it("is HttpOnly strict, path-bound, expiry-bounded, and secure in production", () => {
    expect(SESSION_COOKIE).toBe("counselbot_session");
    expect(cookieOptions(300, "production")).toMatchObject({ httpOnly: true, sameSite: "strict", secure: true, path: "/", maxAge: 300 });
    expect(cookieOptions(9000, "development").maxAge).toBeLessThanOrEqual(900);
    expect(cookieOptions(60, "development").secure).toBe(false);
  });
});
