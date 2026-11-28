import { describe, expect, it, vi } from "vitest";
import { allowedOrigin, parseLogin, parseQuestion } from "@/lib/security";
import { upstreamRequest } from "@/lib/upstream";

function request(body: string, headers: Record<string, string> = {}) {
  return new Request("http://127.0.0.1:3000/api/test", { method: "POST", body, headers: { "content-type": "application/json", ...headers } });
}

describe("BFF request security", () => {
  it("accepts same-origin and same-origin fetch metadata, and rejects cross-site requests", () => {
    expect(allowedOrigin(request("{}", { origin: "http://127.0.0.1:3000", host: "127.0.0.1:3000" }))).toBe(true);
    expect(allowedOrigin(request("{}", { "sec-fetch-site": "same-origin", host: "127.0.0.1:3000" }))).toBe(true);
    expect(allowedOrigin(request("{}", { origin: "https://evil.example", host: "127.0.0.1:3000" }))).toBe(false);
    expect(allowedOrigin(request("{}", { "sec-fetch-site": "cross-site", host: "127.0.0.1:3000" }))).toBe(false);
  });

  it("strictly accepts only allowlisted usernames and question-only chat bodies", async () => {
    await expect(parseLogin(request('{"username":"adv.rao"}'))).resolves.toEqual({ username: "adv.rao" });
    await expect(parseLogin(request('{"username":"admin"}'))).rejects.toThrow();
    await expect(parseLogin(request('{"username":"adv.rao","password":"x"}'))).rejects.toThrow();
    await expect(parseQuestion(request('{"question":"What is the retention period?"}'))).resolves.toEqual({ question: "What is the retention period?" });
    await expect(parseQuestion(request('{"question":"x","role":"general_counsel"}'))).rejects.toThrow();
  });

  it("requires JSON and rejects oversized or ambiguous bodies", async () => {
    await expect(parseLogin(request('{"username":"adv.rao"}', { "content-type": "text/plain" }))).rejects.toThrow();
    await expect(parseQuestion(request(JSON.stringify({ question: "x".repeat(8_193) })))).rejects.toThrow();
    await expect(parseQuestion(request('{"question":"ok"}', { "content-length": "999999" }))).rejects.toThrow();
  });

  it("rejects non-loopback upstream origins", async () => {
    await expect(upstreamRequest("/me", {}, "http://localhost:8000")).rejects.toThrow("configuration");
    await expect(upstreamRequest("/me", {}, "https://127.0.0.1:8000")).rejects.toThrow("configuration");
    await expect(upstreamRequest("/me", {}, "http://127.0.0.1:8000/path")).rejects.toThrow("configuration");
  });

  it("rejects redirects and bounds upstream responses", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("redirect", { status: 302 })));
    await expect(upstreamRequest("/me", { headers: { authorization: "Bearer test-token" } }, "http://127.0.0.1:8000")).rejects.toThrow("upstream");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("x".repeat(1_048_577), { status: 200 })));
    await expect(upstreamRequest("/me", { headers: { authorization: "Bearer test-token" } }, "http://127.0.0.1:8000")).rejects.toThrow("large");
  });

  it("times out an unresponsive upstream request", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", vi.fn((_url: string, init: RequestInit) => new Promise<Response>((_resolve, reject) => {
      init.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
    })));
    const pending = upstreamRequest("/me", { headers: { authorization: "Bearer test-token" } }, "http://127.0.0.1:8000");
    const expectation = expect(pending).rejects.toThrow("timeout");
    await vi.advanceTimersByTimeAsync(5_001);
    await expectation;
    vi.useRealTimers();
  });

  it("builds a fixed no-redirect request without forwarding ambient headers", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    await upstreamRequest("/chat", { method: "POST", headers: { authorization: "Bearer test-token" }, body: '{"question":"hello"}' }, "http://127.0.0.1:8000");
    expect(fetchMock).toHaveBeenCalledWith("http://127.0.0.1:8000/chat", expect.objectContaining({
      method: "POST",
      body: '{"question":"hello"}',
      redirect: "manual",
      cache: "no-store",
      headers: { "content-type": "application/json", authorization: "Bearer test-token" }
    }));
    const forwarded = fetchMock.mock.calls[0][1].headers;
    expect(forwarded).not.toHaveProperty("cookie");
    expect(forwarded).not.toHaveProperty("x-forwarded-for");
  });

  it("rejects unsupported paths, methods, and forwarded headers", async () => {
    await expect(upstreamRequest("/health", {}, "http://127.0.0.1:8000")).rejects.toThrow("path");
    await expect(upstreamRequest("/me", { method: "POST" }, "http://127.0.0.1:8000")).rejects.toThrow("method");
    await expect(upstreamRequest("/chat", { method: "POST", headers: { cookie: "stolen=value" }, body: "{}" }, "http://127.0.0.1:8000")).rejects.toThrow("headers");
  });
});
