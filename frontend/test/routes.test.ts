import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  token: "header.payload.signature-value",
  upstream: vi.fn()
}));

vi.mock("next/headers", () => ({
  cookies: vi.fn(async () => ({
    get: (name: string) => name === "counselbot_session" && mocks.token ? { value: mocks.token } : undefined
  }))
}));
vi.mock("@/lib/upstream", () => ({ upstreamRequest: mocks.upstream }));

import { POST as login } from "@/app/api/session/login/route";
import { POST as logout } from "@/app/api/session/logout/route";
import { GET as me } from "@/app/api/session/me/route";
import { POST as chat } from "@/app/api/chat/route";

function mutation(path: string, body?: unknown, extraHeaders: Record<string, string> = {}) {
  return new Request(`http://127.0.0.1:3000${path}`, {
    method: "POST",
    headers: {
      host: "127.0.0.1:3000",
      origin: "http://127.0.0.1:3000",
      ...(body === undefined ? {} : { "content-type": "application/json" }),
      ...extraHeaders
    },
    body: body === undefined ? undefined : JSON.stringify(body)
  });
}

describe("BFF route handlers", () => {
  beforeEach(() => {
    mocks.token = "header.payload.signature-value";
    mocks.upstream.mockReset();
    vi.stubEnv("COUNSELBOT_LOCAL_DEMO", "true");
    vi.stubEnv("COUNSELBOT_DEMO_PASSWORD", "fixture-password");
  });
  afterEach(() => vi.unstubAllEnvs());

  it("maps a username-only login to the fixed upstream payload and sets only an HttpOnly strict session cookie", async () => {
    mocks.upstream.mockResolvedValue({ status: 200, data: { access_token: "a".repeat(32), expires_in: 3600 } });
    const response = await login(mutation("/api/session/login", { username: "adv.rao" }));

    expect(response.status).toBe(200);
    expect(mocks.upstream).toHaveBeenCalledWith("/login", { method: "POST", body: JSON.stringify({ username: "adv.rao", password: "fixture-password" }) });
    expect(await response.json()).toEqual({ ok: true });
    const cookie = response.headers.get("set-cookie") ?? "";
    expect(cookie).toContain("counselbot_session=");
    expect(cookie).toContain("HttpOnly");
    expect(cookie).toContain("SameSite=strict");
    expect(cookie).toContain("Max-Age=900");
    expect(cookie).not.toContain("fixture-password");
  });

  it("clears an existing session cookie when login receives upstream 401", async () => {
    mocks.upstream.mockResolvedValue({ status: 401, data: { detail: "private" } });
    const response = await login(mutation(
      "/api/session/login",
      { username: "adv.rao" },
      { cookie: `counselbot_session=${mocks.token}` }
    ));

    expect(response.status).toBe(401);
    const cookie = response.headers.get("set-cookie") ?? "";
    expect(cookie).toContain("counselbot_session=");
    expect(cookie).toContain("Max-Age=0");
    expect(cookie).toContain("Expires=Thu, 01 Jan 1970 00:00:00 GMT");
  });

  it("rejects non-allowlisted login before contacting the API", async () => {
    const response = await login(mutation("/api/session/login", { username: "admin" }));
    expect(response.status).toBe(400);
    expect(mocks.upstream).not.toHaveBeenCalled();
    expect(await response.json()).toEqual({ error: "Unable to sign in" });
  });

  it("proxies me with the server cookie only and clears it on upstream 401", async () => {
    mocks.upstream.mockResolvedValue({ status: 401, data: { detail: "private" } });
    const response = await me();
    expect(mocks.upstream).toHaveBeenCalledWith("/me", { headers: { authorization: `Bearer ${mocks.token}` } });
    expect(response.status).toBe(401);
    expect(response.headers.get("set-cookie")).toContain("Max-Age=0");
    expect(await response.json()).toEqual({ error: "Authentication required" });
  });

  it("proxies the exact chat question and clears the cookie on upstream 401", async () => {
    mocks.upstream.mockResolvedValue({ status: 401, data: { detail: "private" } });
    const response = await chat(mutation("/api/chat", { question: "  What is retained?  " }));
    expect(mocks.upstream).toHaveBeenCalledWith("/chat", {
      method: "POST",
      headers: { authorization: `Bearer ${mocks.token}` },
      body: JSON.stringify({ question: "What is retained?" })
    });
    expect(response.status).toBe(401);
    expect(response.headers.get("set-cookie")).toContain("Max-Age=0");
  });

  it("returns generic errors when the upstream fails", async () => {
    mocks.upstream.mockRejectedValue(new Error("connect ECONNREFUSED 127.0.0.1"));
    const meResponse = await me();
    const chatResponse = await chat(mutation("/api/chat", { question: "hello" }));
    expect(await meResponse.json()).toEqual({ error: "Service unavailable" });
    const chatBody = await chatResponse.json();
    expect(chatBody).toEqual({ error: "Unable to complete request" });
    expect(JSON.stringify(chatBody).toLowerCase()).not.toContain("econnrefused");
  });

  it("logout clears the cookie without contacting the upstream", async () => {
    const response = await logout(mutation("/api/session/logout"));
    expect(response.status).toBe(200);
    expect(response.headers.get("set-cookie")).toContain("Max-Age=0");
    expect(mocks.upstream).not.toHaveBeenCalled();
  });
});
